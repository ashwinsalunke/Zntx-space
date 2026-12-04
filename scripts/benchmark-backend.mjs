import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { cp, mkdir, mkdtemp, rm, symlink } from "node:fs/promises";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import { fileURLToPath } from "node:url";
import { internalCredential, stagePythonApi, startPythonApi } from "./python-backend-runtime.mjs";

const root = fileURLToPath(new URL("../", import.meta.url));
const reference = process.env.BACKEND_BENCHMARK_REFERENCE || "3b6d483";
const scratch = await mkdtemp(join(tmpdir(), "scrapetx-bench-"));
const baseline = join(scratch, "baseline");
const candidate = join(scratch, "candidate");
const credentials = internalCredential();
const headers = { "X-Workspace-Token": internalCredential(), "Content-Type": "application/json" };
const path = "/api/records/notes/benchmark";
const started = [];
const env = { PATH: process.env.PATH, HOST: "127.0.0.1", NODE_ENV: "production" };

async function port() {
  const server = createServer();
  await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
  const available = server.address().port;
  await new Promise(resolve => server.close(resolve));
  return available;
}

function track(process) {
  started.push(process);
  process.on("error", error => console.error("Benchmark process:", error.code || error.name));
  return process;
}

async function nodeApi(cwd, port, extra = {}) {
  return track(spawn(process.execPath, ["server/index.js"], { cwd, env: { ...env, PORT: String(port), ...extra }, stdio: "ignore" }));
}

async function setup(cwd, includePython) {
  const apiPort = await port();
  let children;
  if (!includePython) children = [await nodeApi(cwd, apiPort)];
  else {
    const legacyPort = await port();
    children = [await nodeApi(cwd, legacyPort, { SCRAPETX_LEGACY_PRIVATE: "1", SCRAPETX_INTERNAL_TOKEN: credentials,
      SCRAPETX_PYTHON_URL: "http://127.0.0.1:" + apiPort }), track(startPythonApi({ root, cwd, port: apiPort, output: "ignore",
      env: { ...env, SCRAPETX_LEGACY_URL: "http://127.0.0.1:" + legacyPort, SCRAPETX_INTERNAL_TOKEN: credentials } }))];
  }
  const origin = "http://127.0.0.1:" + apiPort;
  for (let i = 0; i < 100; i++) {
    assert.ok(children.every(child => child.pid && child.exitCode === null));
    const health = await fetch(origin + "/api/health", { signal: AbortSignal.timeout(400) }).catch(() => null);
    if (health?.ok) {
      await health.json();
      const saved = await fetch(origin + path, { method: "PUT", headers, body: JSON.stringify({ title: "Synthetic performance record",
        document: "optical standards ".repeat(600) }) });
      assert.equal(saved.status, 200);
      await saved.json();
      return { origin, children };
    }
    await delay(100);
  }
  assert.fail("Benchmark runtime did not start");
}

async function read({ origin }) {
  const start = performance.now();
  const response = await fetch(origin + path, { headers, signal: AbortSignal.timeout(3000) });
  assert.equal(response.status, 200);
  assert.equal((await response.json()).title, "Synthetic performance record");
  return performance.now() - start;
}

function measurements(samples) {
  samples.sort((a, b) => a - b);
  return Object.fromEntries([50, 95, 99].map(q => [`p${q}`, Number(samples[Math.ceil(samples.length * q / 100) - 1].toFixed(2))]));
}

function rss(children) {
  const result = execFileSync("ps", ["-o", "rss=", "-p", children.map(child => child.pid).join(",")], { encoding: "utf8" });
  return Math.round(result.trim().split(/\s+/).reduce((sum, value) => sum + Number(value), 0) / 1024);
}

async function shutdown(child) {
  if (!child.pid || child.exitCode !== null || child.signalCode !== null) return;
  const exited = new Promise(resolve => child.once("exit", resolve));
  child.kill("SIGTERM");
  const timer = setTimeout(() => child.kill("SIGKILL"), 4500);
  await exited;
  clearTimeout(timer);
}

try {
  const archive = execFileSync("git", ["archive", reference, "backend", "shared", "server", "package.json"], { cwd: root, maxBuffer: 8 * 1024 * 1024 });
  await mkdir(baseline);
  execFileSync("tar", ["-x", "-C", baseline], { input: archive });
  await mkdir(candidate);
  await Promise.all(["server", "shared", "package.json"].map(item => cp(join(root, item), join(candidate, item), { recursive: true })));
  await stagePythonApi(root, candidate);
  for (const dir of [baseline, candidate]) await symlink(join(root, "node_modules"), join(dir, "node_modules"), "dir");
  const variants = { express: await setup(baseline, false), hybridReference: await setup(baseline, true), hybridCandidate: await setup(candidate, true) };
  const metrics = Object.fromEntries(Object.keys(variants).map(name => [name, {}]));
  for (const concurrency of [1, 8, 16]) {
    const samples = Object.fromEntries(Object.keys(variants).map(name => [name, []]));
    for (const variant of Object.values(variants)) await Promise.all(Array.from({ length: concurrency }, () => read(variant)));
    for (let group = 0; group < 64 / concurrency; group++) {
      const order = Object.keys(variants);
      if (group % 2) order.reverse();
      for (const name of order) samples[name].push(...await Promise.all(Array.from({ length: concurrency }, () => read(variants[name]))));
    }
    for (const name of Object.keys(metrics)) metrics[name][`concurrency${concurrency}`] = measurements(samples[name]);
  }
  for (const [name, variant] of Object.entries(variants)) metrics[name].rssMiB = rss(variant.children);
  console.log(JSON.stringify({ reference, unit: "milliseconds", samplesPerConcurrency: 64, metrics,
    scope: "Loopback HTTP with existing SQLite records; warmed connection groups alternate order; no remote or scientific-service calls." }, null, 2));
} finally {
  await Promise.all(started.map(shutdown));
  await rm(scratch, { force: true, recursive: true });
}
