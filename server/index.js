import "./env.js";
import "./beta-runtime.js";
import express from "express";
import { randomUUID } from "node:crypto";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { crossrefPaper, europePaper, crossrefRequest, rankBibliography } from "./research.js";
import {
  storageInfo,
  workspaceToken,
  listRecords,
  getRecord,
  putRecord,
  removeRecord,
  removeSearchHistory,
} from "./storage.js";
import biomedicalRouter from "./biomedical.js";
import aiRouter from "./ai.js";
import discoveryRouter from "./discovery.js";
import { createExportRouter } from "./exports.js";
import { createImageRouter, createImageStore } from "./image-generation.js";
import integrationsRouter from "./integrations.js";
import sourcesRouter from "./sources.js";
import { createPublicPdfRouter } from "./public-pdf.js";
import verificationRouter from "./verification.js";
import { createConnectorVault } from "./connector-vault.js";
import { createConnectionsRouter } from "./connections.js";
import { createGoogleSearchRouter } from "./google-search.js";
import { createLibrarySyncRouter } from "./library-sync.js";
import { createDockingRouter } from "./docking.js";
import { createProjectWriter } from "./project-context.js";
import { createScientificRouter } from "./scientific/router.js";
import { timingSafeEqual } from "node:crypto";
import { betaOwnerScope } from "./beta-egress.js";
const writeProjectRecord = createProjectWriter({ getRecord, putRecord });
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const app = express();
app.disable("x-powered-by");
if (process.env.TRUST_PROXY === "1") app.set("trust proxy", 1);
const privateCompatibility = process.env.SCRAPETX_LEGACY_PRIVATE === "1";
if (privateCompatibility) {
  const secret = process.env.SCRAPETX_INTERNAL_TOKEN || "";
  if (!/^[A-Za-z0-9_-]{32,128}$/.test(secret)) throw Error("Configure the private compatibility credential.");
  const expected = Buffer.from(secret);
  const authenticatePrivate = (req, res, next) => {
    const supplied = Buffer.from(req.get("X-Scrapetx-Internal") || "");
    if (supplied.length !== expected.length || !timingSafeEqual(supplied, expected))
      return res.status(401).json({ error: "Private compatibility authentication required." });
    next();
  };
  app.use(["/api", "/_private"], authenticatePrivate);
  app.use("/_private", express.json({ limit: "16kb", inflate: false }));
}
if (process.env.SCRAPETX_BETA_ENABLED === "1") app.use(betaOwnerScope);
app.use(express.json({ limit: "2mb" }));
app.use((req, res, next) => {
  res.set({
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), geolocation=()",
  });
  next();
});
app.use("/api", (req, res, next) => {
  res.set("Cache-Control", "no-store");
  // The authenticated gateway has already checked the browser origin.
  if (privateCompatibility) return next();
  const origin = req.get("origin");
  const sameOrigin =
    process.env.APP_ORIGIN || `${req.protocol}://${req.get("host")}`;
  const localOrigin =
    process.env.NODE_ENV !== "production" &&
    /^http:\/\/(localhost|127\.0\.0\.1)(:\d+)?$/.test(origin || "");
  if (origin && origin !== sameOrigin && !localOrigin)
    return res
      .status(403)
      .json({ error: "Requests must come from this application’s origin." });
  next();
});
// Bound anonymous public traffic. Keys/models are never exposed to clients.
const rates = new Map();
app.use("/api", (req, res, next) => {
  if (privateCompatibility) return next();
  const paid = /^\/ai\/(?:generate|evidence)\/?$/i.test(req.path);
  const scientificReport = req.method === "POST" && /^\/scientific\/(?:reports|jobs\/[a-f0-9]{64}\/(?:figures|intelligence|retry))\/?$/.test(req.path);
  const key = (req.ip || "local") + (paid ? ":ai-generate" : scientificReport ? ":scientific-reports" : ":research");
  const max = paid || scientificReport ? 30 : 300;
  const windowMs = paid || scientificReport ? 3600000 : 60000;
  const now = Date.now();
  let rate = rates.get(key);
  if (!rate || now - rate.start > windowMs) {
    rate = { start: now, count: 0 };
    rates.set(key, rate);
  }
  if (++rate.count > max)
    return res.status(429).json({
      error: "Request limit reached. Please wait before trying again.",
    });
  if (rates.size > 10000)
    for (const [k, v] of rates) if (now - v.start > 3600000) rates.delete(k);
  next();
});
app.get("/api/health", (req, res) =>
  res.json({
    ok: true,
    storage: storageInfo.provider,
    cloud: storageInfo.cloud,
    mode: "research",
    providers: [
      "Crossref",
      "Europe PMC",
      "PubMed",
      "PubChem",
      "ChEMBL",
      "ClinicalTrials.gov",
      "openFDA",
    ],
  }),
);
if (process.env.SCRAPETX_BETA_ENABLED !== "1") {
  app.get("/api/beta/session", (_req, res) => res.json({ enabled: false, account: null }));
}
app.get("/api/config", (req, res) =>
  res.json({
    storage: storageInfo.provider,
    cloud: storageInfo.cloud,
    projectUrl: storageInfo.projectUrl,
    workspaceMode: "private browser workspace",
    version: "0.3.0",
  }),
);
app.use("/api/source-pdf", createPublicPdfRouter());
app.use("/api/biomedical", biomedicalRouter);
const dockingRouter = createDockingRouter({ pythonQueue: privateCompatibility && process.env.SCRAPETX_PYTHON_DOCKING === "1" });
app.use("/api/docking", dockingRouter);
if (privateCompatibility) app.post("/_private/docking/execute", dockingRouter.runClaim);
const scientificRouter = createScientificRouter({
  directory: process.env.SCIENTIFIC_DATA_DIR || undefined,
  openArticleXml: discoveryRouter.openArticleXml,
  findPapers: discoveryRouter.findPapers,
  lookupDrugs: biomedicalRouter.lookupDrugs,
});
app.use("/api/scientific", scientificRouter);
if (privateCompatibility) {
  app.get("/_private/scientific/ready", scientificRouter.readyForClaims);
  app.post("/_private/scientific/execute", scientificRouter.runClaim);
}
// Stop native calculations if this server exits or the development watcher restarts it.
process.once("exit", () => { dockingRouter.close(); });
let dockingShutdown = false;
for (const signal of ["SIGINT", "SIGTERM"]) process.once(signal, () => {
  if (dockingShutdown) return;
  dockingShutdown = true;
  const forced = setTimeout(() => process.exit(1), 3000);
  forced.unref();
  Promise.allSettled([dockingRouter.close(), scientificRouter.close()]).finally(() => { clearTimeout(forced); process.exit(0); });
});
app.use("/api/ai", aiRouter);
app.use("/api/discovery", discoveryRouter);
const imageStore = createImageStore();
app.use("/api/export", createExportRouter({
  loadImage: (req, id) => imageStore.get(workspaceToken(req), id),
}));
app.use("/api/integrations", integrationsRouter);
app.use("/api/sources", sourcesRouter);
app.use("/api/verification", verificationRouter);
const connectorVault = createConnectorVault();
app.use("/api/images", createImageRouter({ vault: connectorVault, store: imageStore }));
app.use("/api/connections", createConnectionsRouter({ vault: connectorVault }));
app.use("/api/google-search", createGoogleSearchRouter({ getCredential: (req) => connectorVault.get(workspaceToken(req), "serpapi")?.apiKey || null }));
app.use("/api/library-sync", createLibrarySyncRouter({
  getSecret: (token, provider) => connectorVault.get(token, provider),
  setSecret: (token, provider, value) => connectorVault.set(token, provider, value),
  deleteSecret: (token, provider) => connectorVault.remove(token, provider),
  listRecords, getRecord, putRecord,
  appOrigin: process.env.APP_ORIGIN || "http://127.0.0.1:5173",
}));
const cache = new Map();
app.get("/api/papers", async (req, res, next) => {
  const q = String(req.query.q || "")
    .trim()
    .slice(0, 500);
  const source = req.query.source === "europepmc" ? "europepmc" : "crossref";
  const allTypes = req.query.scope === "all";
  if (!q)
    return res
      .status(400)
      .json({ error: "Enter a research topic or question." });
  try {
    const token = workspaceToken(req);
    const key = source + (allTypes ? ":all:" : ":articles:") + q;
    let data;
    if (cache.has(key) && Date.now() - cache.get(key).time < 300000)
      data = cache.get(key).data;
    else {
      const lookup = crossrefRequest(q, allTypes);
      const url =
        source === "europepmc"
          ? `https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=${encodeURIComponent(q)}&format=json&pageSize=40&resultType=core`
          : lookup.url;
      const response = await fetch(url, {
        signal: AbortSignal.timeout(20000),
        headers: {
          "User-Agent": "scrapeTx/0.2 (open-source research workspace)",
          Accept: "application/json",
        },
      });
      if (!response.ok)
        throw Object.assign(
          new Error(
            source === "crossref" && lookup.exact && response.status === 404
              ? "This DOI was not found in Crossref. It may use another registry; try searching by title."
              : `Research provider returned ${response.status}. Please try again.`,
          ),
          { status: 502 },
        );
      const json = await response.json();
      data = {
        papers:
          source === "europepmc"
            ? (json.resultList?.result || []).map(europePaper)
            : (lookup.exact ? [json.message] : json.message?.items || []).map(crossrefPaper),
        total:
          source === "europepmc"
            ? json.hitCount
            : lookup.exact ? 1 : json.message?.["total-results"],
        source: source === "europepmc" ? "Europe PMC" : "Crossref",
        query: q,
        retrievedAt: new Date().toISOString(),
      };
      if (source === "crossref" && allTypes) data.papers = rankBibliography(data.papers, q);
      cache.set(key, { time: Date.now(), data });
      if (cache.size > 100) cache.delete(cache.keys().next().value);
    }
    await writeProjectRecord(token, "searches", randomUUID(), {
      query: q,
      source,
      created_at: new Date().toISOString(),
    }, req.get("X-Research-Project")).catch(() => {});
    res.json(data);
  } catch (e) {
    if (e.name === "TimeoutError")
      e = Object.assign(
        new Error(
          "The research database took too long to respond. Please retry.",
        ),
        { status: 504 },
      );
    next(e);
  }
});
app.get("/api/library", async (req, res, next) => {
  try {
    res.json(
      (await listRecords(workspaceToken(req), "papers")).map((p) => ({
        ...p,
        savedAt: p.createdAt,
      })),
    );
  } catch (e) {
    next(e);
  }
});
app.post("/api/library", async (req, res, next) => {
  try {
    const p = req.body;
    if (typeof p?.id !== "string" || typeof p?.title !== "string")
      return res
        .status(400)
        .json({ error: "A paper ID and title are required." });
    res
      .status(201)
      .json(await writeProjectRecord(workspaceToken(req), "papers", p.id, p, req.get("X-Research-Project")));
  } catch (e) {
    next(e);
  }
});
app.delete("/api/library/:id", async (req, res, next) => {
  try {
    res.json(await removeRecord(workspaceToken(req), "papers", req.params.id));
  } catch (e) {
    next(e);
  }
});
app.get("/api/history", async (req, res, next) => {
  try {
    res.json((await listRecords(workspaceToken(req), "searches")).slice(0, 30));
  } catch (e) {
    next(e);
  }
});
app.delete("/api/history/:id", async (req, res, next) => {
  try {
    const token = workspaceToken(req);
    const record = await getRecord(token, "searches", req.params.id);
    if (record && typeof record.query === "string" && record.query) await removeSearchHistory(token, record.query);
    else if (record) await removeRecord(token, "searches", record.id);
    res.json({ ok: true });
  } catch (e) { next(e); }
});
app.delete("/api/history", async (req, res, next) => {
  try { res.json(await removeSearchHistory(workspaceToken(req))); }
  catch (e) { next(e); }
});
app.get("/api/drafts", async (req, res, next) => {
  try {
    res.json(
      (await listRecords(workspaceToken(req), "drafts")).map((d) => ({
        ...d,
        updated_at: d.updatedAt,
      })),
    );
  } catch (e) {
    next(e);
  }
});
app.put("/api/drafts/:id", async (req, res, next) => {
  try {
    const d = req.body;
    if (typeof d?.title !== "string" || typeof d?.content !== "string")
      return res
        .status(400)
        .json({ error: "A title and content are required." });
    res.json(await writeProjectRecord(workspaceToken(req), "drafts", req.params.id, d, req.get("X-Research-Project")));
  } catch (e) {
    next(e);
  }
});
app.post("/api/project-items/:collection/:id", async (req, res, next) => {
  try {
    const projectId = req.body?.projectId;
    if (typeof projectId !== 'string' || !projectId) return res.status(400).json({error:'Choose a project.'});
    res.json(await writeProjectRecord(workspaceToken(req), req.params.collection, req.params.id, {}, projectId, true));
  } catch (error) { next(error); }
});
app.get("/api/records/:collection", async (req, res, next) => {
  try {
    res.json(await listRecords(workspaceToken(req), req.params.collection));
  } catch (e) {
    next(e);
  }
});
app.put("/api/records/:collection/:id", async (req, res, next) => {
  try {
    res.json(
      await writeProjectRecord(
        workspaceToken(req),
        req.params.collection,
        req.params.id,
        req.body,
        req.get("X-Research-Project"),
      ),
    );
  } catch (e) {
    next(e);
  }
});
app.get("/api/records/:collection/:id", async (req, res, next) => {
  try {
    const record = await getRecord(workspaceToken(req), req.params.collection, req.params.id);
    if (!record) return res.status(404).json({ error: "This record is not in your browser workspace." });
    res.json(record);
  } catch (e) { next(e); }
});
app.delete("/api/records/:collection/:id", async (req, res, next) => {
  try {
    res.json(
      await removeRecord(
        workspaceToken(req),
        req.params.collection,
        req.params.id,
      ),
    );
  } catch (e) {
    next(e);
  }
});
// API typos must never fall through to the HTML application shell.
app.use("/api", (req, res) => res.status(404).json({ error: "API endpoint not found." }));
app.use("/_private", (req, res) => res.status(404).json({ error: "API endpoint not found." }));
if (process.env.NODE_ENV === "production") {
  app.use(express.static(path.join(root, "dist")));
  app.use("/assets", (req, res) => res.status(404).type("text/plain").send("Asset not found."));
  app.get("/{*path}", (req, res) =>
    res.sendFile(path.join(root, "dist", "index.html")),
  );
}
app.use((err, req, res, next) => {
  console.error("Request failed:", err.code || err.name);
  res.status(err.status || 500).json({
    error: err.status
      ? err.message
      : "Unable to complete this request. Please retry.",
    ...(err.code && /^CLOUD_/.test(err.code) ? {code:err.code,retryable:!!err.retryable} : {}),
  });
});
const port = Number(process.env.PORT) || 5180;
const host = process.env.HOST || "127.0.0.1";
app
  .listen(port, host, () =>
    console.log(`scrapeTx: http://${host}:${port} · ${storageInfo.provider}`),
  )
  .on("error", (e) => {
    console.error(`Unable to start server: ${e.message}`);
    process.exit(1);
  });
