import { scienceFailure } from "./store.js";

export const SCIENCE_PARSER_VERSION = "1.0.0";

function privateEndpoint(env) {
  if (!env.SCIENTIFIC_SERVICE_URL || !/^[A-Za-z0-9_-]{32,128}$/.test(env.SCIENTIFIC_SERVICE_TOKEN || "")) return null;
  try {
    const url = new URL(env.SCIENTIFIC_SERVICE_URL);
    const privateHttp = url.protocol === "http:" && ["127.0.0.1", "localhost", "[::1]", "scientific-service"].includes(url.hostname);
    if ((url.protocol === "https:" || privateHttp) && !url.username && !url.password && url.pathname === "/" && !url.search && !url.hash)
      return url.origin;
  } catch { /* Invalid server configuration is reported to the workspace via status. */ }
  return null;
}

async function readJson(response, limit) {
  if (!response.body || Number(response.headers.get("content-length")) > limit) {
    await response.body?.cancel();
    throw scienceFailure("The scientific parser response was too large or empty.", 502);
  }
  let size = 0;
  const chunks = [];
  for await (const chunk of response.body) {
    size += chunk.length;
    if (size > limit) throw scienceFailure("The scientific parser exceeded its response limit.", 502);
    chunks.push(chunk);
  }
  return JSON.parse(Buffer.concat(chunks, size).toString("utf8"));
}

export function createScientificClient({ env = process.env, fetchImpl = globalThis.fetch } = {}) {
  const base = privateEndpoint(env);
  async function call(route, body, cancel, timeout = body ? 53_000 : 2500) {
    if (!base) throw scienceFailure("Configure and start the private scientific service.", 503);
    const signal = AbortSignal.any([AbortSignal.timeout(timeout), ...(cancel ? [cancel] : [])]);
    let response, data;
    try {
      response = await fetchImpl(base + "/v1/" + route, {
        method: body ? "POST" : "GET", redirect: "error", signal,
        headers: { Authorization: "Bearer " + env.SCIENTIFIC_SERVICE_TOKEN, "Content-Type": "application/json" },
        body: body ? JSON.stringify(body) : undefined,
      });
      data = await readJson(response, body && response.ok ? 4 * 1024 * 1024 : 16_384);
    } catch (error) {
      if (cancel?.aborted) cancel.throwIfAborted();
      if (error.status) throw error;
      throw scienceFailure(signal.aborted
        ? "The private scientific service timed out. Retry or use smaller inputs."
        : "The private scientific service is unavailable. Check that it is running.", 503);
    }
    if (!response.ok) {
      if (response.status === 401) throw scienceFailure("The private scientific service rejected authentication.", 503);
      const detail = typeof data?.detail === "string" ? data.detail.slice(0, 300) : "The scientific parser rejected this input.";
      throw scienceFailure(detail.replaceAll(env.SCIENTIFIC_SERVICE_TOKEN, "[redacted]"), response.status);
    }
    if (!data || typeof data !== "object" || Array.isArray(data))
      throw scienceFailure("The private scientific service returned an incomplete response.", 502);
    return data;
  }
  return {
    configured: Boolean(base),
    health: () => call("health"),
    extract: (files, signal) => call("extract", { files }, signal),
    molecule: (smiles, signal, details = false) => call("molecule", { smiles, details }, signal),
    compareMolecules: (first, second, signal) => call("compare-molecules", { first, second }, signal),
    renderFigure: (file, page, region, signal) => call("render-figure", { files: [file], page, region }, signal),
    recognizeFigure: (asset, segmentation, regions, signal) => call("recognize-figure", { data: asset.data, segmentation, regions }, signal, 88_000),
  };
}
