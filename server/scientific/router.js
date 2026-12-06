import express from "express";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { safeEvidenceUrl } from "../../shared/claim-evidence.js";
import { isResearchProject } from "../../shared/project-workspace.js";
import { SCIENCE_FILE_BYTES, SCIENCE_MAX_FILES, SCIENCE_UPLOAD_TYPE } from "../../shared/scientific-data.js";
import { createScientificEmbedder, createScientificExtractor } from "../ai.js";
import { PMC_OAI_SOURCE } from "../europe-pmc.js";
import { getRecord, workspaceToken } from "../storage.js";
import { pythonBridge } from "../python-bridge.js";
import { createScientificClient, SCIENCE_PARSER_VERSION } from "./client.js";
import { createScientificFiles, decodeScientificBytes, scientificBundle } from "./files.js";
import { createScientificJobs, sha256 } from "./jobs.js";
import { documentResult, prepareScientificAi, reportInputs, validateScientificAi } from "./report.js";
import { createScientificStore, scienceFailure } from "./store.js";
import { buildIntelligencePlan, intelligenceText } from "./intelligence/plan.js";
import { createIntelligenceEngine } from "./intelligence/engine.js";
import { createIntelligenceVectors, createPythonRanker } from "./intelligence/vectors.js";
import {
  ORIGINAL_FIGURE_ASSET, acquireFigure, figureOptions, figureSelection, identifyStructure, inspectStructure,
  processFigure, saveDigitization, structureSdf,
} from "./vision.js";

const ROOT = fileURLToPath(new URL("../../", import.meta.url));
const JOB_ID = /^[a-f0-9]{64}$/;

function field(value, max, fallback = "") {
  if (value === undefined || value === "") return fallback;
  if (typeof value !== "string" || value.length > max || /[\u0000-\u001f\u007f]/.test(value))
    throw scienceFailure("A scientific input field is invalid or exceeds its length limit.");
  return value.trim() || fallback;
}

function ids(value, max, required) {
  if (!Array.isArray(value) || value.length < (required ? 1 : 0) || value.length > max
      || value.some(id => typeof id !== "string" || !JOB_ID.test(id)))
    throw scienceFailure("Choose up to four documents and three completed molecular calculations.");
  return [...new Set(value)].sort();
}

function jobRow(scope, kind, title, input, digest, bytes = 0) {
  return {
    workspace_hash: scope.owner, project_id: scope.project, kind, title, input, input_bytes: bytes,
    id: sha256(JSON.stringify([SCIENCE_PARSER_VERSION, kind, scope.project, digest])),
  };
}

function serialJob(row, detail = false) {
  const summary = {
    id: row.id, kind: row.kind, title: row.title, projectId: row.project_id, status: row.status,
    progress: row.progress, stage: row.stage, error: row.error, attempt: row.attempt,
    createdAt: row.created_at, updatedAt: row.updated_at, canRetry: row.attempt < 3 && ["failed", "cancelled"].includes(row.status),
  };
  if (!detail) return summary;
  const { assets: _assets, svg: _svg, ...result } = row.result || {};
  if (row.kind === "analysis" && row.result) {
    const lastDecisions = new Map(result.screeningHistory.map(item => [item.studyId, item.decision]));
    const byDocument = new Map(result.studies.map(item => [item.source.documentId, item.id]));
    const rejected = new Set(result.measurements.filter(item => item.verificationStatus === "rejected").map(item => item.id));
    result.contradictions = result.contradictions.map(flag => ({
      ...flag, status: flag.readingIds.some(id => rejected.has(id))
        || flag.evidence.some(item => ["exclude", "review"].includes(lastDecisions.get(byDocument.get(item.documentId))))
        ? "superseded" : "review",
    }));
  }
  return {
    ...summary, result: row.result ? result : null,
    files: row.input.files || [],
    documentIds: row.input.documentIds || [], moleculeIds: row.input.moleculeIds || [], aiMode: row.input.aiMode || "off",
    ...(row.kind === "analysis" ? { reportId: row.parent_id, semanticMode: row.input.semanticMode } : {}),
    ...(row.kind === "figure" ? {
      reportId: row.parent_id, figureMode: row.input.options.mode, selection: row.input.selection,
      sourceDocumentId: row.input.documentId, revision: row.revision,
    } : {}),
    usage: row.usage_log || [],
  };
}

async function calculate(job, processor, lookupDrugs, { progress, signal }) {
  let { smiles, label } = job.input;
  let source = { provider: "Supplied structure", url: "", identity: "SMILES SHA-256" };
  if (job.input.cid) {
    await progress(24, "Resolving the compound record");
    const response = await lookupDrugs(job.input.query);
    const match = response.results.find(compound => String(compound.cid) === job.input.cid);
    if (!match?.smiles) throw scienceFailure("This compound no longer returns a matching source structure. Choose it again from the lookup.", 404);
    signal.throwIfAborted();
    smiles = match.isomericSmiles || match.smiles;
    label = match.name || label;
    source = {
      provider: "PubChem", identity: "CID " + match.cid, url: "https://pubchem.ncbi.nlm.nih.gov/compound/" + match.cid,
      inchiKey: match.inchiKey || null, retrievedAt: response.retrievedAt,
      notation: match.isomericSmiles ? "Isomeric SMILES" : "Connectivity SMILES",
      chemblId: /^CHEMBL\d+$/i.test(match.chemblId || "") ? match.chemblId : null,
    };
  }
  await progress(55, "Validating and calculating descriptors");
  const output = await processor.molecule(smiles, signal);
  if (!Array.isArray(output.properties) || output.properties.some(property => !Number.isFinite(property.value))
      || typeof output.svg !== "string" || !output.svg.includes("<svg") || Buffer.byteLength(output.svg) > 250_000)
    throw scienceFailure("The structure result was incomplete.", 502);
  const evidence = { ...source, smiles, digest: sha256(smiles) };
  return {
    ...output, title: field(label, 320, "Molecular calculation"),
    properties: output.properties.map(property => ({ ...property, dataKind: "calculated", evidence })),
    source: evidence, dataKind: "calculated", figureId: "structure",
  };
}

async function assemble(job, store, ai, { progress, signal, recordUsage }) {
  const { documentIds, moleculeIds, aiMode, consent } = job.input;
  await progress(28, "Loading the selected evidence");
  const [documents] = await Promise.all([
    reportInputs(store, job.workspace_hash, job.project_id, documentIds, "document"),
    reportInputs(store, job.workspace_hash, job.project_id, moleculeIds, "molecule"),
  ]);
  const result = { title: job.title, documentIds, moleculeIds, warnings: [], measurements: [], figureLabels: [], aiMode };
  if (aiMode !== "off") {
    if (consent?.scope !== aiMode || consent.provider !== "google" || !ai.configured || job.input.aiSignature !== ai.signature)
      throw scienceFailure("The scientific AI connection has changed. Create a new report to authorize sharing again.", 409);
    const context = prepareScientificAi(documents, aiMode === "text-and-figures");
    if (context.passages.length || context.images.length) {
      await progress(60, "Checking scientific evidence with AI");
      const extraction = validateScientificAi(await ai.generate(context, signal, recordUsage), context);
      Object.assign(result, extraction, {
        aiCoverage: { passages: context.passages.length, figures: context.images.length, consentAt: consent.at },
      });
    } else {
      result.warnings.push("The selected sources have no eligible excerpts or figure previews for AI extraction.");
    }
    if (aiMode === "text-and-figures" && !context.images.length)
      result.warnings.push("The selected sources supplied no figure preview within the AI image limits.");
    if (result.omitted) result.warnings.push(result.omitted + " unlinked or duplicate AI proposals were omitted.");
  }
  await progress(90, "Saving the report and its evidence links");
  return result;
}

export function createScientificRouter({
  env = process.env, directory = resolve(ROOT, ".data", "scientific"),
  processor = createScientificClient({ env }), ai = createScientificExtractor({ env }),
  store = createScientificStore({ directory, env }),
  embedder = createScientificEmbedder({ env }), caches = createIntelligenceVectors({ directory, env }),
  readProject = (token, project) => getRecord(token, "projects", project),
  openArticleXml, lookupDrugs, findPapers, pollMs, now,
} = {}) {
  const router = express.Router();
  const files = createScientificFiles(directory);
  const analyze = createIntelligenceEngine({ store, discover: findPapers, embedder, caches, rank: createPythonRanker(env) || undefined });
  const delegate = env.SCRAPETX_PYTHON_SCIENCE === "1" && env.SCRAPETX_LEGACY_PRIVATE === "1" ? pythonBridge(env) : null;
  const pythonMolecules = env.SCRAPETX_PYTHON_MOLECULES === "1";
  const delegatedRuns = new Set();
  let closing = false;
  async function execute(row, context) {
    if (row.kind === "report") return assemble(row, store, ai, context);
    if (row.kind === "analysis") return analyze(row, context);
    if (row.kind === "figure") {
      const [report] = await reportInputs(store, row.workspace_hash, row.project_id, [row.parent_id], "report");
      const doc = await documentForReport(report, row.input.documentId);
      return processFigure({ job: row, doc, processor, files, ai, context });
    }
    if (row.kind === "molecule") return calculate(row, processor, lookupDrugs, context);
    await context.progress(20, "Reading and validating the original files");
    const input = await files.load(row);
    await context.progress(41, "Extracting sections, tables and figures");
    const parsed = await processor.extract(input, context.signal);
    await context.progress(86, "Checking value and source locations");
    return documentResult(row, parsed);
  }
  const jobs = createScientificJobs({
    store, enabled: processor.configured && !delegate, pollMs, now, excludedKind: pythonMolecules ? "molecule" : "",
    concurrency: pythonMolecules ? 1 : 2, execute,
    onFailure: () => console.warn("Scientific job storage is temporarily unavailable."),
  });
  async function submit(row, originals) {
    if (!delegate || ["report", "molecule"].includes(row.kind)) {
      if (delegate) throw scienceFailure("Use the scientific application endpoint to submit this job.", 503);
      return jobs.submit(row, originals ? () => files.save(row, originals) : undefined);
    }
    const payload = { row, ...(originals ? { files: originals.map(({ id, name, data }) => ({ id, name, data })) } : {}) };
    let response, result;
    try {
      response = await delegate("scientific/submit", payload, AbortSignal.timeout(35_000));
      result = await response.json();
    } catch { throw scienceFailure("Scientific job admission is temporarily unavailable. Retry the same request.", 503); }
    if (!response.ok) throw scienceFailure(result.error, response.status);
    return result;
  }
  router.readyForClaims = (_req, res) => res.status(delegate && !closing ? 204 : 404).end();
  router.runClaim = async (req, res) => {
    if (!delegate || closing) return res.status(404).json({ error: "API endpoint not found." });
    const claim = req.body;
    if (!JOB_ID.test(claim?.workspace_hash || "") || !JOB_ID.test(claim?.id || "")) return res.sendStatus(400);
    const controller = new AbortController();
    res.once("close", () => { if (!res.writableFinished) controller.abort(); });
    const current = await store.get(claim.workspace_hash, claim.id);
    if (current?.status !== "running" || current.stage !== "Preparing inputs"
        || current.attempt !== claim.attempt || current.revision !== claim.revision
        || !(Date.parse(current.lease_until) > (now?.() ?? Date.now()))
        || !["document", "analysis", "figure"].includes(current.kind)) return res.sendStatus(409);
    // Consume this dispatch revision before any scientific or provider work begins.
    const row = await store.patch(current, { stage: "Starting processor" });
    if (controller.signal.aborted) return;
    if (!row || closing) return res.sendStatus(409);
    delegatedRuns.add(controller);
    controller.signal.addEventListener("abort", () => res.destroy(), { once: true });
    res.set({ "Content-Type": "application/x-ndjson", "Cache-Control": "no-store" });
    res.flushHeaders();
    const write = packet => new Promise((resolve, reject) => {
      controller.signal.throwIfAborted();
      res.write(JSON.stringify(packet) + "\n", error => error ? reject(error) : resolve());
    });
    try {
      const result = await execute(row, {
        signal: controller.signal,
        progress: (progress, stage) => write({ type: "progress", progress, stage }),
        recordUsage: async receipt => {
          const saved = await delegate("scientific/usage", { owner: row.workspace_hash, id: row.id, attempt: row.attempt, receipt }, AbortSignal.timeout(5000));
          await saved.body?.cancel();
          if (!saved.ok) throw scienceFailure("Could not record scientific provider usage. Retry the job.", 503);
        },
      });
      if (!controller.signal.aborted) res.end(JSON.stringify({ type: "result", result }) + "\n");
    } catch (error) {
      if (!controller.signal.aborted) res.end(JSON.stringify({ type: "error", message: error.status
        ? String(error.message).slice(0, 300) : "Scientific processing could not finish. Retry the job." }) + "\n");
    } finally {
      delegatedRuns.delete(controller);
    }
  };
  router.close = async () => {
    closing = true;
    for (const run of delegatedRuns) run.abort();
    try { await jobs.close(); } finally { caches.close(); }
  };
  router.use((req, res, next) => {
    const token = workspaceToken(req);
    req.science = { token, owner: sha256(token), project: field(req.get("X-Research-Project"), 512) };
    res.set({ "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff" });
    next();
  });

  async function confirmProject(req) {
    const { token, project } = req.science;
    if (project && !isResearchProject(await readProject(token, project)))
      throw scienceFailure("Choose a project in your workspace.", 404);
  }
  async function documentForReport(report, id) {
    if (!report.result.documentIds.includes(id))
      throw scienceFailure("Choose a source attached to this report.", 404);
    const [doc] = await reportInputs(store, report.workspace_hash, report.project_id, [id], "document");
    return doc;
  }
  async function owned(req) {
    if (!JOB_ID.test(req.params.id || "")) throw scienceFailure("Invalid scientific job identifier.");
    const job = await store.get(req.science.owner, req.params.id);
    if (!job) throw scienceFailure("This scientific job is unavailable in your workspace.", 404);
    return job;
  }
  function requireService() {
    if (!processor.configured) throw scienceFailure("Set up and start the private scientific service to process files or build reports.", 503);
  }
  function sendJob(res, submission) {
    res.status(submission.reused ? 200 : 202).json({ ...serialJob(submission.row), reused: submission.reused });
  }

  router.get("/status", async (_req, res) => {
    let service = null;
    if (processor.configured) service = await processor.health().catch(() => null);
    res.json({
      configured: processor.configured, ready: service?.version === SCIENCE_PARSER_VERSION,
      features: { jats: !!service?.jats, datasets: !!service?.datasets, pdf: !!service?.pdf, rdkit: !!service?.rdkit, ai: ai.configured },
      storage: store.mode, maxBytes: SCIENCE_FILE_BYTES, maxFiles: SCIENCE_MAX_FILES,
      intelligence: { local: processor.configured, publicSearch: typeof findPapers === "function", embeddings: embedder.configured },
      figureIntelligence: { regions: !!service?.figureRegions, recognition: !!service?.chemicalRecognition, interpretation: ai.configured },
    });
  });

  let uploading = 0;
  router.post("/documents", (req, res, next) => {
    requireService();
    if (uploading >= 3) throw scienceFailure("Scientific uploads are busy. Retry shortly.", 429);
    uploading++;
    const deadline = setTimeout(() => { if (!req.complete) req.destroy(); }, 30_000);
    deadline.unref();
    res.once("close", () => { clearTimeout(deadline); uploading--; });
    next();
  }, express.json({ type: SCIENCE_UPLOAD_TYPE, limit: "12mb", inflate: false }), express.json({ limit: "16kb" }), async (req, res) => {
    await confirmProject(req);
    const body = req.body;
    const pmcid = field(body?.pmcid, 16).toUpperCase();
    let incoming, fromPmc = false;
    if (pmcid) {
      if (!/^PMC\d{1,12}$/.test(pmcid) || body.files !== undefined)
        throw scienceFailure("Provide one PMC identifier or an upload bundle.");
      const controller = new AbortController();
      res.once("close", () => controller.abort());
      let article;
      try { article = await openArticleXml(pmcid, { signal: controller.signal, metadata: true }); }
      catch (error) { if (controller.signal.aborted) return; throw error; }
      if (controller.signal.aborted) return;
      fromPmc = article.source === PMC_OAI_SOURCE;
      incoming = [{ name: pmcid + ".xml", data: (article.bytes ?? article).toString("base64") }];
    } else {
      if (body?.authorized !== true) throw scienceFailure("Confirm you have permission to process these files.", 403);
      incoming = body.files;
    }
    const bundle = scientificBundle(incoming);
    const primary = bundle.manifest.find(file => file.mediaType === "application/xml")
      || bundle.manifest.find(file => file.mediaType === "application/pdf")
      || bundle.manifest.find(file => !file.mediaType.startsWith("image/")) || bundle.manifest[0];
    const digest = bundle.manifest.map(file => [
      file.sha256, file.mediaType, bundle.manifest.length > 1 ? file.name : "",
    ]);
    const row = jobRow(req.science, "document", primary.name, { files: bundle.manifest, pmcid, ...(fromPmc && { provider: "pmc-oai" }) },
      ["figure-metadata-1", pmcid, digest, ...(fromPmc ? ["pmc-oai"] : [])], bundle.size);
    sendJob(res, await submit(row, bundle.files));
  });

  router.post("/molecules", express.json({ limit: "16kb" }), async (req, res) => {
    requireService();
    await confirmProject(req);
    const smiles = field(req.body?.smiles, 1200);
    const cid = field(req.body?.cid, 16);
    const query = field(req.body?.query, 300);
    if ((!cid && !smiles) || (cid && (smiles || !query || !/^[1-9]\d{0,11}$/.test(cid))))
      throw scienceFailure("Supply one SMILES string or select an exact PubChem search result.");
    const label = field(req.body?.label, 160, cid ? "PubChem CID " + cid : "Molecular calculation");
    const input = { smiles, label, cid, query };
    const row = jobRow(req.science, "molecule", label, input, [smiles, cid, query]);
    sendJob(res, await submit(row));
  });

  router.post("/reports", express.json({ limit: "16kb" }), async (req, res) => {
    requireService();
    await confirmProject(req);
    const body = req.body;
    const documentIds = ids(body?.documentIds, 4, true);
    const moleculeIds = ids(body?.moleculeIds ?? [], 3, false);
    const aiMode = body?.aiMode ?? "off";
    if (!["off", "text", "text-and-figures"].includes(aiMode)) throw scienceFailure("Choose a valid report extraction mode.");
    if (aiMode !== "off" && body?.shareWithAi !== true) throw scienceFailure("Authorize which source content this job may share with the external AI provider.", 403);
    if (aiMode !== "off" && !ai.configured) throw scienceFailure("AI extraction is unavailable. Build a local report or configure ScrapeTx AI.", 503);
    await Promise.all([
      reportInputs(store, req.science.owner, req.science.project, documentIds, "document"),
      reportInputs(store, req.science.owner, req.science.project, moleculeIds, "molecule"),
    ]);
    const title = field(body?.title, 200, "Scientific report");
    const aiSignature = aiMode === "off" ? "" : ai.signature;
    const consent = aiMode === "off" ? null : { provider: "google", scope: aiMode, at: new Date().toISOString() };
    const row = jobRow(req.science, "report", title, { documentIds, moleculeIds, aiMode, aiSignature, consent },
      [documentIds, moleculeIds, aiMode, aiSignature]);
    sendJob(res, await submit(row));
  });

  const intelligenceJson = express.json({ limit: "16kb", inflate: false });
  router.post("/intelligence/plan", intelligenceJson, async (req, res) => {
    await confirmProject(req);
    res.json({ plan: buildIntelligencePlan(req.body) });
  });

  async function parentReport(req) {
    const report = await owned(req);
    if (report.kind !== "report" || report.status !== "completed" || report.project_id !== req.science.project)
      throw scienceFailure("Open a completed report in the selected project.", 404);
    await confirmProject(req);
    return report;
  }

  router.get("/jobs/:id/intelligence", async (req, res) => {
    const report = await parentReport(req);
    const rows = await store.children(req.science.owner, req.science.project, report.id);
    res.json({ jobs: rows.filter(row => row.kind === "analysis").map(row => serialJob(row)) });
  });

  router.post("/jobs/:id/intelligence", intelligenceJson, async (req, res) => {
    requireService();
    const report = await parentReport(req);
    const plan = buildIntelligencePlan(req.body);
    if (plan.searchPublic && typeof findPapers !== "function") throw scienceFailure("Public literature discovery is unavailable. Select report-only research.", 503);
    const semanticMode = req.body?.semanticMode ?? "local";
    if (!["local", "public-metadata"].includes(semanticMode))
      throw scienceFailure("Choose a supported embedding mode.");
    const external = semanticMode === "public-metadata";
    if (external && (!plan.searchPublic || req.body?.shareWithAi !== true))
      throw scienceFailure("Authorize sending the question and public paper metadata to the external AI provider.", 403);
    if (external && !embedder.configured)
      throw scienceFailure("External embeddings are unavailable. Run with local ranking or configure ScrapeTx AI.", 503);
    const fresh = field(req.body?.fresh, 64);
    if (fresh && !/^[A-Za-z0-9-]+$/.test(fresh)) throw scienceFailure("Invalid research run identifier.");
    const embeddingSignature = external ? embedder.signature : "";
    const consent = external ? { scope: semanticMode, at: new Date().toISOString() } : null;
    const documents = await reportInputs(store, req.science.owner, req.science.project, report.result.documentIds, "document");
    const revisions = { report: report.revision, documents: documents.map(doc => doc.revision) };
    const title = "Research intelligence · " + plan.question.slice(0, 200);
    const row = jobRow(req.science, "analysis", title, { plan, semanticMode, consent, embeddingSignature, revisions },
      [report.id, revisions, plan, semanticMode, embeddingSignature, fresh]);
    sendJob(res, await submit({ ...row, parent_id: report.id }));
  });

  async function reviewAnalysis(req, res, change) {
    const job = await owned(req);
    if (job.kind !== "analysis" || job.project_id !== req.science.project || job.status !== "completed")
      throw scienceFailure("Open a finished analysis in the selected project.", 404);
    await confirmProject(req);
    const saved = await jobs.transition(req.science.owner, job.id, row => {
      const result = change(row.result);
      return result ? { result } : null;
    });
    res.json(serialJob(saved, true));
  }

  router.patch("/jobs/:id/screening/:studyId", intelligenceJson, async (req, res) => {
    const { decision } = req.body || {};
    if (!["include", "exclude", "review"].includes(decision)) throw scienceFailure("Choose a screening decision.");
    const reason = intelligenceText(req.body.reason, 400, true);
    await reviewAnalysis(req, res, result => {
      const study = result.studies.find(item => item.id === req.params.studyId);
      if (!study) throw scienceFailure("This study is unavailable in the analysis.", 404);
      const history = result.screeningHistory;
      const last = history.findLast(item => item.studyId === study.id);
      if (last?.decision === decision && last.reason === reason) return null;
      if (history.length >= 192) throw scienceFailure("This analysis reached its screening history limit. Start a fresh run to make further decisions.", 409);
      return { ...result, screeningHistory: [...history, { studyId: study.id, decision, reason, at: new Date().toISOString() }] };
    });
  });

  router.patch("/jobs/:id/claims/:claimId", intelligenceJson, async (req, res) => {
    const { status } = req.body || {};
    if (!["human-verified", "rejected"].includes(status)) throw scienceFailure("Choose a valid claim review decision.");
    await reviewAnalysis(req, res, result => {
      const claim = result.claims.find(item => item.id === req.params.claimId);
      if (!claim?.evidence.quote) throw scienceFailure("This claim has no passage to review.", 404);
      if (claim.status === status) return null;
      return {
        ...result, claims: result.claims.map(item => item.id === claim.id
          ? { ...item, status, review: { status, at: new Date().toISOString() } } : item),
      };
    });
  });

  router.get("/jobs/:id/figures", async (req, res) => {
    const report = await parentReport(req);
    const rows = await store.figures(req.science.owner, req.science.project, report.id);
    res.json({ jobs: rows.map(row => ({
      ...serialJob(row), source: row.source || null, attachments: row.attachments || [],
    })) });
  });

  router.post("/jobs/:id/figure-preview", intelligenceJson, async (req, res) => {
    requireService();
    const report = await parentReport(req);
    const body = req.body || {};
    const doc = await documentForReport(report, body.documentId);
    const selection = figureSelection(doc, body, true);
    const cancel = new AbortController();
    res.once("close", () => cancel.abort());
    const preview = await acquireFigure(doc, selection, processor, files, cancel.signal);
    res.set("X-Figure-Page-Count", String(preview.pageCount));
    res.type("image/png").send(preview.details.bytes);
  });

  router.post("/jobs/:id/figures", intelligenceJson, async (req, res) => {
    requireService();
    const report = await parentReport(req);
    const body = req.body || {};
    const doc = await documentForReport(report, body.documentId);
    const selection = figureSelection(doc, body);
    const options = figureOptions(body);
    const fresh = field(body.fresh, 64);
    if (fresh && !/^[a-zA-Z0-9-]+$/.test(fresh)) throw scienceFailure("Invalid figure run identifier.");
    if (options.mode === "interpret" && body.shareWithAi !== true)
      throw scienceFailure("Authorize sending the selected figure, caption and linked source excerpts to the external AI provider.", 403);
    if (options.mode === "interpret" && !ai.configured)
      throw scienceFailure("Figure interpretation requires the native AI connection.", 503);
    const consent = options.mode === "interpret" ? { provider: "google", signature: ai.signature, at: new Date().toISOString() } : null;
    const job = jobRow(req.science, "figure", "Scientific figure",
      { documentId: doc.id, selection, options, consent }, ["vision-1", report.id, doc.id, selection, options, consent?.signature, fresh]);
    sendJob(res, await submit({ ...job, parent_id: report.id }));
  });

  async function editableFigure(req) {
    const job = await owned(req);
    if (job.kind !== "figure" || job.status !== "completed" || job.project_id !== req.science.project)
      throw scienceFailure("Open a completed figure in the selected project.", 404);
    await confirmProject(req);
    return job;
  }

  function requireFigureRevision(body, row) {
    if (!Number.isInteger(body.revision) || body.revision !== row.revision)
      throw scienceFailure("The figure was updated. Reload its latest revision and retry.", 409);
  }

  router.patch("/jobs/:id/structures", intelligenceJson, async (req, res) => {
    requireService();
    const job = await editableFigure(req);
    const body = req.body || {};
    requireFigureRevision(body, job);
    const { status } = body;
    const current = job.result.structures.find(item => item.id === body.structureId);
    const candidate = job.result.candidates.find(item => item.id === body.structureId);
    if (!["needs-review", "human-verified", "rejected"].includes(status)
        || (body.structureId && !current && !candidate) || (status === "rejected" && !current)
        || (status === "human-verified" && body.confirmSource !== true))
      throw scienceFailure("Choose a structure revision and confirm any source match explicitly.");
    if (status === "human-verified" && job.result.restrictions)
      throw scienceFailure(job.result.restrictions, 422);
    const cancelled = new AbortController();
    res.once("close", () => cancelled.abort());
    const smiles = status === "rejected" ? current.inputSmiles : body.smiles;
    const molecule = status === "rejected" ? null : await inspectStructure(processor, smiles, cancelled.signal);
    if (status === "human-verified" && molecule.stereochemistry?.unassigned && body.confirmUnassigned !== true)
      throw scienceFailure("Confirm that the source leaves these stereochemical assignments unspecified.", 422);
    const registry = body.lookup === true && molecule && lookupDrugs
      ? await identifyStructure(lookupDrugs, molecule)
      : (current && current.inputSmiles === smiles ? current.registry : null);
    const remarks = field(body.note, 500);
    const label = field(body.label, 120, current?.label || candidate?.label || "Reviewed structure");
    const next = await jobs.transition(req.science.owner, job.id, async row => {
      requireFigureRevision(body, row);
      const { structures, assets } = row.result;
      if (!current && structures.length >= 12) throw scienceFailure("This figure has reached its structure limit.", 409);
      if ((current?.reviews.length || 0) >= 24) throw scienceFailure("This structure has reached its review history limit.", 409);
      const id = current?.id || candidate?.id || "editor-" + sha256(JSON.stringify([row.id, row.revision, smiles])).slice(0, 16);
      const assetId = "structure-" + id;
      const { svg, molfile, ...details } = molecule || {};
      const shape = molecule ? details : current.molecule;
      const published = status === "human-verified" && body.attach === true;
      const revision = {
        at: new Date().toISOString(), status, inputSmiles: smiles, isomericSmiles: shape.isomericSmiles,
        inchiKey: shape.inchiKey, note: remarks, attached: published,
      };
      const revisionItem = {
        id, label, bounds: current?.bounds || candidate?.bounds || null, inputSmiles: smiles, molecule: shape, registry,
        verification: status, attached: published, reviews: [...(current?.reviews || []), revision],
      };
      const updated = [...structures.filter(item => item.id !== id), revisionItem];
      return { result: {
        ...row.result, structures: updated,
        assets: molecule ? { ...assets, [assetId]: { svg, molfile } } : assets,
        attachments: updated.filter(item => item.attached && item.verification === "human-verified").map(item => ({
          id: item.id, label: item.label, isomericSmiles: item.molecule.isomericSmiles, inchiKey: item.molecule.inchiKey,
          formula: item.molecule.formula, verification: item.verification, bounds: item.bounds,
          reviewedAt: item.reviews.at(-1)?.at || null,
        })),
      } };
    });
    res.json(serialJob(next, true));
  });

  router.post("/jobs/:id/structure-comparison", intelligenceJson, async (req, res) => {
    requireService();
    const job = await editableFigure(req);
    const body = req.body || {};
    const structure = job.result.structures.find(item => item.id === body.structureId);
    if (!structure || typeof body.comparisonSmiles !== "string" || body.comparisonSmiles.length > 1200)
      throw scienceFailure("Select a reviewed structure and supply a comparison SMILES.");
    const cancel = new AbortController();
    res.once("close", () => cancel.abort());
    const result = await processor.compareMolecules(structure.molecule.isomericSmiles, body.comparisonSmiles, cancel.signal);
    if (!Number.isFinite(result.similarity) || result.similarity < 0 || result.similarity > 1)
      throw scienceFailure("The structure comparison did not return a valid similarity.", 502);
    res.json({ ...result, evidence: job.result.source, structureId: structure.id });
  });

  router.patch("/jobs/:id/digitizations", express.json({ limit: "96kb", inflate: false }), async (req, res) => {
    const job = await editableFigure(req);
    const body = req.body || {};
    requireFigureRevision(body, job);
    const permitted = ["line-graph", "scatter-plot"];
    if (!permitted.includes(job.result.classification.kind))
      throw scienceFailure("Select a line graph or scatter plot for numerical digitization.", 422);
    const estimate = saveDigitization(body, job.result.source);
    const saved = await jobs.transition(req.science.owner, job.id, row => {
      requireFigureRevision(body, row);
      const records = row.result.digitizations;
      if (records.length >= 8) throw scienceFailure("This figure has reached its digitization history limit.", 409);
      const version = { ...estimate, revision: row.revision + 1, at: new Date().toISOString() };
      return { result: { ...row.result, digitizations: [...records, version] } };
    });
    res.json(serialJob(saved, true));
  });

  router.get("/jobs", async (req, res) => {
    await confirmProject(req);
    const rows = await store.list(req.science.owner, req.science.project);
    res.json({ jobs: rows.map(row => serialJob(row)) });
  });
  router.get("/jobs/:id", async (req, res) => res.json(serialJob(await owned(req), true)));
  router.post("/jobs/:id/cancel", async (req, res) => {
    const id = (await owned(req)).id;
    res.json(serialJob(await jobs.cancel(req.science.owner, id)));
  });
  router.post("/jobs/:id/retry", async (req, res) => {
    const before = await owned(req);
    if (((before.input.aiMode && before.input.aiMode !== "off") || before.input.semanticMode === "public-metadata"
        || before.input.options?.mode === "interpret") && req.body?.shareWithAi !== true)
      throw scienceFailure("Confirm the same AI sharing permission before retrying this report.", 403);
    res.json(serialJob(await jobs.retry(req.science.owner, before.id)));
  });
  router.patch("/jobs/:id/measurements/:measurementId", express.json({ limit: "16kb" }), async (req, res) => {
    const job = await owned(req);
    if (job.kind === "analysis" && job.project_id !== req.science.project)
      throw scienceFailure("Open the analysis in the selected project.", 404);
    const { measurementId } = req.params;
    const status = req.body?.status;
    if (!["human-verified", "rejected"].includes(status)) throw scienceFailure("Choose a valid review decision.");
    const saved = await jobs.transition(req.science.owner, job.id, row => {
      const measurements = row.result?.measurements;
      const reading = measurements?.find(item => item.id === measurementId);
      if (!reading) throw scienceFailure("This measurement is unavailable in the scientific result.", 404);
      if (reading.verificationStatus === status) return null;
      if (status === "human-verified" && (!Number.isFinite(reading.value) || !reading.unit || !reading.evidence.quote))
        throw scienceFailure("A source match requires an explicit numeric value, original unit and evidence.", 422);
      return { result: {
        ...row.result,
        measurements: measurements.map(item => item.id === measurementId
          ? { ...item, verificationStatus: status, review: { at: new Date().toISOString(), status } }
          : item),
      } };
    });
    res.json(serialJob(saved, true));
  });
  router.get("/jobs/:id/files/:fileId", async (req, res) => {
    const row = await owned(req);
    const file = row.input.files?.find(item => item.id === req.params.fileId);
    const asset = row.result?.assets?.[req.params.fileId];
    const headers = { "Content-Security-Policy": "default-src 'none'; sandbox", "Cross-Origin-Resource-Policy": "same-origin" };
    res.set(headers);
    if (file) {
      const source = (await files.load(row)).find(item => item.id === file.id);
      return res.attachment(file.name).type(file.mediaType).send(decodeScientificBytes(source.data, file.size));
    }
    if (row.kind === "molecule" && req.params.fileId === "structure" && row.result?.svg)
      return res.type("image/svg+xml").send(row.result.svg);
    if (row.kind === "figure" && req.params.fileId === ORIGINAL_FIGURE_ASSET && asset?.mediaType === "image/png")
      return res.type("image/png").send(decodeScientificBytes(asset.data, 1024 * 1024));
    if (row.kind === "figure" && req.params.fileId.startsWith("structure-")) {
      const extension = req.params.fileId.match(/\.(mol|sdf)$/)?.[1];
      const assetId = req.params.fileId.replace(/\.(mol|sdf)$/, "");
      const shape = row.result?.assets?.[assetId];
      if (extension && shape?.molfile) {
        const structure = row.result.structures.find(item => "structure-" + item.id === assetId);
        return res.attachment("structure." + extension).type(extension === "mol" ? "chemical/x-mdl-molfile" : "chemical/x-mdl-sdfile")
          .send(extension === "sdf" ? structureSdf(shape.molfile, row.result.source, structure) : shape.molfile);
      }
      if (!extension && shape?.svg) return res.type("image/svg+xml").send(shape.svg);
    }
    if (req.params.fileId.startsWith("figure-") && asset?.mediaType === "image/png")
      return res.type("image/png").send(decodeScientificBytes(asset.data, 1024 * 1024));
    throw scienceFailure("This scientific file is unavailable in your workspace.", 404);
  });
  router.use((error, _req, res, next) => {
    if (error.type === "entity.too.large") return res.status(413).json({ error: "The scientific upload exceeds the 8 MiB combined file limit." });
    if (error.type === "entity.parse.failed") return res.status(400).json({ error: "Send a valid scientific request." });
    if (!error.status) return next(error);
    res.status(error.status).json({
      error: error.message,
      ...(["Europe PMC", PMC_OAI_SOURCE].includes(error.source) ? {
        code: error.code, source: error.source, retryable: !!error.retryable,
        attempts: error.attempts || [], retryAfterMs: error.retryAfterMs ?? null,
      } : {}),
    });
  });
  return router;
}
