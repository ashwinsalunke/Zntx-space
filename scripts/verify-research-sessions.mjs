import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { randomBytes } from "node:crypto";
import { setTimeout as delay } from "node:timers/promises";

function percentiles(timings) {
  const sorted = timings.toSorted((a, b) => a - b);
  const at = fraction => +sorted[Math.ceil(fraction * sorted.length) - 1].toFixed(2);
  return { requests: sorted.length, p50Ms: at(.50), p95Ms: at(.95) };
}

export async function verifyResearchSessions({ origin, workspace, project, otherProject, cloud, python, references, laboratory }) {
  const path = "/api/research-sessions/" + project;
  const call = (method, route, body, key, scope = {}) => fetch(origin + route, {
    method, headers: { "Content-Type": "application/json", "X-Workspace-Token": workspace, "X-Research-Project": project,
      ...(key ? { "X-Lab-Token": key } : {}), ...scope },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  async function json(method, route, body, key, expected = [200]) {
    const response = await call(method, route, body, key);
    const result = await response.json();
    assert.ok(expected.includes(response.status), route + " returned " + response.status + " " + (result.error || ""));
    return result;
  }
  async function check(method, route, expected, { body, key, scope } = {}) {
    const response = await call(method, route, body, key, scope);
    assert.equal(response.status, expected, route);
    await response.body?.cancel();
  }
  async function wait(id, key) {
    for (let poll = 0; poll < 140; poll++) {
      const session = await json("GET", path + "/" + id, undefined, key);
      assert.notEqual(session.status, "failed", session.error);
      if (session.status === "completed") return session;
      await delay(60);
    }
    assert.fail("The research session did not complete.");
  }
  const preview = async (request, key) => (await json("POST", path + "/plan", request, key)).plan;
  const submit = (request, approvePlan, key) => json("POST", path, { request, approvePlan }, key, [200, 202]);
  async function run(request, key) {
    const start = performance.now();
    const plan = await preview(request, key);
    const { session } = await submit(request, plan.id, key);
    const result = await wait(session.id, key);
    assert.equal(result.output.planId, plan.id);
    assert.equal(result.output.usage.publicRequests, 0);
    assert.equal(result.output.usage.modelRequests, 0);
    assert.equal(result.output.usage.estimatedUsd, 0);
    assert.equal(result.output.usage.toolCalls, plan.steps.length);
    return { result, elapsed: performance.now() - start };
  }

  const context = await json("GET", path + "/context");
  assert.equal(context.labAuthorized, false);
  assert.ok(context.documents.some(row => row.id === references.document));
  const report = await json("GET", path + "/context/" + references.report);
  assert.ok(report.analyses.some(row => row.id === references.statistics.id));
  const { id: analysis, datasetId } = references.statistics;
  const target = references.statistics.result.metrics.find(row => row.id === "inverse");
  const request = { question: "Verify optical calibration and compare signal evidence", reportId: references.report,
    artifacts: [{ kind: "analysis", id: analysis }, { kind: "screening", id: references.screening }],
    calculation: { datasetId, column: "signal", unit: "AU" }, claims: [
      { text: target.label + ": " + target.value + " mg/L", value: String(target.value), unit: "mg/L", sourceId: analysis },
      { text: "The reference standards always cause more accurate measurements." },
    ] };
  const plan = await preview(request);
  assert.deepEqual(plan.steps.map(row => row.tool), ["documents", "screening", "chemistry", "statistics", "calculate", "retrieve", "verify", "report"]);
  assert.equal(plan.budget.providerRequests, 0);
  await check("POST", path, 409, { body: { request, approvePlan: "invalid" } });
  await check("GET", path, 404, { scope: { "X-Research-Project": otherProject } });
  const copies = await Promise.all(Array.from({ length: 4 }, () => submit(request, plan.id)));
  assert.equal(new Set(copies.map(row => row.session.id)).size, 1);
  assert.equal(copies.filter(row => !row.reused).length, 1);
  const session = await wait(copies[0].session.id);
  const { output } = session;
  const values = output.evidence.filter(row => row.kind === "calculation");
  const concentration = values.find(row => row.metadata.metricId === "inverse");
  assert.equal(concentration.value.unit, "mg/L");
  assert.ok(Math.abs(concentration.value.number - 2.5) < 1e-12);
  assert.equal(concentration.metadata.datasetId, datasetId);
  assert.equal(concentration.metadata.rowCount, 5);
  assert.equal(values.find(row => row.metadata.metricId === "g1-mean").value.number, 5);
  assert.deepEqual(output.verification.checks.map(row => row.status), ["numeric-match", "abstain"]);
  assert.equal(output.verification.checks[0].evidenceIds[0], concentration.id);
  assert.ok(output.evidence.some(row => row.kind === "curated-record" && row.metadata.inchiKey));
  assert.ok(output.statements.every(row => output.evidence.some(source => source.id === row.evidenceId)));
  assert.equal(output.usage.modelRequests, 0);
  assert.equal(output.usage.toolCalls, plan.steps.length);
  const route = path + "/" + session.id;
  await check("GET", route, 404, { scope: { "X-Workspace-Token": randomBytes(32).toString("hex") } });
  await check("GET", route.replace(project, otherProject), 404, { scope: { "X-Research-Project": otherProject } });
  const review = { revision: session.revision, decision: "accepted-for-review", note: "Checked the private fixture against its units." };
  await json("POST", route + "/review", review, undefined, [201]);
  await check("POST", route + "/review", 409, { body: review });
  const exported = await json("GET", route + "/export/json");
  assert.equal(exported.verification.checks[0].text, undefined);
  assert.ok(exported.reproducibility.tools.some(row => row.tool === "statistics"));
  assert.ok(exported.evidence.every(row => !row.quote || row.licenseUrl));
  const markdown = await (await call("GET", route + "/export/md")).text();
  const reading = concentration.value.original + " mg/L";
  assert.ok(markdown.includes(reading));
  assert.match(markdown, /Research limitations|Limitations/);
  const word = await call("GET", route + "/export/docx");
  assert.match(word.headers.get("content-type"), /wordprocessingml/);
  execFileSync(python, ["-c", "import sys, io, zipfile; z=zipfile.ZipFile(io.BytesIO(sys.stdin.buffer.read())); assert sys.argv[1].encode() in z.read('word/document.xml')", reading],
    { input: Buffer.from(await word.arrayBuffer()) });

  const graph = references.graph;
  const figures = references.figure;
  const labContext = await json("GET", path + "/context", undefined, laboratory.reviewer);
  assert.ok(labContext.laboratory.some(row => row.id === laboratory.record && row.revision === laboratory.revision));
  const privateRequest = { question: "Review recorded optical calibration", artifacts: [
    { kind: "lab", id: laboratory.record, revision: laboratory.revision },
  ] };
  await check("POST", path + "/plan", 403, { body: privateRequest });
  await check("POST", path + "/plan", 404, { key: laboratory.reviewer, body: { ...privateRequest,
    artifacts: [{ ...privateRequest.artifacts[0], revision: laboratory.revision - 1 }] } });
  const tested = await Promise.all([
    run({ question: "Review Optical compound A", reportId: graph.report, artifacts: [
      { kind: "graph", id: graph.version }, { kind: "snapshot", id: graph.snapshot, parentId: graph.version },
    ] }),
    run({ question: "Inspect the calibration chart", reportId: figures.report, artifacts: [{ kind: "figure", id: figures.id }] }),
    run(privateRequest, laboratory.reviewer),
  ]);
  assert.ok(tested[0].result.output.verification.findings.some(row => row.code === "conflicting-graph-evidence"));
  const figure = tested[1].result.output.evidence.find(row => row.kind === "figure");
  assert.equal(figure.metadata.documentId, figures.document);
  assert.equal(figure.locator.page, 1);
  assert.ok(tested[1].result.output.evidence.some(row => row.kind === "digitized-estimate" && row.metadata.points === 1));
  const lab = tested[2].result;
  assert.equal(lab.privateLabContext, true);
  const readings = lab.output.evidence.filter(row => row.kind === "observation");
  assert.deepEqual(readings.map(row => [row.value.original, row.value.unit, row.locator.sha256]), [["62", "%", laboratory.digest]]);
  const labRoute = path + "/" + lab.id;
  await check("GET", labRoute, 404);
  await check("GET", labRoute, 404, { key: laboratory.owner });
  assert.equal((await json("GET", path)).sessions.some(row => row.id === lab.id), false);
  assert.equal((await json("GET", path, undefined, laboratory.reviewer)).sessions.some(row => row.id === lab.id), true);
  await check("GET", labRoute + "/export/json", 404);
  if (cloud) {
    const headers = { apikey: cloud.SUPABASE_PUBLISHABLE_KEY, "X-Workspace-Token": workspace };
    const denied = await fetch(cloud.SUPABASE_URL + "/rest/v1/zntx_research_sessions?select=*", { headers });
    assert.ok([401, 403].includes(denied.status), "A browser credential must have no direct steward privileges.");
    await denied.body?.cancel();
  }

  const timings = [];
  for (let batch = 0; batch < 2; batch++) {
    timings.push(...await Promise.all(Array.from({ length: 4 }, async (_, index) => {
      const result = await run({ question: "Verify optical absorbance reading " + (batch * 4 + index + 1),
        documentIds: [references.document] });
      assert.ok(result.result.output.statements.length);
      return result.elapsed;
    })));
  }
  const readTimings = [];
  for (let batch = 0; batch < 4; batch++) {
    readTimings.push(...await Promise.all(Array.from({ length: 8 }, async () => {
      const start = performance.now();
      assert.equal((await json("GET", route)).output.planId, plan.id);
      return performance.now() - start;
    })));
  }
  console.log("RESEARCH BENCHMARK " + JSON.stringify({ storage: cloud ? "Local PostgREST" : "SQLite",
    documentSessions: { concurrency: 4, ...percentiles(timings) }, savedResults: { concurrency: 8, ...percentiles(readTimings) },
    examples: ["graph", "figure", "lab"].map((name, index) => [name, +tested[index].elapsed.toFixed(2)]), tokens: 0, estimatedUsd: 0 }));
  return async () => {
    const saved = await json("GET", route);
    assert.equal(saved.output.humanReviews[0].note, review.note);
    assert.equal(saved.output.planId, plan.id);
    assert.equal((await json("GET", labRoute, undefined, laboratory.reviewer)).output.evidence[0].locator.sha256, laboratory.digest);
    await json("DELETE", "/api/lab/identities/" + laboratory.member, undefined, laboratory.owner);
    await check("GET", labRoute, 401, { key: laboratory.reviewer });
    await json("DELETE", route);
    await check("GET", route, 404);
    console.log("PASS: approved research plans, deterministic calculations, graph and figures, private lab review, scoped exports, job deduplication, restart and deletion.");
  };
}
