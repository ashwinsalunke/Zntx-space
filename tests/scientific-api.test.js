import test from "node:test";
import assert from "node:assert/strict";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import express from "express";
import { createScientificRouter } from "../server/scientific/router.js";
import { createScientificEmbedder, createScientificExtractor } from "../server/ai.js";
import { createScientificStore } from "../server/scientific/store.js";
import { sha256 } from "../server/scientific/jobs.js";
import { createScientificFiles, scientificBundle } from "../server/scientific/files.js";
import { prepareScientificAi, validateScientificAi } from "../server/scientific/report.js";
import { measurementGroups, scientificMeasurementCsv, SCIENCE_UPLOAD_TYPE } from "../shared/scientific-data.js";

const owner = "a".repeat(64);
const other = "b".repeat(64);
const PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMB/6QlhkkAAAAASUVORK5CYII=";
const upload = {
  authorized: true, files: [{ name: "demo.csv", data: Buffer.from("metric,value,unit\nAbsorbance,0.24,AU\n").toString("base64") }],
};
const sentence = "For Standard A, absorbance was reported as 0.24 AU in the cell-free control.";

function extracted(files) {
  const primary = files[0];
  const location = { fileId: primary.id, fileName: primary.name, line: 2, sha256: sha256(Buffer.from(primary.data, "base64")) };
  const source = { title: "Synthetic dataset", doi: "", ...location };
  const table = {
    id: "table-1", location, method: "supplement-dataset",
    rows: [["metric", "value", "unit"], ["Absorbance", "0.24", "AU"]],
  };
  const measurement = {
    id: "observation-1", metric: "Absorbance", label: "A", originalValue: "0.24", value: 0.24, comparator: "=", unit: "AU",
    conditions: [], uncertainty: null, dataKind: "measured", method: "supplement-dataset", verificationStatus: "source-matched",
    evidence: { location: { ...location, table: table.id, row: 2, column: 2 }, quote: "metric | value | unit\nAbsorbance | 0.24 | AU" },
  };
  return {
    version: "1.0.0", format: "csv", source, tables: [table], warnings: [],
    sections: [{ id: "section-1", title: "Results", text: sentence, location }],
    figures: [{ id: "figure-1", fileId: "figure-1", label: "Figure 1", caption: "Illustrative image", location }],
    measurements: [measurement], assets: { "figure-1": { mediaType: "image/png", data: PNG } },
  };
}

async function withScientific(options, run) {
  const directory = await mkdtemp(join(tmpdir(), "scrapetx-science-tests-"));
  const router = createScientificRouter({
    directory, env: {}, pollMs: 25,
    readProject: async (token, project) => token === owner && ["research-a", "research-b"].includes(project) ? { type: "research-project" } : null,
    ...options,
  });
  const app = express();
  app.use(express.json({ limit: "2mb" }));
  app.post("/_private/scientific/execute", router.runClaim);
  app.use("/api/scientific", router);
  const server = await new Promise(resolve => {
    const active = app.listen(0, "127.0.0.1", () => resolve(active));
  });
  async function request(path, { token = owner, project = "research-a", method = "GET", data, binary = false } = {}) {
    const response = await fetch("http://127.0.0.1:" + server.address().port + "/api/scientific" + path, {
      method, headers: {
        "X-Workspace-Token": token, "X-Research-Project": project,
        "Content-Type": path === "/documents" ? SCIENCE_UPLOAD_TYPE : "application/json",
      }, body: data ? JSON.stringify(data) : undefined,
    });
    return { status: response.status, headers: response.headers, data: binary && response.ok ? Buffer.from(await response.arrayBuffer()) : await response.json() };
  }
  const post = (path, data, options) => request(path, { ...options, method: "POST", data });
  const get = id => request("/jobs/" + id);
  async function wait(id, desired = "completed") {
    for (let attempt = 0; attempt < 100; attempt++) {
      const { data } = await get(id);
      if (data.status === desired) return data;
      if (data.status === "failed") assert.fail(data.error);
      await delay(20);
    }
    assert.fail("Scientific job did not reach " + desired);
  }
  const executeClaim = async claim => fetch("http://127.0.0.1:" + server.address().port + "/_private/scientific/execute", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(claim),
  });
  try { return await run({ request, post, get, wait, executeClaim }); }
  finally {
    await new Promise(resolve => server.close(resolve));
    await router.close();
    await rm(directory, { recursive: true, force: true });
  }
}

test("scientific upload, dedupe, reporting, authorisation, original files and review persistence", async () => {
  let extractions = 0;
  let externalCalls = 0;
  const processor = { configured: true, version: "1.0.0", extract: async files => { extractions++; return extracted(files); } };
  const ai = {
    configured: true, signature: "test",
    async generate(context) {
      externalCalls++;
      assert.equal(context.images.length, 1);
      return {
        measurements: [{ sourceKey: "T1", metric: "absorbance", originalValueAndUnit: "0.24 AU", quote: sentence }],
        figureLabels: [{ sourceKey: "F1", label: "Sample holder" }],
      };
    },
  };
  await withScientific({ processor, ai }, async ({ post, request, wait }) => {
    assert.equal((await request("/jobs", { token: "" })).status, 401);
    assert.equal((await post("/documents", upload, { token: other })).status, 404);
    assert.equal((await post("/documents", { files: upload.files })).status, 403);
    assert.equal((await post("/documents", { ...upload, files: [{ ...upload.files[0], name: "../bad.csv" }] })).status, 400);
    const started = await post("/documents", upload);
    assert.equal(started.status, 202);
    const id = started.data.id;
    const duplicate = await post("/documents", { ...upload, files: [{ ...upload.files[0], name: "renamed.csv" }] });
    assert.equal(duplicate.status, 200);
    assert.equal(duplicate.data.id, id);
    const document = await wait(id);
    assert.equal(extractions, 1);
    assert.equal(document.result.measurements[0].evidence.documentId, id);
    assert.equal(document.result.assets, undefined);
    assert.equal((await request("/jobs/" + id, { token: other })).status, 404);
    assert.equal((await request("/jobs", { project: "research-b" })).data.jobs.length, 0);
    const filePath = "/jobs/" + id + "/files/file-1";
    assert.equal((await request(filePath, { token: other })).status, 404);
    assert.equal((await request(filePath, { binary: true })).data.toString("base64"), upload.files[0].data);
    assert.equal((await request("/jobs/" + id + "/files/figure-1", { binary: true })).data.toString("base64"), PNG);
    const localReport = { documentIds: [id], title: "A local report" };
    assert.equal((await post("/reports", localReport, { project: "research-b" })).status, 400);
    const local = await post("/reports", localReport);
    assert.equal((await wait(local.data.id)).result.aiMode, "off");
    assert.equal(externalCalls, 0);
    const assisted = { ...localReport, aiMode: "text-and-figures" };
    assert.equal((await post("/reports", assisted)).status, 403);
    const authorized = await post("/reports", { ...assisted, shareWithAi: true });
    const report = await wait(authorized.data.id);
    assert.equal(report.result.measurements[0].verificationStatus, "needs-review");
    assert.equal(report.result.figureLabels[0].evidence.fileId, "figure-1");
    assert.equal(measurementGroups(report.result.measurements).length, 0);
    assert.equal((await post("/reports", { ...assisted, title: "Another title", shareWithAi: true })).data.id, authorized.data.id);
    assert.equal(externalCalls, 1);
    const review = await request("/jobs/" + id + "/measurements/observation-1", { method: "PATCH", data: { status: "rejected", value: 99 } });
    assert.equal(review.data.result.measurements[0].value, 0.24);
    assert.equal(review.data.result.measurements[0].verificationStatus, "rejected");
    assert.equal(measurementGroups(review.data.result.measurements).length, 0);
  });
});

test("cancel wins against late processing, and retry uses the same durable inputs", async () => {
  let calls = 0;
  let firstSignal;
  let release;
  const started = Promise.withResolvers();
  const processor = {
    configured: true,
    async extract(files, signal) {
      if (++calls === 1) {
        firstSignal = signal;
        const pending = Promise.withResolvers();
        release = pending.resolve;
        started.resolve();
        await pending.promise;
      }
      return extracted(files);
    },
  };
  await withScientific({ processor }, async ({ post, wait, get }) => {
    const { data: first } = await post("/documents", upload);
    await started.promise;
    const target = "/jobs/" + first.id;
    try {
      assert.equal((await post(target + "/cancel")).data.status, "cancelled");
      assert.equal(firstSignal.aborted, true);
      const retry = await post(target + "/retry");
      assert.equal(retry.data.status, "queued");
      assert.equal((await post(target + "/retry")).data.id, first.id);
    } finally {
      release();
    }
    const result = await wait(first.id);
    assert.equal(result.attempt, 2);
    assert.equal((await get(first.id)).data.result.measurements[0].value, 0.24);
    assert.equal(calls, 2);
  });
});

test("open-access document processing pins the supplied PMC identity", async () => {
  let retrieved = 0;
  const processor = {
    configured: true,
    async extract(files) {
      assert.match(Buffer.from(files[0].data, "base64").toString(), /<article/);
      const output = extracted(files);
      return { ...output, format: "jats", source: { ...output.source, pmcid: "PMC12345" } };
    },
  };
  await withScientific({
    processor,
    openArticleXml: async pmcid => {
      retrieved++;
      assert.match(pmcid, /^PMC1234[56]$/);
      return Buffer.from("<article><body><p>Public synthetic example.</p></body></article>");
    },
  }, async ({ post, wait }) => {
    assert.equal((await post("/documents", { pmcid: "https://arbitrary.example/" })).status, 400);
    const accepted = await post("/documents", { pmcid: "PMC12345" });
    assert.equal((await wait(accepted.data.id)).result.source.url, "https://europepmc.org/articles/PMC12345");
    const different = await post("/documents", { pmcid: "PMC12346" });
    const rejected = await wait(different.data.id, "failed");
    assert.match(rejected.error, /original source/);
    assert.equal(retrieved, 2);
  });
});

test("parser results must retain the exact value and cell claimed by their evidence", async () => {
  await withScientific({
    processor: {
      configured: true,
      async extract(files) {
        const output = extracted(files);
        output.measurements[0].value = 9.98;
        return output;
      },
    },
  }, async ({ post, wait }) => {
    const received = await post("/documents", upload);
    const result = await wait(received.data.id, "failed");
    assert.match(result.error, /original source/);
    assert.equal(result.result, null);
  });
});

test("SQLite reopen recovers expired runs and revision checks reject stale changes", async () => {
  const directory = await mkdtemp(join(tmpdir(), "scrapetx-science-reopen-"));
  const one = createScientificStore({ directory, env: {} });
  const base = {
    workspace_hash: sha256(owner), project_id: "", id: "d".repeat(64), kind: "molecule",
    title: "Molecule", input: { smiles: "CCO" }, input_bytes: 0,
  };
  const queued = one.create(base);
  one.patch(queued, { status: "running", attempt: 1, lease_until: "2020-01-01T00:00:00.000Z" });
  assert.equal(one.patch(queued, { status: "cancelled" }), null);
  one.close();
  const reopened = createScientificStore({ directory, env: {} });
  try {
    assert.equal(reopened.get(base.workspace_hash, base.id).input.smiles, "CCO");
    await withScientific({ store: reopened, processor: { configured: true } }, async ({ wait }) => {
      const result = await wait(base.id, "failed");
      assert.match(result.error, /prior attempt stopped/i);
      assert.equal(result.canRetry, true);
    });
  } finally {
    reopened.close();
    await rm(directory, { recursive: true, force: true });
  }
});

test("the compatibility worker consumes a valid scientific dispatch only once", async () => {
  const directory = await mkdtemp(join(tmpdir(), "scrapetx-science-claim-"));
  const store = createScientificStore({ directory, env: {} });
  const bundle = scientificBundle(upload.files);
  const row = store.create({
    workspace_hash: sha256(owner), project_id: "research-a", id: "d".repeat(64),
    kind: "document", title: "Synthetic dataset", input: { files: bundle.manifest, pmcid: "" }, input_bytes: bundle.size,
  });
  await createScientificFiles(directory).save(row, bundle.files);
  const running = store.patch(row, { status: "running", stage: "Preparing inputs",
    attempt: 1, lease_until: new Date(Date.now() + 60_000).toISOString() });
  const claim = { workspace_hash: running.workspace_hash, id: running.id, attempt: running.attempt, revision: running.revision };
  let extractions = 0;
  try {
    await withScientific({
      directory, store, env: { SCRAPETX_PYTHON_SCIENCE: "1", SCRAPETX_LEGACY_PRIVATE: "1",
        SCRAPETX_PYTHON_URL: "http://127.0.0.1:1", SCRAPETX_INTERNAL_TOKEN: "k".repeat(48) },
      processor: { configured: true, async extract(files) { extractions++; return extracted(files); } },
    }, async ({ executeClaim }) => {
      const responses = await Promise.all([executeClaim(claim), executeClaim(claim)]);
      const outputs = await Promise.all(responses.map(response => response.text()));
      assert.deepEqual(responses.map(response => response.status).sort(), [200, 409]);
      assert.equal(extractions, 1);
      assert.ok(outputs.some(output => output.includes('"type":"result"')));
      assert.equal(store.get(running.workspace_hash, running.id).revision, running.revision + 1);
      const redispatched = await executeClaim({ ...claim, revision: running.revision + 1 });
      assert.equal(redispatched.status, 409);
      await redispatched.text();
    });
  } finally {
    store.close();
    await rm(directory, { recursive: true, force: true });
  }
});

test("native scientific AI schema, validated inline image and exact value/quote anchoring", async () => {
  let request;
  const gemini = createScientificExtractor({
    env: { AI_PROVIDER: "google", AI_MODEL: "synthetic-test", AI_API_KEY: "synthetic-provider-key" },
    fetchImpl: async (url, options) => {
      request = { url, body: JSON.parse(options.body) };
      return Response.json({ candidates: [{ finishReason: "STOP", content: { parts: [{ text: JSON.stringify({
        measurements: [
          { sourceKey: "T1", metric: "absorbance", originalValueAndUnit: "0.24 AU", quote: sentence },
          { sourceKey: "T1", metric: "absorbance", originalValueAndUnit: "24 AU", quote: sentence },
          { sourceKey: "T2", metric: "absorbance", originalValueAndUnit: "0.24 AU", quote: sentence },
        ],
        figureLabels: [{ sourceKey: "F1", label: "Sample holder" }, { sourceKey: "F9", label: "Unsupported" }],
      }) }] } }] });
    },
  });
  const documents = [{ id: "x", result: extracted([{ id: "file-1", name: "sample.csv", data: "YQ==" }]) }];
  const context = prepareScientificAi(documents, true);
  const validated = validateScientificAi(await gemini.generate(context), context);
  assert.equal(validated.measurements.length, 1);
  assert.equal(validated.figureLabels.length, 1);
  assert.equal(validated.omitted, 3);
  assert.equal(request.body.generationConfig.responseJsonSchema.required[0], "measurements");
  assert.deepEqual(request.body.contents[0].parts.at(-1), { inlineData: { mimeType: "image/png", data: PNG } });
  await assert.rejects(gemini.generate({ ...context, images: [{ ...context.images[0], mediaType: "image/jpeg" }] }), /valid PNG or JPEG/);
  const row = { ...validated.measurements[0], metric: "=FORMULA()", verificationStatus: "human-verified" };
  assert.match(scientificMeasurementCsv([row]), /"'\=FORMULA\(\)"/);
  assert.equal(measurementGroups([row, { ...row, comparator: "<" }, { ...row, dataKind: "predicted" }]).length, 2);
});

test("scientific PostgREST only uses the server key with explicit ownership and revision filters", async () => {
  const requests = [];
  const cloud = createScientificStore({
    env: { SCIENTIFIC_STORAGE: "supabase", SUPABASE_URL: "https://test-example.supabase.co", SCIENTIFIC_SUPABASE_SECRET_KEY: "sb_secret_synthetic-test-key-example" },
    fetchImpl: async (url, options) => { requests.push([url, options]); return Response.json([]); },
  });
  const workspace = sha256(owner);
  await cloud.list(workspace, "research-a");
  await cloud.patch({ workspace_hash: workspace, id: "c".repeat(64), revision: 7 }, { status: "cancelled" });
  assert.equal(requests[0][0].pathname, "/rest/v1/zntx_scientific_jobs");
  assert.equal(requests[0][0].searchParams.get("workspace_hash"), "eq." + workspace);
  assert.equal(requests[0][0].searchParams.get("project_id"), "eq.research-a");
  assert.equal(requests[1][0].searchParams.get("revision"), "eq.7");
  assert.equal(requests[1][1].headers["X-Workspace-Token"], undefined);
  assert.equal(JSON.parse(requests[1][1].body).revision, 8);
});

test("figure jobs keep recognition provisional, isolate revisions, and attach only reviewed chemistry", async () => {
  const stats = {
    formula: "C2H6O", canonicalSmiles: "CCO", connectivitySmiles: "CCO", isomericSmiles: "CCO",
    inchiKey: "LFQSCWFLJHTTHZ-UHFFFAOYSA-N", inchi: "InChI=1S/C2H6O/c1-2-3/h3H,2H2,1H3",
    svg: "<svg></svg>", molfile: "\nEthanol\nM  END\n", properties: [], functionalGroups: [],
    stereochemistry: { specified: 0, unassigned: 0 }, fragments: 1,
  };
  let waitUntilCancelled = false;
  let lateResult;
  let startedModel;
  const entered = new Promise(resolve => { startedModel = resolve; });
  const processor = {
    configured: true,
    extract: async files => {
      const result = extracted(files);
      result.figures[0].caption = "Figure 1 shows the chemical structure of ethanol.";
      result.figures[0].classification = { kind: "chemical-structure", method: "caption-rule" };
      return result;
    },
    molecule: async () => stats,
    compareMolecules: async () => ({ similarity: .75, method: "Fixture" }),
    async recognizeFigure() {
      if (waitUntilCancelled) return new Promise(resolve => { lateResult = resolve; startedModel(); });
      return { engine: "Fixture DECIMER", imageDigest: sha256(Buffer.from(PNG, "base64")),
        candidates: [{ bounds: [0, 0, 1, 1], smiles: "CCO", meanTokenConfidence: .98 }] };
    },
  };
  let calls = 0;
  const ai = { configured: true, signature: "verified-native", async generate(context) {
    calls++;
    assert.equal(context.figureLayout, true);
    return { layout: "chemical-structure", excerpts: [{ sourceKey: "T1", quote: "chemical structure of ethanol." }], limitations: [] };
  } };
  await withScientific({ processor, ai, lookupDrugs: async () => ({ results: [{ cid: 702, inchiKey: stats.inchiKey, name: "Ethanol" }] }) },
    async ({ post, request, wait }) => {
      const doc = await wait((await post("/documents", upload)).data.id);
      const report = await wait((await post("/reports", { documentIds: [doc.id] })).data.id);
      const parent = "/jobs/" + report.id + "/figures";
      const initial = { documentId: doc.id, figureId: "figure-1", mode: "recognize" };
      assert.equal((await post(parent, initial, { project: "research-b" })).status, 404);
      assert.equal((await post(parent, { ...initial, mode: "interpret" })).status, 403);
      assert.equal(calls, 0);
      const job = await wait((await post(parent, initial)).data.id);
      assert.equal(job.result.candidates[0].verification, "needs-review");
      assert.equal(job.reportId, report.id);
      assert.equal((await request(parent)).data.jobs[0].attachments.length, 0);
      assert.equal((await request("/jobs/" + job.id + "/files/vision-original", { token: other })).status, 404);
      const path = "/jobs/" + job.id + "/structures";
      const review = { revision: job.revision, structureId: "region-1", smiles: "CCO", status: "human-verified", attach: true };
      assert.equal((await request(path, { method: "PATCH", data: review })).status, 400);
      const checked = await request(path, { method: "PATCH", data: { ...review, confirmSource: true, lookup: true } });
      assert.equal(checked.status, 200);
      assert.equal(checked.data.result.structures[0].registry.records[0].cid, "702");
      assert.equal((await request(parent)).data.jobs[0].attachments[0].verification, "human-verified");
      assert.equal((await request(path, { method: "PATCH", data: { ...review, confirmSource: true } })).status, 409);
      const sdf = await request("/jobs/" + job.id + "/files/structure-region-1.sdf", { binary: true });
      assert.match(sdf.data.toString(), /\$\$\$\$/);
      assert.match(sdf.data.toString(), /SCRAPETX_FIGURE_SHA256>\n[a-f0-9]{64}/);
      assert.match(sdf.data.toString(), /SCRAPETX_VERIFICATION>\nhuman-verified/);
      const interpreted = await wait((await post(parent, { ...initial, mode: "interpret", shareWithAi: true })).data.id);
      assert.equal(interpreted.result.interpretation.passages[0].quote, "chemical structure of ethanol.");
      assert.equal(calls, 1);
      waitUntilCancelled = true;
      const cancellable = await post(parent, { ...initial, fresh: "cancelled-fixture" });
      await entered;
      const id = cancellable.data.id;
      assert.equal((await post("/jobs/" + id + "/cancel", {})).data.status, "cancelled");
      lateResult({ engine: "Fixture", imageDigest: job.result.source.imageDigest, candidates: [] });
      await delay(45);
      assert.equal((await request("/jobs/" + id)).data.status, "cancelled");
    });
});

test("report-linked intelligence records screening, exact evidence and metered public embeddings", async () => {
  const processor = { configured: true, extract: async files => extracted(files) };
  const title = "Optical measurement outcomes in a prospective cohort of adult volunteers";
  const abstract = "This prospective cohort followed 120 participants. The primary endpoint was change in optical intensity. Outcomes were assessed at 12 months.";
  const outbound = [];
  const searches = [];
  const embedder = createScientificEmbedder({
    env: { AI_PROVIDER: "google", AI_MODEL: "test", AI_API_KEY: "synthetic-test-key", SCIENTIFIC_EMBEDDING_USD_PER_MTOK: "1" },
    fetchImpl: async (url, options) => {
      assert.equal(new URL(url).origin, "https://generativelanguage.googleapis.com");
      const { requests } = JSON.parse(options.body);
      outbound.push(requests.map(request => request.content.parts[0].text));
      assert.deepEqual(requests.map(request => request.taskType), ["RETRIEVAL_QUERY", "RETRIEVAL_DOCUMENT"]);
      return Response.json({
        embeddings: requests.map(() => ({ values: Array.from({ length: 768 }, (_, i) => i === 2 ? 1 : 0) })),
        usageMetadata: { promptTokenCount: 77, totalTokenCount: 77 },
      });
    },
  });
  const findPapers = async query => {
    searches.push(query);
    return { partial: true, retrievedAt: "2026-12-03T00:00:00.000Z",
      sources: [{ name: "Crossref", status: "ok", returned: 1 }, { name: "Europe PMC", status: "error", code: "PROVIDER_TIMEOUT" }],
      papers: [{ title, abstract, url: "https://doi.org/10.0000/fixture", doi: "10.0000/fixture", year: 2022, source: "Crossref" }] };
  };
  await withScientific({ processor, findPapers, embedder }, async ({ post, request, wait })=>{
    const document = await wait((await post("/documents", upload)).data.id);
    const report = await wait((await post("/reports", { documentIds: [document.id] })).data.id);
    const parent = "/jobs/" + report.id + "/intelligence";
    const input = { question: "High blood pressure and optical intensity outcomes", criteria: { fromYear: 2010 }, semanticMode: "public-metadata" };
    const preview = await post("/intelligence/plan", input);
    assert.equal(preview.status, 200);
    assert.equal(preview.data.plan.queries.length, 2);
    assert.equal(searches.length, 0);
    assert.equal((await post(parent, input)).status, 403);
    assert.equal((await post(parent, { ...input, shareWithAi: true }, { project: "research-b" })).status, 404);
    assert.equal((await request(parent, { token: other })).status, 404);
    const queued = await post(parent, { ...input, shareWithAi: true });
    assert.equal(queued.status, 202);
    assert.equal((await post(parent, { ...input, shareWithAi: true })).data.reused, true);
    const job = await wait(queued.data.id);
    assert.equal(job.kind, "analysis");
    assert.equal(job.reportId, report.id);
    assert.equal(job.result.search.partial, true);
    assert.equal(job.result.search.activity[0].sources[1].code, "PROVIDER_TIMEOUT");
    assert.equal(outbound.length, 1);
    assert.equal(outbound[0].length, 2);
    assert.ok(!outbound[0].join("\n").includes(sentence));
    assert.equal(job.usage[0].inputTokens, 77);
    assert.equal(job.usage[0].estimatedUsd, 0.000077);
    assert.equal(job.usage[0].observedBillingUsd, null);
    assert.equal(job.result.retrieval.external, "used");
    const study = job.result.studies.find(item => item.source.doi === "10.0000/fixture");
    assert.equal(study.design.id, "cohort");
    assert.equal(study.ranks.semanticRank, 1);
    assert.equal(study.methodology.find(item => item.id === "endpoint").status, "mention-found");
    assert.equal(study.automated.decision, "include");
    const claim = job.result.claims.find(item => item.studyId === study.id);
    assert.ok([title, abstract].some(text => text.includes(claim.evidence.quote)));
    const patch = (segment, data, options) => request("/jobs/" + job.id + "/" + segment, { method: "PATCH", data, ...options });
    assert.equal((await patch("screening/" + study.id, { decision: "exclude", reason: "Review sample first" }, { project: "research-b" })).status, 404);
    const screened = await patch("screening/" + study.id, { decision: "exclude", reason: "Review sample first" });
    assert.equal(screened.data.result.screeningHistory[0].decision, "exclude");
    assert.equal(screened.data.result.studies.find(item => item.id === study.id).automated.decision, "include");
    assert.equal((await patch("claims/unknown", { status: "human-verified" })).status, 404);
    assert.equal((await patch("claims/" + claim.id, { status: "human-verified" })).data.result.claims.find(item => item.id === claim.id).status, "human-verified");
    const observation = job.result.measurements[0];
    assert.equal(observation.normalized, null);
    assert.equal((await patch("measurements/" + observation.id, { status: "rejected" })).data.result.measurements[0].verificationStatus, "rejected");
    const fresh = await wait((await post(parent, { ...input, shareWithAi: true, fresh: "new-run" })).data.id);
    assert.equal(fresh.usage.length, 0);
    assert.equal(fresh.result.retrieval.semanticCacheHits, 2);
    assert.equal(outbound.length, 1);
    assert.equal((await request(parent)).data.jobs.length, 2);
  });
});
