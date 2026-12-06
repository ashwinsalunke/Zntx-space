import { AsyncLocalStorage } from "node:async_hooks";
import { createHash } from "node:crypto";

const owners = new AsyncLocalStorage();
const digestPattern = /^[a-f0-9]{64}$/;
export const currentBetaOwner = () => owners.getStore();

export function betaOwnerScope(req, _res, next) {
  const workspace = req.get("X-Workspace-Token") || "";
  const internalOwner = req.get("X-Scrapetx-Workspace-Hash") || "";
  const owner = digestPattern.test(workspace) ? createHash("sha256").update(workspace).digest("hex")
    : digestPattern.test(internalOwner) ? internalOwner : "";
  return owners.run(owner, next);
}

export function enableBetaEgress(env) {
  if (env.SCRAPETX_BETA_ENABLED !== "1") return;
  if (env.SCRAPETX_LEGACY_PRIVATE !== "1" || !env.SCRAPETX_PYTHON_URL || env.AI_API_KEY)
    throw Error("Private beta requires authenticated compatibility and a server-side model broker.");
  const base = new URL(env.SCRAPETX_PYTHON_URL);
  const allowed = new Set([base.origin, new URL(env.SUPABASE_URL).origin, new URL(env.SCIENTIFIC_SERVICE_URL).origin]);
  const fetch = globalThis.fetch;
  const endpoint = new URL("/internal/v1/beta/external", base);
  globalThis.fetch = async (input, options) => {
    const uri = new URL(input instanceof Request ? input.url : input);
    if (!allowed.has(uri.origin)) {
      const owner = currentBetaOwner();
      if (!owner || uri.hostname === "generativelanguage.googleapis.com")
        throw Object.assign(Error("The private beta provider request is unavailable."), { status: 403 });
      const timeout = AbortSignal.timeout(5000);
      const signal = options?.signal ? AbortSignal.any([timeout, options.signal]) : timeout;
      const response = await fetch(endpoint, { method: "POST", redirect: "error", signal, headers: {
        Authorization: "Bearer " + env.SCRAPETX_INTERNAL_TOKEN, "X-Scrapetx-Workspace-Hash": owner,
      } });
      await response.body?.cancel();
      if (!response.ok)
        throw Object.assign(Error("The private beta provider allowance is unavailable or exhausted."), { status: response.status });
    }
    return fetch(input, allowed.has(uri.origin) ? options : { ...options, redirect: "error" });
  };
}
