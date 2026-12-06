import { currentBetaOwner } from "./beta-egress.js";

/** Private, operator-configured routes. Browser inputs never choose the destination. */
export function pythonBridge(env = process.env) {
  if (!env.SCRAPETX_PYTHON_URL) return null;
  const origin = new URL(env.SCRAPETX_PYTHON_URL);
  const token = env.SCRAPETX_INTERNAL_TOKEN || "";
  if (!["http:", "https:"].includes(origin.protocol)
      || !["localhost", "127.0.0.1", "[::1]", "backend"].includes(origin.hostname)
      || origin.username || origin.password || origin.search || origin.hash || origin.pathname !== "/"
      || !/^[A-Za-z0-9_-]{32,128}$/.test(token)) throw Error("Configure the private Python backend bridge.");
  return (operation, payload, signal) => {
    if (!["ai", "evidence", "rank", "europe-pmc", "scientific/submit", "scientific/usage"].includes(operation)) throw Error("Unknown internal operation.");
    const owner = currentBetaOwner();
    return globalThis.fetch(new URL("/internal/v1/" + operation, origin), {
      method: "POST", redirect: "error", signal,
      headers: { Authorization: "Bearer " + token, "Content-Type": "application/json",
        ...(owner && { "X-Scrapetx-Workspace-Hash": owner }) },
      body: JSON.stringify(payload),
    });
  };
}
