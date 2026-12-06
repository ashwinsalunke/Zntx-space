import React, { lazy, Suspense, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { ArrowLeft, ArrowRight, Check, Clock, FileText, FlaskConical, LoaderCircle, Microscope, RefreshCw, Upload, X } from "lucide-react";
import { useApp } from "./app-context.js";
import { api } from "./lib.js";
import { jobPath, pendingJob, pendingJobs, scientificPath, submitScientificFiles, useScienceQuery } from "./scientific-client.js";
import { EvidenceDialog, ReportOutput } from "./ScientificReportViews.jsx";
import { IntelligenceOutput } from "./ScientificIntelligence.jsx";
import { FigureJobOutput } from "./FigureIntelligence.jsx";
import "./scientific-report.css";

const ScientificSessions = lazy(() => import("./ScientificSessions.jsx"));

const typeLabel = { document: "Document", molecule: "Molecular calculation", report: "Report", analysis: "Research intelligence",
  figure: "Figure intelligence", "knowledge-graph": "Knowledge Graph" };
const stateLabel = { queued: "Queued", running: "Processing", completed: "Complete", failed: "Needs attention", cancelled: "Cancelled" };
const post = (path, projectId, body) => api(path, { projectId, method: "POST", body: JSON.stringify(body) });

function SourceForm({ pmcid, projectId, ready, onCreated }) {
  const [source, setSource] = useState(pmcid ? "pmc" : "file");
  const [identifier, setIdentifier] = useState(pmcid);
  const [files, setFiles] = useState([]);
  const [authorized, setAuthorized] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const request = useRef(null);
  const validId = /^PMC\d{1,12}$/i.test(identifier.trim());
  useEffect(() => () => request.current?.abort(), []);
  async function submit(event) {
    event.preventDefault();
    const controller = new AbortController();
    request.current = controller;
    setBusy(true);
    setError("");
    try {
      const result = source === "pmc"
        ? await api("/api/scientific/documents", { projectId, method: "POST", body: JSON.stringify({ pmcid: identifier.trim() }),
          signal: controller.signal })
        : await submitScientificFiles(files, projectId, controller.signal);
      if (!controller.signal.aborted) onCreated(result);
    } catch (failure) {
      if (!controller.signal.aborted) setError(failure.message);
    } finally {
      if (request.current === controller && !controller.signal.aborted) setBusy(false);
    }
  }
  return (
    <form className="science-card science-form" onSubmit={submit}>
      <h2><FileText size={19} aria-hidden="true" /> Add a source</h2>
      <fieldset className="science-source-options" disabled={busy}>
        <legend className="sr-only">Source type</legend>
        <label><input type="radio" name="science-source" checked={source === "file"} onChange={() => { setSource("file"); setError(""); }} /> Files</label>
        <label><input type="radio" name="science-source" checked={source === "pmc"} onChange={() => { setSource("pmc"); setError(""); }} /> Open-access JATS</label>
      </fieldset>
      {source === "file" ? <>
        <label className="field-label">Source files
          <input type="file" multiple accept=".xml,.jats,.pdf,.csv,.tsv,.png,.jpg,.jpeg" onChange={event => {
            setFiles([...event.target.files]);
            setAuthorized(false);
          }} />
        </label>
        <p className="science-hint">Choose a PDF, JATS XML or dataset. Add matching CSV, TSV or figure files in the same selection. Up to 8 MiB combined.</p>
        <label className="science-check">
          <input type="checkbox" checked={authorized} onChange={event => setAuthorized(event.target.checked)} />
          I have permission to process and store these files in this workspace.
        </label>
      </> : <label className="field-label">PMC identifier
        <input value={identifier} disabled={busy} maxLength={16} placeholder="PMC7110002" onChange={event => setIdentifier(event.target.value)} />
        <small className="science-hint">Looks up reusable full text in Europe PMC. On a connection failure, the Python backend can try the PubMed Central open-access archive.</small>
      </label>}
      {error && <>
        <p className="science-error" role="alert">{error}</p>
        {source === "pmc" && validId && <div className="science-actions">
          <a className="btn" href={"https://pmc.ncbi.nlm.nih.gov/articles/" + identifier.trim().toUpperCase() + "/"}
            target="_blank" rel="noopener noreferrer">Open PubMed Central record</a>
          <button type="button" className="btn" onClick={() => { setSource("file"); setError(""); }}>Upload authorized XML or PDF</button>
        </div>}
      </>}
      <div className="science-actions">
        <button className="btn primary" disabled={!ready || busy || (source === "pmc" ? !validId : !files.length || !authorized)}>
          {busy ? <LoaderCircle className="spin" size={16} aria-hidden="true" /> : <Upload size={16} aria-hidden="true" />}
          {busy ? "Preparing source…" : "Process source"}
        </button>
        {busy && source === "pmc" && <button type="button" className="btn" onClick={() => {
          request.current?.abort();
          setBusy(false);
        }}>Cancel retrieval</button>}
      </div>
    </form>
  );
}

function CompoundForm({ projectId, compound, enabled, onCreated }) {
  const [mode, setMode] = useState(compound ? "search" : "smiles");
  const [value, setValue] = useState(compound);
  const [label, setLabel] = useState("");
  const [results, setResults] = useState(null);
  const [resolvedQuery, setResolvedQuery] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function run(action) {
    setBusy(true);
    setError("");
    try { await action(); }
    catch (failure) { setError(failure.message); }
    finally { setBusy(false); }
  }
  async function submit(event) {
    event.preventDefault();
    if (mode === "smiles") await run(async () => onCreated(await post("/api/scientific/molecules", projectId, { smiles: value.trim(), label })));
    else await run(async () => {
      const q = value.trim();
      const found = await api("/api/biomedical/drugs?" + new URLSearchParams({ q }));
      setResults(found.results.filter(item => item.cid && item.smiles));
      setResolvedQuery(q);
    });
  }
  function changeMode(value) {
    setMode(value);
    setValue(value === "search" ? compound : "");
    setResults(null);
    setError("");
  }
  return (
    <details className="science-card science-compounds" open={compound ? true : undefined}>
      <summary><FlaskConical size={19} aria-hidden="true" /> Calculate a molecular structure</summary>
      <form onSubmit={submit} className="science-form">
        <label className="field-label">Structure input
          <select value={mode} onChange={event => changeMode(event.target.value)}>
            <option value="smiles">SMILES</option>
            <option value="search">PubChem compound lookup</option>
          </select>
        </label>
        <label className="field-label">{mode === "smiles" ? "SMILES" : "Compound name"}
          <input value={value} placeholder={mode === "smiles" ? "CCO" : "Caffeine"} maxLength={mode === "smiles" ? 1200 : 300} onChange={event => {
            setValue(event.target.value);
            setResults(null);
          }} />
        </label>
        {mode === "smiles" && <label className="field-label">Label <span className="science-hint">(optional)</span>
          <input value={label} maxLength={160} onChange={event => setLabel(event.target.value)} />
        </label>}
        {!enabled && <p className="science-hint">RDKit must be available on the private service.</p>}
        {error && <p className="science-error" role="alert">{error}</p>}
        <button className="btn" disabled={!value.trim() || busy || !enabled}>
          {mode === "smiles" ? "Calculate structure" : "Find compounds"}
        </button>
      </form>
      {results && <div className="science-compound-results">
        {results.length ? results.map(item => <div className="science-job-row" key={item.cid}>
          <span><strong>{item.name}</strong><small>PubChem CID {item.cid}{item.chemblId ? " · " + item.chemblId : ""}</small></span>
          <button className="btn" disabled={busy} onClick={() => run(async () =>
            onCreated(await post("/api/scientific/molecules", projectId, { cid: String(item.cid), query: resolvedQuery, label: item.name })))}>
            Calculate
          </button>
        </div>) : <p className="science-hint">No matching record with a structure was returned.</p>}
      </div>}
    </details>
  );
}

function SelectJobs({ label, rows, selection, onChange, max }) {
  return (
    <fieldset className="science-picks">
      <legend>{label} <small>{selection.length}/{max}</small></legend>
      {rows.map(row => <label className="science-check" key={row.id}>
        <input type="checkbox" checked={selection.includes(row.id)} disabled={selection.length >= max && !selection.includes(row.id)}
          onChange={event => onChange(event.target.checked ? [...selection, row.id] : selection.filter(id => id !== row.id))} />
        <span>{row.title}</span>
      </label>)}
    </fieldset>
  );
}

function BuildReport({ jobs, projectId, ready, aiAvailable, defaultTitle, onCreated }) {
  const [documentIds, setDocuments] = useState([]);
  const [moleculeIds, setMolecules] = useState([]);
  const [title, setTitle] = useState(defaultTitle);
  const [aiMode, setMode] = useState("off");
  const [shareWithAi, setShare] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const documents = jobs.filter(job => job.kind === "document" && job.status === "completed");
  const molecules = jobs.filter(job => job.kind === "molecule" && job.status === "completed");
  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      onCreated(await post("/api/scientific/reports", projectId, { title, documentIds, moleculeIds, aiMode, shareWithAi }));
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }
  return <form className="science-card science-form" onSubmit={submit}>
    <h2><Microscope size={19} aria-hidden="true" /> Build a report</h2>
    {documents.length ? <>
      <label className="field-label">Report title
        <input value={title} maxLength={200} placeholder="Scientific report" onChange={event => setTitle(event.target.value)} />
      </label>
      <SelectJobs label="Processed sources" rows={documents} selection={documentIds} max={4} onChange={value => { setDocuments(value); setShare(false); }} />
      {!!molecules.length && <SelectJobs label="Molecular calculations" rows={molecules} selection={moleculeIds} max={3} onChange={setMolecules} />}
      {aiAvailable && <label className="field-label">Extract with AI <span className="science-hint">(optional)</span>
        <select value={aiMode} onChange={event => { setMode(event.target.value); setShare(false); }}>
          <option value="off">Local analysis</option>
          <option value="text">Find additional values in source excerpts</option>
          <option value="text-and-figures">Review excerpts and figure labels</option>
        </select>
      </label>}
      {aiMode !== "off" && <label className="science-check">
        <input type="checkbox" checked={shareWithAi} onChange={event => setShare(event.target.checked)} />
        Allow sending excerpts from these selected documents{aiMode === "text-and-figures" ? " and up to two extracted figure previews" : ""} to Google’s external AI API for this report.
      </label>}
      {error && <p className="science-error" role="alert">{error}</p>}
      <button className="btn primary" disabled={!ready || busy || !documentIds.length || (aiMode !== "off" && !shareWithAi)}>
        <ArrowRight size={16} aria-hidden="true" /> {busy ? "Creating…" : "Create report"}
      </button>
    </> : <p className="science-hint">Process a source first, then select it here to create a report.</p>}
  </form>;
}

function RecentJobs({ jobs, error, onRefresh, loading }) {
  return <aside className="science-card science-jobs" aria-label="Scientific jobs">
    <div className="science-card-title">
      <h2>Recent jobs</h2>
      <button className="icon-btn" aria-label="Refresh scientific jobs" onClick={onRefresh}><RefreshCw size={17} aria-hidden="true" /></button>
    </div>
    {error && <p className="science-error" role="alert">{error}</p>}
    {loading && <p className="science-hint" role="status">Loading jobs…</p>}
    {!loading && !error && !jobs.length && <p className="science-hint">Sources, calculations and reports appear here as they run.</p>}
    <ul>
      {jobs.map(job => <li key={job.id}>
        <Link className="science-job-row" to={scientificPath(job.id)}>
          <span>
            <strong>{job.title}</strong>
            <small>{typeLabel[job.kind]} · {stateLabel[job.status]}{pendingJob(job) ? " " + job.progress + "%" : ""}</small>
          </span>
          {job.status === "completed" ? <Check size={17} aria-hidden="true" /> : <Clock size={17} aria-hidden="true" />}
        </Link>
      </li>)}
    </ul>
  </aside>;
}

function JobDetail({ jobId, projectId }) {
  const [refresh, setRefresh] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [consent, setConsent] = useState(false);
  const [evidence, inspect] = useState(null);
  const [savedFigure, setSavedFigure] = useState(null);
  const state = useScienceQuery(jobPath(jobId), projectId, refresh, pendingJob);
  const job = savedFigure && savedFigure.revision >= (state.data?.revision ?? -1) ? savedFigure : state.data;
  const consentRequired = job?.aiMode !== "off" || job?.semanticMode === "public-metadata" || job?.figureMode === "interpret";
  const reload = () => setRefresh(value => value + 1);

  async function change(action) {
    setBusy(true);
    setError("");
    try {
      await post(jobPath(jobId) + "/" + action, projectId, { shareWithAi: consent });
      setConsent(false);
      setRefresh(value => value + 1);
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }
  return <>
    <Link to="/scientific-report" className="science-back"><ArrowLeft size={16} aria-hidden="true" /> Scientific Report workspace</Link>
    {state.error && <p className="science-error" role="alert">{state.error} <button className="btn" onClick={() => setRefresh(value => value + 1)}>Retry loading</button></p>}
    {!job && !state.error && <p role="status" className="science-hint">Loading this job…</p>}
    {job && <header className="science-heading">
      <div><p className="science-job-kind">{typeLabel[job.kind]} · {stateLabel[job.status]}</p><h1>{job.title}</h1></div>
      {job.kind === "report" && job.status === "completed" && job.projectId && <Link className="btn"
        to={"/scientific-report?workspace=sessions&report=" + encodeURIComponent(job.id)}>Start research session <ArrowRight size={16} /></Link>}
    </header>}
    {job && job.status !== "completed" && <section className="science-card science-job-status">
      <h2 role="status">{job.stage}</h2>
      {pendingJob(job) && <>
        <progress aria-label="Scientific job progress" max="100" value={job.progress} />
        <p className="science-hint">You can return to this job from the workspace.</p>
        <button className="btn" disabled={busy} onClick={() => change("cancel")}><X size={16} aria-hidden="true" /> Cancel job</button>
      </>}
      {job.error && <p className="science-error" role="alert">{job.error}</p>}
      {job.canRetry && <>
        {consentRequired && <label className="science-check">
          <input type="checkbox" checked={consent} onChange={event => setConsent(event.target.checked)} />
          {job.semanticMode === "public-metadata"
            ? "Allow sending the query and public metadata to Google’s external AI API again."
            : job.figureMode === "interpret" ? "Allow sending the selected figure, caption and linked excerpts to Google again."
            : "Allow sending the same excerpts" + (job.aiMode === "text-and-figures" ? " and figure previews" : "") + " to Google’s external AI API again."}
        </label>}
        <button className="btn" disabled={busy || (consentRequired && !consent)} onClick={() => change("retry")}><RefreshCw size={16} aria-hidden="true" /> Retry job</button>
      </>}
      {error && <p className="science-error" role="alert">{error}</p>}
    </section>}
    {job?.status === "completed" && (job.kind === "analysis"
      ? <IntelligenceOutput job={job} inspect={inspect} onSaved={reload} />
      : job.kind === "figure" ? <FigureJobOutput job={job} inspect={inspect} onSaved={next => { setSavedFigure(next); reload(); }} />
        : job.kind === "knowledge-graph" ? <Link className="btn"
          to={scientificPath(job.reportId, "knowledge-graph") + "&version=" + job.id}>Open graph in report</Link>
          : <ReportOutput job={job} onReview={reload} />)}
    {evidence && <EvidenceDialog entry={{ jobId, projectId: job?.projectId, ...evidence }}
      onClose={() => inspect(null)} onReview={reload} />}
  </>;
}

export default function ScientificReport() {
  const { activeProject, activeProjectId, notify } = useApp();
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const [refresh, setRefresh] = useState(0);
  const job = params.get("job");
  const sessions = params.get("workspace") === "sessions";
  const projectId = activeProjectId || "";
  const status = useScienceQuery(job || sessions ? "" : "/api/scientific/status", projectId, refresh);
  const queue = useScienceQuery(job || sessions ? "" : "/api/scientific/jobs", projectId, refresh, pendingJobs);
  const ready = !!status.data?.ready;
  function open(newJob) {
    if (newJob.reused) notify("Opened the existing job for these inputs.");
    navigate(scientificPath(newJob.id));
  }
  return <section className="page scientific-page">
    {sessions ? <Suspense fallback={<p role="status">Opening research sessions…</p>}>
      <ScientificSessions project={projectId} session={params.get("session") || ""} initialReport={params.get("report") || ""} />
    </Suspense> : <>
    {job ? <JobDetail key={job} jobId={job} projectId={projectId} /> : <>
      <header className="science-heading">
        <div><h1>Scientific Report</h1><p>Extract structured evidence from full texts and datasets, then trace each value back to its source.</p></div>
        <div className="science-actions"><Link to="/scientific-report?workspace=sessions" className="btn primary">Research sessions <ArrowRight size={16} /></Link>
          {activeProject && <Link to="/projects" className="btn">{activeProject.title} <ArrowRight size={16} aria-hidden="true" /></Link>}</div>
      </header>
      {(status.error || status.data && !ready) && <div className="science-service-note">
        <span>{status.error || (status.data.configured ? "The private scientific service is offline or needs a matching parser version." : "Start the private scientific service to process sources.")}</span>
        <button className="btn" onClick={() => setRefresh(value => value + 1)}><RefreshCw size={15} aria-hidden="true" /> Check connection</button>
      </div>}
      <div className="science-workspace-grid">
        <div className="science-workspace-forms">
          <SourceForm key={params.get("pmcid") || projectId} pmcid={params.get("pmcid") || ""} projectId={projectId} ready={ready} onCreated={open} />
          <BuildReport jobs={queue.data?.jobs || []} projectId={projectId} ready={ready} aiAvailable={!!status.data?.features.ai}
            defaultTitle={(params.get("topic") || "").slice(0, 200)} onCreated={open} />
          <CompoundForm key={params.get("compound") || projectId} compound={params.get("compound") || ""} projectId={projectId} enabled={!!status.data?.features.rdkit} onCreated={open} />
        </div>
        <RecentJobs jobs={queue.data?.jobs || []} error={queue.error} loading={!queue.error && !queue.data} onRefresh={() => setRefresh(value => value + 1)} />
      </div>
    </>}
    </>}
  </section>;
}
