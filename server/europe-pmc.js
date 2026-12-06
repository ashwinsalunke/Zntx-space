import { setTimeout as delay } from "node:timers/promises";

const ORIGIN = "https://www.ebi.ac.uk";
export const EUROPE_PMC_REST = ORIGIN + "/europepmc/webservices/rest";
export const PMC_OAI_SOURCE = "PubMed Central OAI-PMH";
const RETRYABLE_HTTP = status => status === 408 || status === 429 || status >= 500;

function retryAfter(value, now) {
  if (!value) return null;
  const millis = /^\d+$/.test(value) ? Number(value) * 1000 : Date.parse(value) - now;
  return Number.isFinite(millis) ? Math.max(0, millis) : null;
}
function failure(message, code, status, attempts, retryable = false, extra = {}) {
  return Object.assign(new Error(message), {
    code, status, source: "Europe PMC", retryable, attempts, ...extra,
  });
}

async function bytesFrom(response, maximum) {
  if (Number(response.headers.get("content-length")) > maximum) {
    await response.body?.cancel();
    return null;
  }
  if (!response.body) throw new Error("Empty response.");
  const chunks = [];
  let size = 0;
  for await (const chunk of response.body) {
    size += chunk.byteLength;
    if (size > maximum) return null;
    chunks.push(chunk);
  }
  return Buffer.concat(chunks, size);
}

export function createEuropePmcTransport({
  fetchImpl = globalThis.fetch, totalMs = 15_000, fullTextMs = 42_000, maximum = 8_000_000,
  baseDelayMs = 350, maxDelayMs = 2200, wait = delay, now = Date.now, bridge = null,
} = {}) {
  return async function retrieve(url, { xml = false, signal: caller } = {}) {
    caller?.throwIfAborted();
    const parsed = new URL(url);
    if (parsed.origin !== ORIGIN || !parsed.pathname.startsWith("/europepmc/webservices/rest/"))
      throw new Error("Invalid Europe PMC URL.");
    const budget = xml ? fullTextMs : totalMs;
    const attemptBudget = xml ? 22_000 : Math.ceil(budget * 0.32);
    if (bridge) {
      const pmcid = parsed.pathname.match(/^\/europepmc\/webservices\/rest\/(PMC\d{1,12})\/fullTextXML$/)?.[1];
      const query = parsed.pathname === "/europepmc/webservices/rest/search" ? parsed.searchParams.get("query") : null;
      if (!(xml ? pmcid : query)) throw Error("Invalid Europe PMC operation.");
      let response, result;
      try {
        const deadline = AbortSignal.timeout(budget + 2500);
        response = await bridge("europe-pmc", xml ? { pmcid } : { query }, caller ? AbortSignal.any([caller, deadline]) : deadline);
        result = await response.json();
      } catch (error) {
        caller?.throwIfAborted();
        const timeout = error.name === "TimeoutError" || error.name === "AbortError";
        throw failure(timeout ? "Europe PMC exceeded its request deadline." : "The Europe PMC connection is unavailable.",
          timeout ? "PROVIDER_TIMEOUT" : "PROVIDER_UNAVAILABLE", timeout ? 504 : 502, [], true);
      }
      if (!response.ok)
        throw failure(result.error, result.code, response.status, result.attempts || [], result.retryable === true,
          result.retryAfterMs == null ? {} : { retryAfterMs: result.retryAfterMs });
      return { data: xml ? Buffer.from(result.data, "base64") : result.data, retrieval: result.retrieval };
    }
    const started = now();
    const deadline = AbortSignal.timeout(budget);
    const overall = caller ? AbortSignal.any([caller, deadline]) : deadline;
    const attempts = [];
    for (let index = 0; index < 3; index++) {
      const began = now();
      const remaining = budget - (began - started);
      if (remaining < 1 || overall.aborted) break;
      const signal = AbortSignal.any([overall, AbortSignal.timeout(Math.max(1, Math.min(remaining, attemptBudget)))]);
      let status = null, code, retryable, hint = null;
      let bytes;
      try {
        const response = await fetchImpl(url, {
          signal, redirect: "error",
          headers: { Accept: xml ? "application/xml" : "application/json", "User-Agent": "scrapeTx/0.3 (public literature search)" },
        });
        status = response.status;
        if (response.ok) {
          bytes = await bytesFrom(response, maximum);
        } else {
          await response.body?.cancel();
          hint = retryAfter(response.headers.get("retry-after"), now());
          retryable = RETRYABLE_HTTP(status);
          code = status === 429 ? "PROVIDER_RATE_LIMIT" : "PROVIDER_HTTP_ERROR";
        }
      } catch (cause) {
        caller?.throwIfAborted();
        retryable = true;
        code = signal.aborted || ["TimeoutError", "AbortError"].includes(cause?.name) ? "PROVIDER_TIMEOUT" : "PROVIDER_UNAVAILABLE";
      }
      const item = { number: index + 1, status, elapsedMs: Math.max(0, now() - began), code: code || null };
      attempts.push(item);
      if (bytes) {
        try {
          const data = xml ? bytes : JSON.parse(bytes.toString("utf8"));
          return { data, retrieval: { source: "Europe PMC", fetchedAt: new Date(now()).toISOString(), attempts, cache: "miss" } };
        } catch {
          throw failure("Europe PMC returned unreadable metadata.", "SOURCE_INVALID_RESPONSE", 502, attempts);
        }
      }
      if (bytes === null)
        throw failure("Europe PMC returned a response larger than the source limit.", "SOURCE_TOO_LARGE", 413, attempts);
      if (xml && [403, 404].includes(status))
        throw failure("Europe PMC has no open-access XML for this record.", "FULLTEXT_NOT_AVAILABLE", 404, attempts);
      const backoff = Math.max(baseDelayMs * 2 ** index, hint || 0);
      if (retryable && index < 2 && backoff <= maxDelayMs && now() - started + backoff < budget && !overall.aborted) {
        item.backoffMs = backoff;
        try { await wait(backoff, undefined, { signal: overall }); continue; }
        catch { caller?.throwIfAborted(); code = "PROVIDER_TIMEOUT"; }
      }
      const reason = code === "PROVIDER_TIMEOUT" ? "timed out" : status ? "returned HTTP " + status : "could not be reached";
      throw failure("Europe PMC " + reason + " after " + attempts.length + (attempts.length === 1 ? " attempt." : " attempts."),
        code, code === "PROVIDER_TIMEOUT" ? 504 : status === 429 ? 429 : 502,
        attempts, retryable, hint === null ? {} : { retryAfterMs: hint });
    }
    throw failure("Europe PMC exceeded its request deadline.", "PROVIDER_TIMEOUT", 504, attempts, true);
  };
}
