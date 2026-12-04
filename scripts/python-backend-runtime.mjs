import { spawn } from "node:child_process";
import { randomBytes } from "node:crypto";
import { cp } from "node:fs/promises";
import { join, resolve } from "node:path";

export const usePythonApi = process.env.BACKEND_TEST_PYTHON === "1";

export const internalCredential = () => randomBytes(32).toString("hex");

export function pythonExecutable(root) {
  return process.env.SCRAPETX_PYTHON ? resolve(process.env.SCRAPETX_PYTHON) : join(root, "backend", ".venv", "bin", "python");
}

export async function stagePythonApi(root, staging) {
  await Promise.all(["backend/__init__.py", "backend/app"].map(item =>
    cp(join(root, item), join(staging, item), { recursive: true, filter: source => !source.endsWith("__pycache__") })));
}

export function startPythonApi({ root, cwd, port, host = "127.0.0.1", env, output = ["ignore", "pipe", "pipe"] }) {
  return spawn(pythonExecutable(root),
    ["-m", "uvicorn", "backend.app.main:app", "--host", host, "--port", String(port), "--no-access-log"],
    { cwd, env, stdio: output });
}
