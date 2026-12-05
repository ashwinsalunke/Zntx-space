import assert from "node:assert/strict";
import { createHash, randomBytes, randomUUID } from "node:crypto";
import { execFileSync } from "node:child_process";

const hash = value => createHash("sha256").update(value).digest("hex");
const recordId = () => randomUUID().replaceAll("-", "");

export async function verifyLaboratory({ origin, workspace, project, otherProject, cloud, references, python, benchmark, verifyResearch }) {
  const path = "/api/lab/projects/" + project;
  const lab = (method, route, token, body, scope = {}) => fetch(origin + route, {
    method,
    headers: { "Content-Type": "application/json", "X-Workspace-Token": workspace,
      "X-Research-Project": project, ...(token ? { "X-Lab-Token": token } : {}), ...scope },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  async function json(method, route, token, body, status = 200) {
    const response = await lab(method, route, token, body);
    const result = await response.json();
    assert.equal(response.status, status, route + ": " + (result.error || response.status));
    return result;
  }
  async function denied(method, route, token, expected, body, scope) {
    const response = await lab(method, route, token, body, scope);
    assert.equal(response.status, expected);
    await response.body?.cancel();
  }

  const owner = (await json("POST", "/api/lab/identity/bootstrap", "", { label: "Synthetic fixture owner" }, 201)).key;
  const member = await json("POST", "/api/lab/identities", owner, { label: "Fixture reviewer", role: "reviewer" }, 201);
  const reviewer = member.key;
  await denied("GET", path, "", 401);
  await denied("GET", path, owner, 401, undefined, { "X-Workspace-Token": randomBytes(32).toString("hex") });
  async function create(kind, title, data) {
    const id = recordId();
    const response = await json("POST", path + "/records", owner, { id, kind, title, data }, 201);
    return { id, route: path + "/records/" + id, version: response.version };
  }
  const change = (record, n, action, data = {}, token = owner, status = 201) =>
    json("PATCH", record.route, token, { expectedRevision: n, action, ...data }, status);
  const review = (record, n) => change(record, n, "review", {
    decision: "approve", note: "Compared the fixture against the original records.",
  }, reviewer);

  const protocol = await create("protocol", "Optical reference review", { fields: { purpose: "Inspect supplied synthetic data." },
    steps: ["Verify the reference file identity and units."] });
  await change(protocol, 1, "submit");
  const approved = await review(protocol, 2);
  const links = [
    { kind: "report", id: references.report },
    { kind: "molecule", id: references.molecule },
    { kind: "measurement", id: references.measurement, parentId: references.document },
    { kind: "analysis", id: references.analysis, parentId: references.report },
    { kind: "file", id: references.file, parentId: references.document },
    { kind: "snapshot", id: references.snapshot, parentId: references.graph },
    { kind: "digitized", id: String(references.digitization), parentId: references.figure },
  ];
  const record = await create("experiment", "Recorded optical calibration", { fields: {
    objective: "Describe the supplied calibration readings.", dependentVariables: "Signal, AU",
    design: "Retrospective inspection of synthetic observations.", controls: "Reference series", replicates: 3,
  }, protocol: { id: protocol.id, revision: 3 }, links });
  assert.equal(record.version.entry.data.protocol.digest, approved.version.digest);
  await denied("GET", record.route.replace(project, otherProject), owner, 404, undefined, { "X-Research-Project": otherProject });
  await denied("PATCH", record.route, reviewer, 403, { expectedRevision: 1, action: "archive" });
  await change(record, 1, "submit_design");
  await review(record, 2);
  await change(record, 3, "start");
  const observed = await change(record, 4, "observe", { observation: {
    note: "Recorded from the synthetic calibration file.", value: "61", unit: "%",
    sourceKeys: [record.version.entry.data.links[2].key],
  } });
  await change(record, 5, "complete");
  const previous = observed.version.entry.data.observations[0].id;
  const corrected = await change(record, 6, "correct", { observation: { note: "Checked source transcription.",
    value: "62", unit: "%", corrects: previous, reason: "Synthetic correction exercise." } });
  assert.deepEqual(corrected.version.entry.data.observations.map(row => row.value), ["61", "62"]);

  const formulation = {
    batchSize: { amount: "0.02", unit: "kg" }, ingredients: [
      { name: "Inert optical tracer", role: "Active ingredient", amount: "2000", unit: "mg" },
      { name: "Reference beads", role: "Excipient", amount: "18", unit: "g" },
    ],
  };
  const composition = await create("formulation", "Synthetic optical batch", { composition: formulation,
    related: [{ id: record.id, revision: 7 }] });
  assert.equal(composition.version.entry.data.calculation.knownTotalGrams, "20");
  assert.deepEqual(composition.version.entry.data.calculation.ingredients.map(row => row.weightPercent), ["10", "90"]);
  await denied("PATCH", composition.route, owner, 422, { action: "edit", expectedRevision: 1,
    data: { composition: { ...formulation, batchSize: { amount: "20", unit: "mL" } } } });
  const competing = await Promise.all(["A", "B", "C", "D"].map(label => lab("PATCH", composition.route, owner, {
    expectedRevision: 1, action: "edit", data: { fields: { batchId: label } },
  })));
  assert.deepEqual(competing.map(response => response.status).sort(), [201, 409, 409, 409]);
  await Promise.all(competing.map(response => response.body?.cancel()));

  const report = await create("report", "Optical calibration report", { fields: { abstract: "Research fixture summary." },
    related: [{ id: record.id, revision: 7 }, { id: composition.id, revision: 2 }] });
  const graph = await json("GET", path + "/graph?q=Recorded+optical+calibration&depth=2", owner);
  const edge = graph.edges.find(row => row.predicate === "has-observation");
  assert.ok(edge);
  const proof = await json("GET", path + "/graph?version=" + graph.version + "&edge=" + edge.id, owner);
  assert.equal(proof.evidence[0].source.location.sha256, corrected.version.digest);
  let researchReady = corrected.version;
  if (verifyResearch) {
    await change(record, 7, "submit");
    researchReady = (await review(record, 8)).version;
  }
  const docx = await lab("GET", report.route + "/exports/docx", owner);
  assert.equal(docx.status, 200);
  assert.ok(docx.headers.get("content-type").includes("wordprocessingml"));
  const zip = await lab("GET", report.route + "/exports/zip", owner);
  assert.equal(zip.status, 200);
  const evidence = Buffer.from(await zip.arrayBuffer());
  const checkZip = [
    "import sys, io, json, hashlib, zipfile",
    "with zipfile.ZipFile(io.BytesIO(sys.stdin.buffer.read())) as z:",
    "    m=json.loads(z.read('manifest.json'))",
    "    assert not m['omissions'], m['omissions']",
    "    assert all(hashlib.sha256(z.read(p)).hexdigest()==digest for p,digest in m['files'].items())",
    "    assert any(p.startswith('datasets/') and p.endswith('/original.csv') for p in z.namelist())",
    "    assert any(p.startswith('digitized/') for p in z.namelist())",
    "    assert '2.5' in z.read('report.md').decode()",
  ].join("\n");
  execFileSync(python, ["-c", checkZip], { input: evidence });
  const word = Buffer.from(await docx.arrayBuffer());
  execFileSync(python, ["-c", "import sys, io, zipfile; z=zipfile.ZipFile(io.BytesIO(sys.stdin.buffer.read())); assert b'2.5' in z.read('word/document.xml')"], { input: word });

  if (benchmark) {
    for (let batch = 0; batch < 5; batch++) {
      await Promise.all(Array.from({ length: 4 }, (_, i) => create("sample", "Synthetic optical sample " + (batch * 4 + i), {
        fields: { sampleId: "OPT-" + (batch * 4 + i), supplier: "In-house fixture catalog" },
        links: [{ kind: "molecule", id: references.molecule }],
      })));
    }
    for (const [check, route] of [["record", record.route], ["graph", path + "/graph?q=Recorded+optical+calibration&depth=2"]]) {
      const times = [];
      for (let batch = 0; batch < 4; batch++) {
        times.push(...await Promise.all(Array.from({ length: 8 }, async () => {
          const start = performance.now();
          const packet = await json("GET", route, owner);
          assert.ok(check === "record" ? packet.version.digest : packet.edges.some(edge => edge.predicate === "has-observation"));
          return performance.now() - start;
        })));
      }
      times.sort((a, b) => a - b);
      console.log("LAB BENCHMARK " + JSON.stringify({ check, storage: cloud ? "Local PostgREST" : "SQLite", projectRecords: 24,
        requests: times.length, concurrency: 8, p50Ms: +((times[15] + times[16]) / 2).toFixed(2), p95Ms: +times[30].toFixed(2) }));
    }
  }
  if (cloud) {
    const headers = { apikey: cloud.SUPABASE_PUBLISHABLE_KEY, "X-Workspace-Token": workspace, "Content-Type": "application/json" };
    for (const table of ["zntx_lab_members", "zntx_lab_records", "zntx_lab_revisions"]) {
      const response = await fetch(cloud.SUPABASE_URL + "/rest/v1/" + table + "?select=*", { headers });
      assert.ok([401, 403, 404].includes(response.status));
      await response.body?.cancel();
    }
    const response = await fetch(cloud.SUPABASE_URL + "/rest/v1/rpc/zntx_lab_member_change", {
      method: "POST", headers, body: JSON.stringify({ p_workspace: hash(workspace), p_actor: null, p_action: "bootstrap", p_member: {} }),
    });
    assert.ok([401, 403, 404].includes(response.status));
    await response.body?.cancel();
    const parameters = new URLSearchParams({ p_workspace: hash(workspace), p_project: project });
    const heads = await fetch(cloud.SUPABASE_URL + "/rest/v1/rpc/zntx_lab_heads?" + parameters, { headers });
    assert.ok([401, 403, 404].includes(heads.status));
    await heads.body?.cancel();
  }
  const reopen = async () => {
    const reopened = await json("GET", record.route, owner);
    assert.equal(reopened.version.digest, researchReady.digest);
    assert.equal(reopened.version.entry.data.protocol.digest, approved.version.digest);
    const history = await json("GET", record.route + "/revisions", owner);
    assert.equal(history.revisions.length, researchReady.revision);
    const again = await lab("GET", report.route + "/exports/zip", owner);
    assert.equal(again.status, 200);
    assert.deepEqual(Buffer.from(await again.arrayBuffer()), evidence);
    console.log("PASS: lab isolation, independent review, exact revisions, estimates, graph evidence, Office export, ZIP integrity and restart.");
  };
  return Object.assign(reopen, { research: verifyResearch ? { owner, reviewer, member: member.actor.id,
    record: record.id, revision: researchReady.revision, digest: researchReady.digest } : null });
}
