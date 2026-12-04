import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { randomBytes } from "node:crypto";
import { cp, mkdtemp, readFile, rm, symlink } from "node:fs/promises";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { setTimeout as delay } from "node:timers/promises";
import JSZip from "jszip";
import { collectStudies } from "../server/scientific/intelligence/assessment.js";
import { createIntelligenceVectors, hybridRank } from "../server/scientific/intelligence/vectors.js";
import { internalCredential, stagePythonApi, startPythonApi } from "./python-backend-runtime.mjs";

const root = fileURLToPath(new URL("../", import.meta.url));
const scratch = await mkdtemp(join(tmpdir(), "scrapetx-parity-"));
const token = internalCredential();
const owner = randomBytes(32).toString("hex");
const foreign = randomBytes(32).toString("hex");
const children = [];
let calls = [];
let fixtureMode = "recover";
let fixtureArtifact = "";
let providerWaiting, providerClosed;
const provider = createServer(async (req, res) => {
  const chunks = [];
  for await (const chunk of req) chunks.push(chunk);
  const input = JSON.parse(Buffer.concat(chunks));
  calls.push(input);
  if (fixtureMode === "wait") {
    res.once("close", () => providerClosed());
    providerWaiting();
    return;
  }
  let content = "Unverifiable statement [[cite:unknown]].";
  if (fixtureMode === "artifact") content = fixtureArtifact;
  if (fixtureMode === "recover" && calls.length === 2) content = "The fixture describes a calibration check [[cite:S1]].";
  if (fixtureMode.startsWith("evidence")) {
    content = JSON.stringify({ assessments: [{ sourceId: "S1", relation: "supports", explanation: "The supplied text describes the check.",
      quote: fixtureMode === "evidence" ? "The fixture describes a  calibration check." : "The fixture recorded a new observation." }] });
  }
  res.writeHead(200, { "Content-Type": "application/json" });
  res.end(JSON.stringify({ choices: [{ message: { content }, finish_reason: "stop" }] }));
});

const listen = server => new Promise(resolve => server.listen(0, "127.0.0.1", () => resolve(server.address().port)));
const closeListener = server => new Promise(resolve => {
  server.closeAllConnections();
  server.close(resolve);
});
async function freePort() {
  const server = createServer();
  const port = await listen(server);
  await closeListener(server);
  return port;
}
function watch(child) {
  children.push(child);
  child.stderr.on("data", () => {});
  child.on("error", error => console.error("Test process failed:", error.code || error.name));
  return child;
}
async function stop(child) {
  if (!child.pid || child.exitCode !== null || child.signalCode !== null) return;
  const exiting = new Promise(resolve => child.once("exit", resolve));
  child.kill("SIGTERM");
  const timer = setTimeout(() => child.kill("SIGKILL"), 4500);
  await exiting;
  clearTimeout(timer);
}
async function ready(origin, children, headers = {}) {
  for (let attempt = 0; attempt < 100; attempt++) {
    assert.ok(children.every(child => child.pid && child.exitCode === null), "API process could not start");
    const response = await fetch(origin + "/api/health", { headers, signal: AbortSignal.timeout(500) }).catch(() => null);
    await response?.body?.cancel();
    if (response?.ok) return;
    await delay(100);
  }
  assert.fail("API did not become ready");
}
function request(origin, route, method = "GET", body, headers = {}, signal = AbortSignal.timeout(10_000)) {
  return fetch(origin + route, { method, headers: { "X-Workspace-Token": owner, ...headers,
    ...(body === undefined ? {} : { "Content-Type": "application/json" }) },
  body: body === undefined ? undefined : JSON.stringify(body), signal });
}
async function checked(response, status = 200) {
  assert.equal(response.status, status, response.url + " returned " + response.status);
  return response.json();
}

function rssMiB(processes) {
  const readings = execFileSync("ps", ["-o", "rss=", "-p", processes.map(process => process.pid).join(",")], { encoding: "utf8" });
  return Math.round(readings.trim().split(/\s+/).reduce((total, reading) => total + Number(reading), 0) / 1024);
}
async function timings(origin, path, concurrency, requestBody) {
  const samples = [];
  const method = requestBody ? "POST" : "GET";
  async function measure() {
    const start = performance.now();
    await checked(await request(origin, path, method, requestBody));
    samples.push(performance.now() - start);
  }
  await measure();
  samples.length = 0;
  for (let i = 0; i < 48 / concurrency; i++) await Promise.all(Array.from({ length: concurrency }, measure));
  samples.sort((a, b) => a - b);
  return Object.fromEntries([50, 95].map(percent => [`p${percent}`, Number(samples[Math.ceil(samples.length * percent / 100) - 1].toFixed(2))]));
}

try {
  await Promise.all(["server", "shared", "package.json"].map(item => cp(join(root, item), join(scratch, item), { recursive: true })));
  await symlink(join(root, "node_modules"), join(scratch, "node_modules"), "dir");
  await stagePythonApi(root, scratch);
  const [oldPort, privatePort, newPort, providerPort] = await Promise.all([freePort(), freePort(), freePort(), listen(provider)]);
  const oldApi = "http://127.0.0.1:" + oldPort;
  const legacy = "http://127.0.0.1:" + privatePort;
  const fastApi = "http://127.0.0.1:" + newPort;
  const baseEnv = { PATH: process.env.PATH, HOST: "127.0.0.1", NODE_ENV: "production", AI_PROVIDER: "openai-compatible",
    AI_MODEL: "fixture-model", AI_API_KEY: "synthetic-fixture-credential", AI_BASE_URL: "http://127.0.0.1:" + providerPort + "/v1" };
  const startNode = (port, extra = {}) => watch(spawn(process.execPath, ["server/index.js"], {
    cwd: scratch, env: { ...baseEnv, PORT: String(port), ...extra }, stdio: ["ignore", "ignore", "pipe"],
  }));
  const express = startNode(oldPort);
  const bridge = startNode(privatePort, { SCRAPETX_LEGACY_PRIVATE: "1", SCRAPETX_INTERNAL_TOKEN: token, SCRAPETX_PYTHON_URL: fastApi });
  const python = watch(startPythonApi({ root, cwd: scratch, port: newPort, output: ["ignore", "ignore", "pipe"], env: {
    ...baseEnv, SCRAPETX_LEGACY_URL: legacy, SCRAPETX_INTERNAL_TOKEN: token,
  } }));
  await Promise.all([ready(oldApi, [express]), ready(fastApi, [python]), ready(legacy, [bridge], { "X-Scrapetx-Internal": token })]);

  const project = "/api/records/projects/shared-project";
  await checked(await request(oldApi, project, "PUT", { type: "research-project", title: "Parity project" }));
  const note = "/api/records/notes/" + encodeURIComponent("10.1234/fixture (a)");
  await checked(await request(oldApi, note, "PUT", { title: "Existing notebook", document: { type: "doc", content: [] } },
    { "X-Research-Project": "shared-project" }));
  const read = endpoint => request(endpoint, note).then(checked);
  assert.deepEqual(await read(fastApi), await read(oldApi));
  await checked(await request(fastApi, note, "PUT", { ...(await read(fastApi)), title: "New runtime edit" }));
  assert.deepEqual(await read(oldApi), await read(fastApi));
  assert.deepEqual((await read(oldApi)).projectIds, ["shared-project"]);
  for (const origin of [oldApi, fastApi]) {
    assert.equal((await request(origin, note, "GET", undefined, { "X-Workspace-Token": foreign })).status, 404);
    assert.equal((await request(origin, note, "GET", undefined, { "X-Workspace-Token": "invalid" })).status, 401);
    assert.equal((await request(origin, note, "GET", undefined, { Origin: "https://unrelated.example" })).status, 403);
  }
  assert.equal((await fetch(legacy + "/api/health")).status, 401);
  assert.equal((await fetch(legacy + "/_private/scientific/ready")).status, 401);
  assert.equal((await request(fastApi, "/_private/scientific/ready")).status, 404);
  assert.equal((await request(legacy, "/_private/docking/execute", "POST", { padding: " ".repeat(16 * 1024) },
    { "X-Scrapetx-Internal": token })).status, 413);
  assert.equal((await request(fastApi, "/internal/v1/rank", "POST", {}, { "X-Scrapetx-Internal": "forged" })).status, 401);
  console.log("PASS: existing records and IDs, bidirectional updates, project links, and access boundaries.");

  const corpus = JSON.parse(await readFile(join(root, "fixtures/scientific/intelligence-corpus.json")));
  const planPath = "/api/scientific/intelligence/plan";
  const plan = { question: corpus.question, criteria: { requireAbstract: true } };
  for (const [input, status] of [[plan, 200], [{ question: "Randomized trial in adult patients", searchPublic: false }, 200],
    [{ question: "Compare two reported outcomes", criteria: { fromYear: 2024, toYear: 2020 } }, 400]]) {
    const old = await checked(await request(oldApi, planPath, "POST", input), status);
    assert.deepEqual(await checked(await request(fastApi, planPath, "POST", input), status), old);
  }
  const studies = collectStudies([], corpus.records.map(row => ({ ...row, url: "https://doi.org/" + row.doi, source: "Fixture" })));
  const scope = { workspace: owner, project: "f".repeat(64) };
  const query = (await checked(await request(fastApi, planPath, "POST", plan))).plan.queries[0].query;
  const caches = createIntelligenceVectors({ directory: join(scratch, "direct-ranking"), env: {} });
  const expected = await hybridRank(query, studies, { caches, scope, external: false, signal: AbortSignal.timeout(3000) });
  caches.close();
  const rank = () => request(fastApi, "/internal/v1/rank", "POST", { query, ...scope, external: false, studies: studies.map(study => ({
    id: study.id, title: study.source.title, publicText: study.publicText || "",
    text: [study.abstract, ...study.passages.map(item => item.quote)].filter(Boolean).join("\n"),
  })) }, { Authorization: "Bearer " + token }).then(checked);
  const cold = await rank(), warm = await rank();
  assert.deepEqual(cold.ranks, Object.fromEntries(expected.rankMap));
  assert.deepEqual(warm.ranks, cold.ranks);
  assert.equal(warm.usage.conceptCacheHits, studies.length + 1);
  console.log("PASS: identical plans, ranked studies and scores, invalid criteria, and warm cache.");

  const ai = "/api/ai/generate";
  const prompt = { task: "synthesis", prompt: "Summarize the supplied calibration evidence.", evidence: [{
    id: "S1", title: "Public calibration reference", url: "https://doi.org/10.1234/fixture",
    abstract: "The fixture describes a calibration check.",
  }] };
  const outputs = [];
  for (const origin of [oldApi, fastApi]) {
    calls = [];
    fixtureMode = "recover";
    const denied = await checked(await request(origin, ai, "POST", { ...prompt, evidence: [{ ...prompt.evidence[0],
      kind: "pdf-page", page: 1, url: "" }] }), 403);
    assert.equal(denied.code, "SOURCE_CONSENT_REQUIRED");
    assert.equal(calls.length, 0);
    const { generatedAt, ...answer } = await checked(await request(origin, ai, "POST", prompt));
    assert.ok(generatedAt);
    assert.equal(calls.length, 2);
    assert.deepEqual(answer.citations.map(source => source.id), ["S1"]);
    outputs.push({ answer, calls });
    calls = [];
    fixtureMode = "reject";
    assert.equal((await checked(await request(origin, ai, "POST", prompt), 502)).code, "UNVERIFIED_AI_CITATION");
    assert.equal(calls.length, 2);
  }
  assert.deepEqual(outputs[1], outputs[0]);
  const evidenceInput = { claim: "A calibration check was described.", evidence: [...prompt.evidence,
    { id: "S2", title: "Catalog entry without a passage", abstract: "" }] };
  const match = async (origin, mode, status) => {
    fixtureMode = mode;
    const { checkedAt, ...body } = await checked(await request(origin, "/api/ai/evidence", "POST", evidenceInput), status);
    return body;
  };
  const verified = await match(oldApi, "evidence", 200);
  assert.equal(verified.assessments[0].quote, prompt.evidence[0].abstract);
  assert.equal(verified.assessments[0].quoteMatched, true);
  assert.equal(verified.assessments[1].relation, "not-assessed");
  assert.deepEqual(await match(fastApi, "evidence", 200), verified);
  const unmatched = await match(oldApi, "evidence-unmatched", 502);
  assert.equal(unmatched.code, "EVIDENCE_MATCH_FAILED");
  assert.deepEqual(await match(fastApi, "evidence-unmatched", 502), unmatched);

  const cited = "The reference describes the calibration [[cite:S1]].";
  const tasks = {
    guide: { reply: "Use the prepared example to learn the process.", steps: ["Open a workspace."], topic: "", question: "", suggestions: [], actions: ["papers"] },
    draft: cited, explain: cited, paraphrase: cited, topics: cited,
    diagram: { title: "Calibration", summary: cited, nodes: [{ id: "a", label: "Measure" }, { id: "b", label: "Compare" }], edges: [{ from: "a", to: "b" }] },
    "workflow-plan": { title: "Calibration study", query: "optical calibration", note: "Planning" },
    "workflow-paper": { title: "Calibration review", sections: [{ heading: "Introduction", content: cited }, { heading: "Methods", content: "Review supplied evidence." }] },
    "workflow-slides": { slides: [{ title: "Overview", content: cited, notes: "", layout: "title" }, { title: "Evidence", content: cited, notes: "", layout: "content" }] },
    "topic-scan": { summary: cited, topics: ["Stability", "Controls", "Validation"].map(title => ({ title, question: "What did the study compare?",
      whyNow: cited, approach: "Review calibration standards.", firstStep: "Find comparable readings.", limitation: "Limited records.", method: "review", difficulty: "introductory" })) },
  };
  fixtureMode = "artifact";
  for (const [task, artifact] of Object.entries(tasks)) {
    fixtureArtifact = typeof artifact === "string" ? artifact : JSON.stringify(artifact);
    const input = task === "guide" ? { task, prompt: '{"request":"Prepare a PowerPoint about docking"}' }
      : { ...prompt, task, ...(task === "workflow-plan" ? { evidence: [] } : {}) };
    const invoke = async origin => {
      calls = [];
      const { generatedAt, ...answer } = await checked(await request(origin, ai, "POST", input));
      return { answer, calls };
    };
    assert.deepEqual(await invoke(fastApi), await invoke(oldApi), "AI task parity for " + task);
  }
  const aiStatus = endpoint => request(endpoint, "/api/ai/status").then(checked);
  assert.deepEqual(await aiStatus(fastApi), await aiStatus(oldApi));
  fixtureMode = "wait";
  const controller = new AbortController();
  const providerStarted = new Promise(resolve => { providerWaiting = resolve; });
  const disconnected = new Promise(resolve => { providerClosed = resolve; });
  const cancelled = assert.rejects(request(fastApi, ai, "POST", prompt, {}, controller.signal), { name: "AbortError" });
  try {
    await Promise.race([providerStarted, delay(5000, undefined, { ref: false }).then(() => assert.fail("Provider call did not start"))]);
  } finally {
    controller.abort();
  }
  await cancelled;
  await Promise.race([disconnected, delay(5000, undefined, { ref: false }).then(() => assert.fail("Provider call did not cancel"))]);
  console.log("PASS: provider and response parity for all public AI tasks, citation recovery, exact passages, consent, and cancellation.");

  for (const [route, file, payload] of [
    ["document", "word/document.xml", { format: "docx", title: "Verified export", content: "Evidence: https://doi.org/10.1234/fixture" }],
    ["slides", "ppt/slides/slide1.xml", { title: "Verified slides", slides: [{ title: "Source", content: "Evidence: 10.1234/fixture" }] }],
  ]) {
    const render = async origin => {
      const response = await request(origin, "/api/export/" + route, "POST", payload);
      assert.equal(response.status, 200);
      assert.match(response.headers.get("content-type"), /officedocument/);
      const archive = await JSZip.loadAsync(await response.arrayBuffer());
      assert.ok(archive.file("[Content_Types].xml"));
      if (route === "document") {
        const relationships = await archive.file("word/_rels/document.xml.rels").async("string");
        assert.match(relationships, /https:\/\/doi.org\/10.1234\/fixture/);
      }
      return (await archive.file(file).async("string")).replaceAll(/r:id="rId[a-z0-9_-]+"/gi, 'r:id="generated"');
    };
    assert.equal(await render(fastApi), await render(oldApi));
  }
  console.log("PASS: real DOCX and PPTX archives retain document XML through the compatibility bridge.");

  const metrics = {};
  for (const [label, origin, runtime] of [["express", oldApi, [express]], ["fastapi", fastApi, [python, bridge]]]) {
    metrics[label] = { healthSerial: await timings(origin, "/api/health", 1), recordConcurrent8: await timings(origin, note, 8),
      scientificPlanConcurrent8: await timings(origin, planPath, 8, plan), rssMiB: rssMiB(runtime) };
  }
  console.log(JSON.stringify({ unit: "milliseconds", samplesPerRoute: 48, metrics,
    scope: "Local loopback, shared synthetic SQLite data, no real provider or worker time. RSS is sampled after these calls." }, null, 2));
} finally {
  await Promise.allSettled([...children.map(stop), closeListener(provider)]);
  await rm(scratch, { recursive: true, force: true });
}
