import test from "node:test";
import assert from "node:assert/strict";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import express from "express";
import { createScientificRouter } from "../server/scientific/router.js";
import { createScientificExtractor } from "../server/ai.js";
import { createScientificStore } from "../server/scientific/store.js";
import { sha256 } from "../server/scientific/jobs.js";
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
  try { return await run({ request, post, get, wait }); }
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
  assert.equal(requests[0][0].searchParams.get("project_id"), 'eq."research-a"');
  assert.equal(requests[1][0].searchParams.get("revision"), "eq.7");
  assert.equal(requests[1][1].headers["X-Workspace-Token"], undefined);
  assert.equal(JSON.parse(requests[1][1].body).revision, 8);
});
