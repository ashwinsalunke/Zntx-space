import { createHash } from "node:crypto";
import { SCIENCE_MAX_JOBS, SCIENCE_MAX_WORKSPACE_JOBS, scienceFailure } from "./store.js";

const ABORTED = new Set(["failed", "cancelled"]);
const ACTIVE = new Set(["queued", "running"]);
const JOB_TIMEOUT = 120_000;
const JOB_LEASE = 145_000;
const MAX_ATTEMPTS = 3;

export const sha256 = value => createHash("sha256").update(value).digest("hex");
const jobKey = row => row.workspace_hash + "/" + row.id;

function checkCapacity(usage, workspace, newBytes, create) {
  const own = usage.filter(row => row.workspace_hash === workspace);
  const active = usage.filter(row => ACTIVE.has(row.status));
  if (create && (usage.length >= SCIENCE_MAX_JOBS || own.length >= SCIENCE_MAX_WORKSPACE_JOBS))
    throw scienceFailure("The scientific jobs storage limit has been reached.", 429);
  if (active.length >= 12 || own.filter(row => ACTIVE.has(row.status)).length >= 4)
    throw scienceFailure("The scientific job queue is full. Let a current job finish before starting another.", 429);
  if (newBytes + usage.reduce((sum, row) => sum + row.input_bytes, 0) > 256 * 1024 * 1024
      || newBytes + own.reduce((sum, row) => sum + row.input_bytes, 0) > 64 * 1024 * 1024)
    throw scienceFailure("The scientific original-file storage limit has been reached.", 429);
}

export function createScientificJobs({ store, execute, enabled = true, pollMs = 8000, now = Date.now, concurrency = 2, excludedKind = "", onFailure = () => {} }) {
  const running = new Map();
  let admission = Promise.resolve();
  let pendingAdmissions = 0;
  let pumping = null;
  let closed = false;
  let scheduled = false;

  // Admission is short and serialized. Processing never occupies this lock.
  function admit(task) {
    if (pendingAdmissions >= 5) throw scienceFailure("Scientific job admission is busy. Try again shortly.", 429);
    pendingAdmissions++;
    const pending = admission.then(task);
    admission = pending.catch(() => {}).finally(() => { pendingAdmissions--; });
    return pending;
  }

  async function run(claim, controller) {
    const signal = AbortSignal.any([AbortSignal.timeout(JOB_TIMEOUT), controller.signal]);
    let current = claim;
    async function update(delta) {
      signal.throwIfAborted();
      const next = await store.patch(current, delta);
      if (!next) throw scienceFailure("This scientific job changed while it was running.", 409);
      current = next;
    }
    try {
      const result = await execute(claim, {
        signal,
        progress: (progress, stage) => update({ progress, stage }),
        recordUsage: async entry => {
          const usage = [...(current.usage_log || []), { ...entry, attempt: claim.attempt }].slice(-16);
          if (!signal.aborted) {
            const next = await store.patch(current, { usage_log: usage });
            if (next) { current = next; return; }
          }
          // Preserve observed spend after cancellation without touching the terminal status.
          const latest = await store.get(claim.workspace_hash, claim.id);
          if (latest?.attempt === claim.attempt && (signal.aborted || latest.status === "cancelled")) {
            const observed = [...(latest.usage_log || []), { ...entry, attempt: claim.attempt }].slice(-16);
            const saved = await store.patch(latest, { usage_log: observed });
            if (latest.status === "running" && saved) current = saved;
          }
        },
      });
      await update({
        status: "completed", stage: "Complete", progress: 100, lease_until: null,
        title: result.title || claim.title, result,
      });
    } catch (error) {
      const safeMessage = signal.aborted
        ? (closed ? "The server stopped during processing. Retry this job." : "Processing stopped or exceeded its time limit.")
        : error.status ? String(error.message).slice(0, 300)
          : "Scientific processing could not finish. Retry the job.";
      // A competing cancel or state change has already advanced the revision.
      // This write must never revive or overwrite that job.
      try {
        await store.patch(current, { status: "failed", stage: "Needs attention", lease_until: null, error: safeMessage });
      } catch {
        onFailure();
      }
    }
  }

  function schedule() {
    if (scheduled || closed || !enabled) return;
    scheduled = true;
    queueMicrotask(() => {
      scheduled = false;
      void pump();
    });
  }

  function pump() {
    if (pumping || closed || !enabled) return pumping;
    pumping = (async () => {
      for (const row of await store.expired(new Date(now()).toISOString(), excludedKind)) {
        if (!running.has(jobKey(row)))
          await store.patch(row, { status: "failed", stage: "Interrupted", lease_until: null, error: "A prior attempt stopped before it finished. Retry this job." });
      }
      if (running.size >= concurrency || closed) return;
      for (const row of await store.queued(12, excludedKind)) {
        if (running.size >= concurrency || closed) break;
        const key = jobKey(row);
        if (running.has(key)) continue;
        const claim = await store.patch(row, {
          status: "running", stage: "Preparing inputs", progress: 5,
          attempt: row.attempt + 1, lease_until: new Date(now() + JOB_LEASE).toISOString(),
        });
        if (!claim) continue;
        const controller = new AbortController();
        const task = run(claim, controller).finally(() => {
          running.delete(key);
          schedule();
        });
        running.set(key, { controller, task });
      }
    })().catch(onFailure).finally(() => { pumping = null; });
    return pumping;
  }
  const timer = enabled ? setInterval(pump, pollMs) : null;
  timer?.unref();
  schedule();

  async function transition(workspace, id, update) {
    for (let attempt = 0; attempt < 5; attempt++) {
      const row = await store.get(workspace, id);
      if (!row) throw scienceFailure("This scientific job is unavailable in your workspace.", 404);
      const delta = await update(row);
      if (!delta) return row;
      const saved = await store.patch(row, delta);
      if (saved) return saved;
    }
    throw scienceFailure("This job changed. Refresh its status and retry.", 409);
  }

  return {
    submit: (row, stageFiles = () => {}) => admit(async () => {
      const existing = await store.get(row.workspace_hash, row.id);
      if (existing) return { row: existing, reused: true };
      checkCapacity(await store.usage(), row.workspace_hash, row.input_bytes, true);
      await stageFiles();
      const saved = await store.create(row);
      schedule();
      if (saved) return { row: saved, reused: false };
      const duplicate = await store.get(row.workspace_hash, row.id);
      if (!duplicate) throw scienceFailure("Unable to persist this scientific job. Retry the same request.", 503);
      return { row: duplicate, reused: true };
    }),
    async cancel(workspace, id) {
      const row = await transition(workspace, id, current => ACTIVE.has(current.status)
        ? { status: "cancelled", stage: "Cancelled", lease_until: null, error: null }
        : null);
      if (row.status === "cancelled") running.get(jobKey(row))?.controller.abort();
      return row;
    },
    retry: (workspace, id) => admit(async () => {
      if (!enabled) throw scienceFailure("Start the scientific processing service before retrying this job.", 503);
      const row = await transition(workspace, id, async current => {
        // Repeated submissions of a successful retry are idempotent.
        if (ACTIVE.has(current.status)) return null;
        if (!ABORTED.has(current.status) || current.attempt >= MAX_ATTEMPTS)
          throw scienceFailure("This scientific job cannot be retried.", 409);
        checkCapacity(await store.usage(), workspace, 0, false);
        return { status: "queued", stage: "Waiting to retry", progress: 0, error: null };
      });
      schedule();
      return row;
    }),
    transition,
    async close() {
      closed = true;
      clearInterval(timer);
      await pumping;
      for (const job of running.values()) job.controller.abort();
      await Promise.allSettled([...running.values()].map(job => job.task));
      await admission;
      store.close();
    },
  };
}
