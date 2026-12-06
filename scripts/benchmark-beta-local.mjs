import assert from "node:assert/strict";
import { randomBytes } from "node:crypto";
import { performance } from "node:perf_hooks";

const port = Number(process.argv[2]);
assert.ok(Number.isInteger(port) && port >= 1024 && port <= 65535, "Pass a disposable local beta server port.");
const endpoint = "http://127.0.0.1:" + port + "/api/records/projects";
const headers = { "X-Workspace-Token": randomBytes(32).toString("hex") };
const count = 96;

for (const concurrency of [1, 4, 12]) {
  const samples = [];
  const start = performance.now();
  await Promise.all(Array.from({ length: concurrency }, async () => {
    for (let i = 0; i < count / concurrency; i++) {
      const before = performance.now();
      const response = await fetch(endpoint, { headers, signal: AbortSignal.timeout(5_000) });
      assert.equal(response.status, 200, "Run on a fresh disposable app to stay below its normal rate limit.");
      assert.deepEqual(await response.json(), []);
      samples.push(performance.now() - before);
    }
  }));
  const duration = performance.now() - start;
  samples.sort((left, right) => left - right);
  const percentile = fraction => +samples[Math.ceil(count * fraction) - 1].toFixed(2);
  console.log(JSON.stringify({ concurrency, requests: count, p50Ms: percentile(.5), p95Ms: percentile(.95),
    p99Ms: percentile(.99), throughputPerSecond: Math.round(count * 1_000 / duration) }));
}
