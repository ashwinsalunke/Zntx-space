// Exercise the real HTTP boundary with synthetic data and disposable SQLite.
import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { createHash, randomBytes, randomUUID } from "node:crypto";
import { cp, mkdtemp, readFile, rm, symlink } from "node:fs/promises";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import { fileURLToPath } from "node:url";
import { measurementGroups, SCIENCE_UPLOAD_TYPE, scientificMeasurementCsv } from "../shared/scientific-data.js";
import { createScientificStore } from "../server/scientific/store.js";

const root = fileURLToPath(new URL("../", import.meta.url));
const staging = await mkdtemp(join(tmpdir(), "scrapetx-scientific-"));
const serviceToken = randomBytes(32).toString("hex");
const workspace = randomBytes(32).toString("hex");
const projectId = randomUUID();
let apiProcess, scientificProcess;
let errors = "";
const stageDirectory = process.env.SCIENTIFIC_STAGING_DIR;

function stagingConnection() {
  if (!stageDirectory) return null;
  const result = JSON.parse(execFileSync("npx", ["--yes", "supabase@3.5.0", "status", "--workdir", resolve(stageDirectory), "-o", "json"],
    { encoding: "utf8", stdio: ["ignore", "pipe", "ignore"] }));
  const url = new URL(result.API_URL || result.PROJECT_URL);
  assert.ok(url.protocol === "http:" && ["127.0.0.1", "localhost", "[::1]"].includes(url.hostname) && url.port, "Use an isolated local Supabase stack.");
  assert.ok(result.SECRET_KEY?.startsWith("sb_secret_") && result.PUBLISHABLE_KEY?.startsWith("sb_publishable_"), "The local stack must expose modern server and client keys.");
  return {
    SCIENTIFIC_STORAGE: "supabase",
    SUPABASE_URL: url.origin,
    SUPABASE_PUBLISHABLE_KEY: result.PUBLISHABLE_KEY,
    SCIENTIFIC_SUPABASE_SECRET_KEY: result.SECRET_KEY,
  };
}

async function freePort() {
  const server = createServer();
  await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
  const port = server.address().port;
  await new Promise(resolve => server.close(resolve));
  return port;
}
async function stop(child) {
  if (!child?.pid || child.exitCode !== null || child.signalCode !== null) return;
  const exited = new Promise(resolve => child.once("exit", resolve));
  child.kill("SIGTERM");
  const deadline = setTimeout(() => child.kill("SIGKILL"), 3500);
  deadline.unref();
  await exited;
  clearTimeout(deadline);
}
function launch(command, args, cwd, env) {
  const child = spawn(command, args, { cwd, env: { PATH: process.env.PATH, ...env }, stdio: ["ignore", "ignore", "pipe"] });
  child.stderr.on("data", chunk => { errors = (errors + chunk).slice(-2000); });
  child.on("error", failure => { errors = failure.code || failure.name; });
  return child;
}
async function eventually(check, message) {
  for (let attempt = 0; attempt < 100; attempt++) {
    const found = await check();
    if (found) return found;
    await delay(100);
  }
  throw Error(message + (errors ? "\n" + errors : ""));
}

try {
  const cloud = stagingConnection();
  await Promise.all(["server", "shared", "package.json"].map(target => cp(join(root, target), join(staging, target), { recursive: true })));
  await symlink(join(root, "node_modules"), join(staging, "node_modules"), "dir");
  const sciencePort = await freePort();
  const apiPort = await freePort();
  const scientificDirectory = join(root, "scientific-service");
  const python = process.env.SCIENTIFIC_PYTHON ? resolve(process.env.SCIENTIFIC_PYTHON) : join(scientificDirectory, ".venv", "bin", "python");
  scientificProcess = launch(python, ["-m", "uvicorn", "scrapetx_science.app:app", "--host", "127.0.0.1", "--port", String(sciencePort), "--no-access-log"],
    scientificDirectory, { SCIENTIFIC_SERVICE_TOKEN: serviceToken });
  const scientificOrigin = "http://127.0.0.1:" + sciencePort;
  function startApi() {
    return launch(process.execPath, ["server/index.js"], staging, {
      HOST: "127.0.0.1", PORT: String(apiPort), NODE_ENV: "production",
      SCIENTIFIC_SERVICE_URL: scientificOrigin, SCIENTIFIC_SERVICE_TOKEN: serviceToken,
      ...cloud,
    });
  }
  const origin = "http://127.0.0.1:" + apiPort;
  const call = async (method, path, body, extra = {}) => {
    const response = await fetch(origin + path, {
      method, headers: {
        "X-Workspace-Token": workspace, "X-Research-Project": projectId,
        "Content-Type": "application/json", ...extra,
      }, body: body ? JSON.stringify(body) : undefined,
    });
    assert.ok(response.ok, path + " returned " + response.status);
    return response.json();
  };
  const ready = async () => eventually(async () => {
    const status = await call("GET", "/api/scientific/status").catch(() => null);
    return status?.ready && status;
  }, "The scientific services did not become ready. Install scientific-service/requirements-full.txt.");
  async function completed(id) {
    return eventually(async () => {
      const job = await call("GET", "/api/scientific/jobs/" + id);
      if (job.status === "failed") assert.fail(job.error);
      return job.status === "completed" && job;
    }, "The scientific job did not complete.");
  }
  apiProcess = startApi();
  const status = await ready();
  assert.equal(status.features.rdkit, true, "Install the optional RDKit dependency for this verification.");
  assert.equal((await fetch(scientificOrigin + "/v1/health")).status, 401);
  await call("PUT", "/api/records/projects/" + projectId, { type: "research-project", title: "Synthetic verification" });
  const files = await Promise.all(["optical-standards.xml", "calibration.csv"].map(async name => ({
    name, data: (await readFile(join(root, "fixtures", "scientific", name))).toString("base64"),
  })));
  const upload = await call("POST", "/api/scientific/documents", { authorized: true, files }, { "Content-Type": SCIENCE_UPLOAD_TYPE });
  const duplicate = await call("POST", "/api/scientific/documents", { authorized: true, files: [...files].reverse() }, { "Content-Type": SCIENCE_UPLOAD_TYPE });
  assert.equal(duplicate.id, upload.id);
  assert.equal(duplicate.reused, true);
  const document = await completed(upload.id);
  assert.equal(document.result.format, "jats");
  assert.equal(document.result.measurements.length, 8);
  assert.ok(measurementGroups(document.result.measurements).some(group => group.rows.length === 2));
  assert.ok(document.result.measurements.every(row => row.evidence.documentId === document.id && row.evidence.location.sha256));
  const exported = scientificMeasurementCsv(document.result.measurements);
  assert.match(exported, /calibration\.csv/);
  assert.match(exported, /Optical standards/);
  const molecule = await call("POST", "/api/scientific/molecules", { smiles: "CCO", label: "Ethanol (fixture)" });
  const calculated = await completed(molecule.id);
  assert.equal(calculated.result.formula, "C2H6O");
  const report = await call("POST", "/api/scientific/reports", { title: "Synthetic verification", documentIds: [document.id], moleculeIds: [molecule.id] });
  await completed(report.id);
  const differentProject = randomUUID();
  await call("PUT", "/api/records/projects/" + differentProject, { type: "research-project", title: "Other verification scope" });
  assert.deepEqual((await call("GET", "/api/scientific/jobs", null, { "X-Research-Project": differentProject })).jobs, []);
  const ownJobs = await call("GET", "/api/scientific/jobs");
  assert.ok(ownJobs.jobs.some(job => job.id === report.id && job.projectId === projectId));
  await stop(apiProcess);
  let interruptedJob, leasedJob, cloudStore;
  if (cloud) {
    const browserRequest = await fetch(cloud.SUPABASE_URL + "/rest/v1/zntx_scientific_jobs?select=id", {
      headers: { apikey: cloud.SUPABASE_PUBLISHABLE_KEY, "X-Workspace-Token": workspace },
    });
    assert.ok([401, 403].includes(browserRequest.status), "Browser credentials must lack direct scientific-table privileges.");
    await browserRequest.body?.cancel();
    cloudStore = createScientificStore({ env: cloud });
    const fixture = {
      workspace_hash: createHash("sha256").update(workspace).digest("hex"), id: randomBytes(32).toString("hex"),
      project_id: projectId, kind: "molecule", title: "Interrupted fixture", input_bytes: 0,
      input: { smiles: "CCO", label: "Recovered calculation" },
    };
    const row = await cloudStore.create(fixture);
    const lease = await cloudStore.patch(row, { status: "running", stage: "Fixture interrupted", lease_until: "2020-01-01T00:00:00.000Z", attempt: 1 });
    assert.equal(await cloudStore.patch(row, { status: "cancelled" }), null);
    assert.equal(lease.status, "running");
    interruptedJob = row.id;
    const future = await cloudStore.create({ ...fixture, id: randomBytes(32).toString("hex") });
    leasedJob = await cloudStore.patch(future, {
      status: "running", stage: "Fixture active", lease_until: new Date(Date.now() + 120_000).toISOString(), attempt: 1,
    });
  }
  apiProcess = startApi();
  await ready();
  assert.equal((await call("GET", "/api/scientific/jobs/" + report.id)).result.documentIds[0], document.id);
  if (interruptedJob) {
    await eventually(async () => (await call("GET", "/api/scientific/jobs/" + interruptedJob)).stage === "Interrupted", "The expired PostgreSQL lease did not recover.");
    await call("POST", "/api/scientific/jobs/" + interruptedJob + "/retry", {});
    assert.equal((await completed(interruptedJob)).attempt, 2);
    const cancelPath = "/api/scientific/jobs/" + leasedJob.id + "/cancel";
    const outsider = await fetch(origin + cancelPath, { method: "POST", headers: { "X-Workspace-Token": randomBytes(32).toString("hex") } });
    assert.equal(outsider.status, 404);
    assert.equal((await call("POST", cancelPath, {})).status, "cancelled");
    assert.equal(await cloudStore.patch(leasedJob, { stage: "Late worker update" }), null);
    assert.equal((await call("GET", "/api/scientific/jobs/" + leasedJob.id)).status, "cancelled");
  }
  const svg = await fetch(origin + "/api/scientific/jobs/" + molecule.id + "/files/structure", { headers: { "X-Workspace-Token": workspace } });
  assert.match(svg.headers.get("content-type"), /image\/svg\+xml/);
  assert.match(await svg.text(), /<svg/);
  assert.equal((await fetch(origin + "/api/scientific/jobs/" + document.id, { headers: { "X-Workspace-Token": randomBytes(32).toString("hex") } })).status, 404);
  console.log("PASS (" + (cloud ? "isolated Supabase/PostgREST" : "SQLite") + "): authenticated FastAPI, JATS/supplements, CSV provenance, project isolation, deduplication, RDKit and report reopen.");
  if (cloud) console.log("PASS: browser-role denial, workspace-scoped cancellation, stale-write rejection and PostgreSQL lease recovery with a retry.");
} finally {
  await Promise.all([stop(apiProcess), stop(scientificProcess)]);
  await rm(staging, { recursive: true, force: true });
}
