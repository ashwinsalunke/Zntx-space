// Exercise the real HTTP boundary with synthetic data and disposable SQLite.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { randomBytes, randomUUID } from "node:crypto";
import { cp, mkdtemp, readFile, rm, symlink } from "node:fs/promises";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import { fileURLToPath } from "node:url";
import { measurementGroups, SCIENCE_UPLOAD_TYPE } from "../shared/scientific-data.js";

const root = fileURLToPath(new URL("../", import.meta.url));
const staging = await mkdtemp(join(tmpdir(), "scrapetx-scientific-"));
const serviceToken = randomBytes(32).toString("hex");
const workspace = randomBytes(32).toString("hex");
const projectId = randomUUID();
let apiProcess, scientificProcess;
let errors = "";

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
  const document = await completed(upload.id);
  assert.equal(document.result.format, "jats");
  assert.equal(document.result.measurements.length, 8);
  assert.ok(measurementGroups(document.result.measurements).some(group => group.rows.length === 2));
  assert.ok(document.result.measurements.every(row => row.evidence.documentId === document.id && row.evidence.location.sha256));
  const molecule = await call("POST", "/api/scientific/molecules", { smiles: "CCO", label: "Ethanol (fixture)" });
  const calculated = await completed(molecule.id);
  assert.equal(calculated.result.formula, "C2H6O");
  const report = await call("POST", "/api/scientific/reports", { title: "Synthetic verification", documentIds: [document.id], moleculeIds: [molecule.id] });
  await completed(report.id);
  await stop(apiProcess);
  apiProcess = startApi();
  await ready();
  assert.equal((await call("GET", "/api/scientific/jobs/" + report.id)).result.documentIds[0], document.id);
  const svg = await fetch(origin + "/api/scientific/jobs/" + molecule.id + "/files/structure", { headers: { "X-Workspace-Token": workspace } });
  assert.match(svg.headers.get("content-type"), /image\/svg\+xml/);
  assert.match(await svg.text(), /<svg/);
  assert.equal((await fetch(origin + "/api/scientific/jobs/" + document.id, { headers: { "X-Workspace-Token": randomBytes(32).toString("hex") } })).status, 404);
  console.log("PASS: authenticated FastAPI, JATS and supplement extraction, evidence-bound graph groups, RDKit, persistent report and workspace isolation.");
} finally {
  await Promise.all([stop(apiProcess), stop(scientificProcess)]);
  await rm(staging, { recursive: true, force: true });
}
