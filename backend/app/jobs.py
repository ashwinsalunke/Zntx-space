import asyncio
import base64
import binascii
import json
import logging
import os
import re
import sqlite3
from contextlib import asynccontextmanager, suppress
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile

import httpx

from .core import APIError, compact_json, js_length, sha256, utc_now
from .science_storage import MAX_JOBS, MAX_WORKSPACE_JOBS, ScientificJobs
from .beta.gate import OWNER

LOGGER = logging.getLogger("scrapetx.jobs")
ACTIVE = {"queued", "running"}
RETRYABLE = {"failed", "cancelled"}
DELEGATED_KINDS = {"document", "analysis", "figure"}
JOB_ID = re.compile(r"[a-f0-9]{64}\Z")
CONTROL = re.compile(r"[\x00-\x1f\x7f]")
SOURCE_BYTES = 8 * 1024 * 1024
PARSER_VERSION = "1.0.0"


def lease_deadline():
    return (datetime.now(timezone.utc) + timedelta(seconds=145)).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def field(value, maximum, fallback=""):
    if not isinstance(value, str) or js_length(value) > maximum or CONTROL.search(value):
        raise APIError(400, "A scientific input field is invalid or exceeds its length limit.")
    return value.strip() or fallback


def new_job(owner, project, kind, title, inputs, digest):
    return {"workspace_hash": owner, "project_id": project, "kind": kind, "title": title, "input": inputs,
            "input_bytes": 0, "id": sha256(compact_json([PARSER_VERSION, kind, project, digest]))}


def serial_job(row, detail=False):
    record = {name: row[name] for name in ("id", "kind", "title", "status", "progress", "stage", "error", "attempt")}
    record.update(projectId=row["project_id"], createdAt=row["created_at"], updatedAt=row["updated_at"],
                  canRetry=row["attempt"] < 3 and row["status"] in RETRYABLE)
    if not detail:
        return record
    kind, inputs = row["kind"], row["input"]
    result = {key: value for key, value in (row["result"] or {}).items() if key not in {"assets", "svg"}}
    if kind == "analysis" and result:
        last = {item["studyId"]: item["decision"] for item in result["screeningHistory"]}
        by_doc = {item["source"].get("documentId"): item["id"] for item in result["studies"]}
        rejected = {item["id"] for item in result["measurements"] if item.get("verificationStatus") == "rejected"}
        result["contradictions"] = [{**flag, "status": "superseded" if rejected.intersection(flag["readingIds"])
                                     or any(last.get(by_doc.get(item.get("documentId"))) in {"exclude", "review"}
                                            for item in flag["evidence"]) else "review"} for flag in result["contradictions"]]
    record.update(result=result if row["result"] is not None else None, files=inputs.get("files", []),
                  documentIds=inputs.get("documentIds", []), moleculeIds=inputs.get("moleculeIds", []),
                  aiMode=inputs.get("aiMode", "off"), usage=row.get("usage_log") or [])
    if kind == "analysis":
        record.update(reportId=row["parent_id"], semanticMode=inputs["semanticMode"])
    if kind == "knowledge-graph":
        record["reportId"] = row["parent_id"]
    if kind == "figure":
        record.update(reportId=row["parent_id"], figureMode=inputs["options"]["mode"], selection=inputs["selection"],
                      sourceDocumentId=inputs["documentId"], revision=row["revision"])
    return record


def capacity(usage, owner, new_bytes, create):
    own = [row for row in usage if row["workspace_hash"] == owner]
    if create and (len(usage) >= MAX_JOBS or len(own) >= MAX_WORKSPACE_JOBS):
        raise APIError(429, "The scientific jobs storage limit has been reached.")
    if sum(row["status"] in ACTIVE for row in usage) >= 12 or sum(row["status"] in ACTIVE for row in own) >= 4:
        raise APIError(429, "The scientific job queue is full. Let a current job finish before starting another.")
    if new_bytes + sum(row["input_bytes"] for row in usage) > 256 * 1024 * 1024 or (
            new_bytes + sum(row["input_bytes"] for row in own) > 64 * 1024 * 1024):
        raise APIError(429, "The scientific original-file storage limit has been reached.")


def source_bundle(path: Path, row, files):
    """Keep hash-checked originals readable by the Express rollback path."""
    manifest = row["input"].get("files")
    if not isinstance(manifest, list) or not isinstance(files, list) or not 1 <= len(files) <= 8 or len(files) != len(manifest):
        raise APIError(400, "Invalid scientific file manifest.")
    verified = []
    total = 0
    for entry, source in zip(manifest, files, strict=True):
        if (not isinstance(entry, dict) or not isinstance(source, dict) or entry.get("id") != source.get("id")
                or entry.get("name") != source.get("name") or not isinstance(source.get("data"), str)):
            raise APIError(400, "Invalid scientific file manifest.")
        try:
            content = base64.b64decode(source["data"], validate=True)
        except (ValueError, binascii.Error) as exc:
            raise APIError(400, "Invalid scientific file encoding.") from exc
        total += len(content)
        if total > SOURCE_BYTES or len(content) != entry.get("size") or sha256(content) != entry.get("sha256"):
            raise APIError(400, "The original file bundle does not match its stored digest.")
        verified.append({key: source[key] for key in ("id", "name", "data")})
    if total != row["input_bytes"] or not JOB_ID.fullmatch(row["workspace_hash"]) or not JOB_ID.fullmatch(row["id"]):
        raise APIError(400, "Invalid scientific file manifest.")
    folder = path / "originals" / row["workspace_hash"]
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    staged = None
    try:
        with NamedTemporaryFile(dir=folder, delete=False) as stream:
            staged = Path(stream.name)
            stream.write(compact_json(verified))
            stream.flush()
            os.fsync(stream.fileno())
        staged.replace(folder / (row["id"] + ".json"))
    finally:
        if staged:
            staged.unlink(missing_ok=True)


class LostLease(Exception):
    pass


class JobRunner:
    def __init__(self, settings, store: ScientificJobs, execute, *, native, kind=None, concurrency=2, deadline=120,
                 delegate_ready=None, publish_graph=None, checkpointed=False, beta=None):
        self.jobs = store
        self.directory = settings.scientific_directory
        self.execute = execute
        self.native = native
        self.kind = kind
        self.concurrency = concurrency
        self.deadline = deadline
        self.delegate_ready = delegate_ready
        self.publish_graph = publish_graph
        self.checkpointed = checkpointed
        self.active = {}
        self.polling = None
        self.stopping = False
        self.changed = asyncio.Event()
        self.admission = beta.job_admission if beta else asyncio.Lock()
        self.beta = beta
        self.pending_admissions = 0

    def start(self):
        self.polling = asyncio.create_task(self.pump())

    async def close(self):
        self.stopping = True
        if self.polling:
            self.polling.cancel()
            with suppress(asyncio.CancelledError):
                await self.polling
        remaining = list(self.active.values())
        for task in remaining:
            task.cancel()
        await asyncio.gather(*remaining, return_exceptions=True)
        async with self.admission:
            pass

    @asynccontextmanager
    async def admit(self):
        if self.pending_admissions >= 5:
            raise APIError(429, "Scientific job admission is busy. Try again shortly.")
        self.pending_admissions += 1
        try:
            async with self.admission:
                yield
        finally:
            self.pending_admissions -= 1

    async def owned(self, owner, job_id):
        if not JOB_ID.fullmatch(job_id):
            raise APIError(400, "Invalid scientific job identifier.")
        row = await self.jobs.get(owner, job_id)
        if row is None:
            raise APIError(404, "This scientific job is unavailable in your workspace.")
        return row

    async def submit(self, row, files=None):
        owner, job_id = row["workspace_hash"], row["id"]
        async with self.admit():
            existing = await self.jobs.get(owner, job_id)
            if existing:
                return existing, True
            capacity(await self.jobs.usage(), owner, row["input_bytes"], True)
            if self.beta:
                await self.beta.science_capacity(owner)
            if files is not None:
                await asyncio.to_thread(source_bundle, self.directory, row, files)
            saved = await self.jobs.create(row)
            self.changed.set()
            if saved:
                return saved, False
            if duplicate := await self.jobs.get(owner, job_id):
                return duplicate, True
            raise APIError(503, "Unable to persist this scientific job. Retry the same request.")

    async def cancel(self, owner, job_id):
        for _ in range(5):
            row = await self.owned(owner, job_id)
            if row["status"] not in ACTIVE:
                return row
            saved = await self.jobs.patch(row, {"status": "cancelled", "stage": "Cancelled", "lease_until": None, "error": None})
            if saved:
                task = self.active.get((owner, job_id))
                if task:
                    task.cancel()
                return saved
        raise APIError(409, "This job changed. Refresh its status and retry.")

    async def retry(self, owner, job_id, shared):
        async with self.admit():
            for _ in range(5):
                row = await self.owned(owner, job_id)
                inputs = row["input"]
                consent = bool(inputs.get("aiMode") and inputs["aiMode"] != "off"
                               or inputs.get("semanticMode") == "public-metadata"
                               or (inputs.get("options") or {}).get("mode") == "interpret")
                if consent and shared is not True:
                    raise APIError(403, "Confirm the same AI sharing permission before retrying this report.")
                if not self.native:
                    raise APIError(503, "Start the scientific processing service before retrying this job.")
                if row["status"] in ACTIVE:
                    return row
                if row["status"] not in RETRYABLE or row["attempt"] >= 3:
                    raise APIError(409, "This scientific job cannot be retried.")
                capacity(await self.jobs.usage(), owner, 0, False)
                if self.beta:
                    await self.beta.science_capacity(owner)
                saved = await self.jobs.patch(row, {"status": "queued", "stage": "Waiting to retry", "progress": 0, "error": None})
                if saved:
                    self.changed.set()
                    return saved
        raise APIError(409, "This job changed. Refresh its status and retry.")

    async def usage(self, owner, job_id, attempt, receipt):
        for _ in range(5):
            row = await self.owned(owner, job_id)
            if row["attempt"] != attempt or row["status"] not in {"running", "cancelled", "failed"}:
                return
            entries = [*(row.get("usage_log") or []), {**receipt, "attempt": attempt}][-16:]
            if saved := await self.jobs.patch(row, {"usage_log": entries}):
                return saved
        raise APIError(409, "This job changed. Refresh its status and retry.")

    async def pump(self):
        database_unavailable = False
        while True:
            self.changed.clear()
            try:
                for row in await self.jobs.scan(expired=True, kind=self.kind):
                    identity = (row["workspace_hash"], row["id"])
                    if identity not in self.active:
                        await self.jobs.patch(row, {"status": "failed", "stage": "Interrupted", "lease_until": None,
                                                    "error": "A prior attempt stopped before it finished. Retry this job."})
                if len(self.active) < self.concurrency:
                    delegation_ready = None
                    for row in await self.jobs.scan(kind=self.kind):
                        if len(self.active) >= self.concurrency:
                            break
                        identity = (row["workspace_hash"], row["id"])
                        if identity in self.active:
                            continue
                        if self.delegate_ready and row["kind"] in DELEGATED_KINDS:
                            if delegation_ready is None:
                                delegation_ready = await self.delegate_ready()
                            if not delegation_ready:
                                continue
                        claimed = await self.jobs.patch(row, {"status": "running", "stage": "Preparing inputs", "progress": 5,
                                                             "attempt": row["attempt"] + 1, "lease_until": lease_deadline()})
                        if claimed:
                            task = asyncio.create_task(self.run(claimed))
                            self.active[identity] = task
                            task.add_done_callback(lambda _task, key=identity: self.finished(key))
                database_unavailable = False
            except (APIError, sqlite3.Error, OSError):
                if not database_unavailable:
                    LOGGER.warning("scientific_job_storage_unavailable")
                    database_unavailable = True
            # Submissions and completed tasks wake this loop. Timed polls recover jobs from an older process.
            with suppress(TimeoutError):
                async with asyncio.timeout(2 if self.jobs.rest else .75):
                    await self.changed.wait()

    def finished(self, key):
        self.active.pop(key, None)
        self.changed.set()

    async def run(self, claim):
        current = claim
        owner, job_id, attempt = (claim[key] for key in ("workspace_hash", "id", "attempt"))

        async def change(delta):
            nonlocal current
            for _ in range(5):
                updated = await self.jobs.patch(current, delta)
                if updated is not None:
                    current = updated
                    return
                latest = await self.jobs.get(owner, job_id)
                if not latest or latest["status"] != "running" or latest["attempt"] != attempt:
                    break
                current = latest
            raise LostLease

        async def progress(value, stage):
            await change({"progress": value, "stage": stage})

        async def usage(receipt):
            nonlocal current
            next_row = await self.usage(owner, job_id, attempt, receipt)
            if next_row and next_row["status"] == "running":
                current = next_row

        async def monitor():
            while True:
                await asyncio.sleep(.8 if self.jobs.rest else .25)
                row = await self.jobs.get(owner, job_id, progress_only=True)
                if not row or row["status"] != "running" or row["attempt"] != attempt:
                    return

        async def checkpoint(state):
            await change({"checkpoint": state})

        async def execute():
            mark = OWNER.set(owner)
            try:
                if self.beta:
                    await self.beta.require_owner(owner)
                if self.checkpointed:
                    return await self.execute(claim, progress, usage, checkpoint)
                return await self.execute(claim, progress, usage)
            finally:
                OWNER.reset(mark)

        run = asyncio.create_task(execute())
        watch = asyncio.create_task(monitor())
        error = None
        try:
            async with asyncio.timeout(self.deadline):
                done, _ = await asyncio.wait({run, watch}, return_when=asyncio.FIRST_COMPLETED)
                if watch in done:
                    watch.result()
                    return
                result = run.result()
                if claim["kind"] == "knowledge-graph" and self.publish_graph:
                    if not await self.publish_graph(current, result):
                        raise LostLease
                else:
                    await change({"status": "completed", "stage": "Complete", "progress": 100, "lease_until": None,
                                  "title": result.get("title") or claim["title"], "result": result,
                                  **({"checkpoint": None} if self.checkpointed else {})})
        except LostLease:
            return
        except TimeoutError:
            error = "Processing stopped or exceeded its time limit."
        except asyncio.CancelledError:
            if self.stopping:
                error = "The server stopped during processing. Retry this job."
        except (APIError, httpx.HTTPError) as exc:
            error = str(exc) if isinstance(exc, APIError) else "The private scientific service is unavailable. Check that it is running."
        except Exception as exc:
            LOGGER.warning("scientific_job_failed %s", type(exc).__name__)
            error = "Scientific processing could not finish. Retry the job."
        finally:
            for task in (run, watch):
                if not task.done():
                    task.cancel()
            await asyncio.gather(run, watch, return_exceptions=True)
            if error:
                with suppress(LostLease, APIError, sqlite3.Error, OSError):
                    await change({"status": "failed", "stage": "Needs attention", "lease_until": None, "error": error[:300]})
