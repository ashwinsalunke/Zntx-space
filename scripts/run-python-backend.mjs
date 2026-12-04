import "../server/env.js";
import { spawn } from "node:child_process";
import { access } from "node:fs/promises";
import { join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { setTimeout as wait } from "node:timers/promises";
import { internalCredential, pythonExecutable, startPythonApi } from "./python-backend-runtime.mjs";

const root = fileURLToPath(new URL("../", import.meta.url));
const dev = process.argv[2] === "dev";
const env = { ...process.env, NODE_ENV: dev ? "development" : "production" };
const port = Number(env.PORT || 5180);
const legacyPort = Number(env.SCRAPETX_LEGACY_PORT || 5181);
const host = env.HOST || "127.0.0.1";
const validPort = value => Number.isInteger(value) && value > 0 && value <= 65535;
if (!validPort(port) || !validPort(legacyPort) || port === legacyPort)
  throw Error("Choose different valid PORT and SCRAPETX_LEGACY_PORT values.");

const processes = new Set();
let exiting = false;

function close(code) {
  if (exiting) return;
  exiting = true;
  process.exitCode = code;
  for (const child of processes) child.kill("SIGTERM");
  setTimeout(() => { for (const child of processes) child.kill("SIGKILL"); }, 4500).unref();
}

function track(child, name) {
  processes.add(child);
  child.once("error", error => {
    console.error(name + " could not start (" + (error.code || error.name) + ").");
    processes.delete(child);
    close(1);
  });
  child.once("exit", (code, signal) => {
    processes.delete(child);
    if (!exiting) {
      console.error(name + " stopped" + (signal ? " (" + signal + ")" : "."));
      close(code || 1);
    }
  });
  return child;
}

process.once("SIGINT", () => close(0));
process.once("SIGTERM", () => close(0));

try {
  await access(pythonExecutable(root));
  const pythonOrigin = "http://127.0.0.1:" + port;
  const credential = env.SCRAPETX_INTERNAL_TOKEN || internalCredential();
  env.SCRAPETX_INTERNAL_TOKEN = credential;
  env.SCRAPETX_LEGACY_URL = "http://127.0.0.1:" + legacyPort;

  if (env.SCRAPETX_RUN_SCIENCE === "1") {
    const science = join(root, "scientific-service");
    const interpreter = env.SCIENTIFIC_PYTHON ? resolve(env.SCIENTIFIC_PYTHON) : join(science, ".venv", "bin", "python");
    const sciencePort = Number(env.SCRAPETX_SCIENTIFIC_PORT || 8787);
    if (!validPort(sciencePort) || [port, legacyPort].includes(sciencePort)) throw Error("Choose a separate valid scientific worker port.");
    await access(interpreter);
    env.SCIENTIFIC_SERVICE_URL = "http://127.0.0.1:" + sciencePort;
    env.SCIENTIFIC_SERVICE_TOKEN ||= internalCredential();
    track(spawn(interpreter, ["-m", "uvicorn", "scrapetx_science.app:app", "--host", "127.0.0.1",
      "--port", String(sciencePort), "--workers", "1", "--limit-concurrency", "8", "--no-access-log"], { cwd: science, env, stdio: "inherit" }), "Scientific service");
  }

  env.SCRAPETX_PYTHON_MOLECULES ||= env.SCIENTIFIC_SERVICE_URL && /^[A-Za-z0-9_-]{32,128}$/.test(env.SCIENTIFIC_SERVICE_TOKEN || "") ? "1" : "0";
  env.SCRAPETX_PYTHON_SCIENCE ||= "1";
  env.SCRAPETX_PYTHON_DOCKING ||= "1";
  track(startPythonApi({ root, cwd: root, host, port, env, output: "inherit" }), "FastAPI");
  let ready = false;
  const deadline = Date.now() + 12000;
  while (!ready && !exiting && Date.now() < deadline) {
    const response = await fetch(pythonOrigin + "/healthz", { signal: AbortSignal.timeout(300) }).catch(() => null);
    ready = response?.ok === true;
    await response?.body?.cancel();
    if (!ready) await wait(100);
  }
  if (!ready) throw Error("FastAPI did not become ready.");
  track(spawn(process.execPath, [...(dev ? ["--watch"] : []), "server/index.js"], {
    cwd: root, env: { ...env, HOST: "127.0.0.1", PORT: String(legacyPort), SCRAPETX_LEGACY_PRIVATE: "1", SCRAPETX_PYTHON_URL: pythonOrigin },
    stdio: "inherit",
  }), "Compatibility API");
  if (dev) track(spawn(process.execPath, [join(root, "node_modules", "vite", "bin", "vite.js"), "--host", "127.0.0.1",
    "--port", env.SCRAPETX_VITE_PORT || "5173"], {
    cwd: root, env: { ...env, SCRAPETX_API_ORIGIN: pythonOrigin }, stdio: "inherit",
  }), "Vite");
} catch (error) {
  const message = error.code === "ENOENT"
    ? "Install the backend and scientific Python environments as described in docs/python-backend.md."
    : error.message;
  console.error(message);
  close(1);
}
