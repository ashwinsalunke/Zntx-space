import React, { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ArrowLeft, ArrowRight, ClipboardCheck, Download, FileText, Microscope, X } from "lucide-react";
import { Modal } from "./App.jsx";
import { labDownload, labLocation, labRequest, labSession, labWrite, useLabQuery } from "./laboratory-client.js";
import { pendingJob, useScienceQuery, useSourceAsset } from "./scientific-client.js";
import { ScienceTabs } from "./ScienceTabs.jsx";
import { scientificLocation } from "../shared/scientific-data.js";
import SessionForm, { PlanSteps } from "./ScientificSessionForm.jsx";
import "./scientific-sessions.css";

const sessionsPath = "/scientific-report?workspace=sessions";
const sessionPath = id => sessionsPath + (id ? "&session=" + encodeURIComponent(id) : "");
const stateLabel = { queued: "Queued", running: "Running", completed: "Complete", failed: "Needs attention", cancelled: "Paused" };
const kindLabel = {
  "published-finding": "Indexed finding", "document-passage": "Document excerpt", metadata: "Citation metadata",
  "curated-record": "Chemical identity", observation: "Observation", calculation: "Calculation",
  "digitized-estimate": "Digitized estimate", prediction: "Computational prediction", "ai-interpretation": "AI-extracted result",
  hypothesis: "Proposed hypothesis", "graph-link": "Graph relationship", figure: "Figure",
};
const tabs = [["report", "Report"], ["evidence", "Evidence"], ["verification", "Verification"], ["usage", "Plan and usage"]];
const currency = new Intl.NumberFormat(undefined, { style: "currency", currency: "USD", maximumFractionDigits: 8 });
const ancillaryKinds = new Set(["curated-record", "figure", "digitized-estimate", "graph-link"]);
const reading = value => value.original + (value.unit ? " " + value.unit : " (unit unspecified)");

function SourceInspector({ row, onClose }) {
  const [showFile, prepareFile] = useState(false);
  const fileId = row.locator.fileId;
  const document = row.metadata.documentId || (row.href?.includes("experimental-data") || row.kind === "document-passage" ? row.sourceId : "");
  const file = useSourceAsset(document, showFile ? fileId : "");
  const structure = useSourceAsset(row.sourceId, row.kind === "curated-record" ? row.metadata.structure : "");
  const where = scientificLocation(row.locator);
  return <Modal title="Research evidence" onClose={onClose} wide>
    <div className="modal-body science-evidence session-stack">
      <h3>{row.title}</h3>
      <p className="science-hint">{kindLabel[row.kind]} · {row.origin === "public" ? "Public index" : "Project source"} · {row.verification.replaceAll("-", " ")}</p>
      <dl className="science-evidence-meta">
        {where && <div><dt>Source location</dt><dd>{where}</dd></div>}
        {row.identifiers.length > 0 && <div><dt>Identifiers</dt><dd>{row.identifiers.join(", ")}</dd></div>}
        <div><dt>Method</dt><dd>{row.method}</dd></div>
        {row.value && <div><dt>Original reading</dt><dd>{reading(row.value)}</dd></div>}
        {row.metadata.formula && <div><dt>Molecular formula</dt><dd>{row.metadata.formula}</dd></div>}
        {row.kind === "graph-link" && <div><dt>Graph evidence</dt><dd>{row.metadata.supports} supporting · {row.metadata.contradicts} opposing</dd></div>}
        {row.kind === "digitized-estimate" && <div><dt>Saved digitization</dt><dd>{row.metadata.points} points · Revision {row.metadata.revision}</dd></div>}
        {row.metadata.rowCount >= 0 && <div><dt>Contributing rows</dt><dd>{row.metadata.rowCount}</dd></div>}
      </dl>
      {row.value?.conditions.length > 0 && <p>{row.value.conditions.map(([name, value]) => name + " " + value).join(" · ")}</p>}
      {row.quote && <blockquote>{row.quote}</blockquote>}
      {structure.url && <img className="session-structure" src={structure.url} alt={"RDKit structure for " + row.title} />}
      {row.screen && <p>Screening {row.screen.decision} · {row.screen.basis}</p>}
      {row.metadata.missingMethods?.length > 0 && <p>Reporting details to check: {row.metadata.missingMethods.join(", ")}</p>}
      <div className="science-actions">
        {row.href && <Link className="btn" to={row.href}>Open linked record <ArrowRight size={15} /></Link>}
        {row.url && <a className="btn" href={row.url} target="_blank" rel="noreferrer">Open original source <ArrowRight size={15} /></a>}
        {document && fileId && !showFile && <button className="btn" onClick={() => prepareFile(true)}>Prepare authorized file</button>}
        {file.url && <a className="btn" href={file.url + (row.locator.page ? "#page=" + row.locator.page : "")} target="_blank"
          rel="noreferrer">{row.locator.page ? "Open PDF at page " + row.locator.page : "Open source file"}</a>}
      </div>
      {file.error && <p className="science-error" role="alert">{file.error}</p>}
      {row.quoteDigest && <small className="science-hint">Excerpt SHA-256 {row.quoteDigest}</small>}
    </div>
  </Modal>;
}

function EvidenceList({ rows, inspect }) {
  const [scope, setScope] = useState("");
  const [query, setQuery] = useState("");
  const filtered = rows.filter(row => (!scope || row.origin === scope) &&
    (!query.trim() || [row.title, row.kind, ...row.identifiers].join(" ").toLowerCase().includes(query.trim().toLowerCase())));
  return <section className="science-card session-stack">
    <h2>Collected evidence</h2>
    <div className="session-grid">
      <label className="field-label">Filter evidence<input value={query} onChange={event => setQuery(event.target.value)} /></label>
      <label className="field-label">Source scope<select value={scope} onChange={event => setScope(event.target.value)}>
        <option value="">All sources</option><option value="public">Public index</option><option value="private">Project sources</option>
      </select></label>
    </div>
    <p className="science-hint">{filtered.length} of {rows.length} records · Ordered by retrieval relevance</p>
    {filtered.map(row => <article className="session-line" key={row.id}>
      <div><strong>{row.title}</strong><p className="science-hint">{kindLabel[row.kind]} · {row.origin === "public" ? "Public index" : "Project"} · {row.screen?.decision || row.verification}
        {row.retrieval.exactIdentity && " · Exact identifier"}{row.retrieval.semanticRank && " · Public semantic rank " + row.retrieval.semanticRank}</p></div>
      <button className="btn" type="button" onClick={() => inspect(row)}>Inspect evidence</button>
    </article>)}
  </section>;
}

function Usage({ plan, state, search, usage, approval }) {
  const missingTokens = usage?.modelRequests || usage?.unconfirmedExternalWork ? "Unavailable" : 0;
  return <div className="session-stack">
    <section className="science-card session-stack">
      <h2>Approved plan</h2>
      <p className="science-hint">Approved {new Date(approval.at).toLocaleString()} · {plan.budget.tools} tool executions · Up to {plan.budget.providerRequests} public requests</p>
      <PlanSteps plan={plan} state={state || {}} />
    </section>
    {usage && <section className="science-card session-stack">
      <h2>Session usage</h2>
      <dl className="science-evidence-meta">
        <div><dt>Tool executions</dt><dd>{usage.toolCalls}</dd></div><div><dt>Checkpoint reuses</dt><dd>{usage.reusedSteps}</dd></div>
        <div><dt>Provider attempts</dt><dd>{usage.publicRequests} literature · {usage.embeddingRequests} embedding · {usage.generationRequests} AI</dd></div>
        <div><dt>Cache hits</dt><dd>{usage.publicCacheHits ?? 0} literature · {usage.cacheHits} embeddings</dd></div><div><dt>Failures or limits</dt><dd>{usage.errors}</dd></div>
        <div><dt>Retries</dt><dd>{usage.retriedTools} tool · {usage.providerRetries} provider</dd></div>
        <div><dt>Reported tokens</dt><dd>{usage.inputTokens ?? missingTokens} in · {usage.outputTokens ?? missingTokens} out</dd></div>
        {usage.inputTokenEstimate > 0 && <div><dt>Estimated input tokens</dt><dd>{usage.inputTokenEstimate}</dd></div>}
        <div><dt>Processing time</dt><dd>{(usage.processingMs / 1000).toFixed(2)} s</dd></div>
        <div><dt>Estimated provider cost</dt><dd>{usage.estimatedUsd === null ? "Unavailable" : currency.format(usage.estimatedUsd)}
          {usage.unknownCost ? " · Incomplete estimate" : ""}</dd></div>
      </dl>
      {usage.unconfirmedExternalWork && <p className="science-hint">An interrupted request may have incurred provider usage.</p>}
    </section>}
    {search?.length > 0 && <section className="science-card session-stack"><h2>Public search activity</h2>
      {search.map(entry => <div className="session-line" key={entry.query}>
        <div><strong>{entry.query}</strong><p className="science-hint">{entry.source} · {entry.status} · {entry.indexedRecords} records
          {entry.cached ? " · Cached result" : " · " + entry.attempts.length + " attempts"}</p></div>
      </div>)}
    </section>}
  </div>;
}

function Verification({ output, inspect, review, pending }) {
  const [note, setNote] = useState("");
  const [decision, setDecision] = useState("accepted-for-review");
  const byId = new Map(output.evidence.map(row => [row.id, row]));
  const sourceButtons = ids => ids.map(id => byId.has(id) && <button className="btn" key={id} onClick={() => inspect(byId.get(id))}>Inspect source</button>);
  return <div className="session-stack">
    <section className="science-card session-stack"><h2>Scientific verification</h2><p className="science-hint">{output.verification.policy}</p>
      {output.verification.checks.map((item, index) => <article className="session-stack session-divider" key={index}>
        <strong>{item.status.replaceAll("-", " ")}</strong><p>{item.text}</p><small>{item.code.replaceAll("-", " ")}</small>
        <div className="science-actions">{sourceButtons(item.evidenceIds)}</div>
      </article>)}
      {output.verification.findings.map((item, index) => <article className="session-stack session-divider" key={index}>
        <p>{item.detail}</p><div className="science-actions">{sourceButtons(item.evidenceIds)}</div>
      </article>)}
      {!output.verification.checks.length && !output.verification.findings.length && <p>Check the included methods and passages at source.</p>}
    </section>
    <form className="science-card science-form" onSubmit={event => { event.preventDefault(); review(decision, note); }}>
      <h2><ClipboardCheck size={19} aria-hidden="true" /> Human review</h2>
      {(output.humanReviews || []).map(entry => <p className="session-line" key={entry.atRevision}>
        {entry.decision.replaceAll("-", " ")} · {entry.note}</p>)}
      <label className="field-label">Decision<select value={decision} onChange={event => setDecision(event.target.value)}>
        <option value="accepted-for-review">Ready for further review</option><option value="changes-requested">Changes requested</option>
      </select></label>
      <label className="field-label">Review note<input required maxLength={700} value={note} onChange={event => setNote(event.target.value)} /></label>
      <button className="btn" disabled={!note.trim() || pending}>Save review decision</button>
    </form>
  </div>;
}

function Report({ output, inspect }) {
  const byId = new Map(output.evidence.map(row => [row.id, row]));
  const related = output.evidence.filter(row => ancillaryKinds.has(row.kind) && row.screen?.decision !== "exclude");
  return <section className="science-card session-stack">
    <h2>Research output</h2><p>{output.objective}</p>
    {output.verification.status === "abstain" && <p className="science-service-note">The selected evidence was insufficient for a grounded result.</p>}
    {output.statements.map(statement => {
      const row = byId.get(statement.evidenceId);
      return row && <article className="session-line" key={row.id}>
        <div><strong>{row.title}</strong><p>{statement.kind === "recorded-value" ? reading(row.value) : row.quote}</p></div>
        <button className="btn" onClick={() => inspect(row)}>Inspect evidence</button>
      </article>;
    })}
    {related.length > 0 && <details className="science-collapse">
      <summary>Chemistry, figures and graph records</summary>
      {related.map(row => <article className="session-line" key={row.id}>
        <div><strong>{row.title}</strong><p className="science-hint">{kindLabel[row.kind]}</p></div>
        <button className="btn" onClick={() => inspect(row)}>Inspect evidence</button>
      </article>)}
    </details>}
    {output.proposedFollowup.length > 0 && <div><h3>Proposed follow-up</h3>
      <ul className="science-list">{output.proposedFollowup.map(item => <li key={item.action}>
        {item.action} {item.evidenceIds.map(id => byId.has(id) &&
          <button key={id} className="session-source-link" onClick={() => inspect(byId.get(id))}>Inspect source</button>)}
      </li>)}</ul></div>}
    <details className="science-collapse"><summary>Research limitations</summary>
      <ul className="science-list">{output.limitations.map(item => <li key={item}>{item}</li>)}</ul>
    </details>
  </section>;
}

function SessionDetail({ id, path, request, project, credential }) {
  const navigate = useNavigate();
  const [refresh, reset] = useState(0);
  const [tab, setTab] = useState("report");
  const [inspect, setInspect] = useState(null);
  const [busy, setBusy] = useState(false);
  const [resume, allowResume] = useState(false);
  const [remove, confirm] = useState(false);
  const [error, setError] = useState("");
  const exportRequest = useRef(null);
  useEffect(() => () => exportRequest.current?.abort(), []);
  const route = path + "/" + id;
  const current = useScienceQuery(route, project, refresh, pendingJob, request);
  const packet = current.data, output = packet?.output;
  async function mutate(action, body = {}) {
    setBusy(true);
    setError("");
    try {
      if (action === "delete") {
        await request(route, { method: "DELETE" });
        navigate(sessionsPath);
        return;
      }
      await labWrite(request, route + "/" + action, body);
      allowResume(false);
      reset(value => value + 1);
    } catch (failure) { setError(failure.message); } finally { setBusy(false); }
  }
  async function download(format) {
    const controller = new AbortController();
    exportRequest.current = controller;
    setBusy(true);
    setError("");
    try { await labDownload(route + "/export/" + format, "research-session." + format, project, credential, controller.signal); }
    catch (failure) { if (!controller.signal.aborted) setError(failure.message); } finally { setBusy(false); }
  }
  if (!packet) return current.error ? <p role="alert" className="science-error">{current.error}</p> : <p role="status">Loading session…</p>;
  const context = output || packet.checkpoint;
  return <div className="session-stack">
    <section className="science-card session-stack">
      <div className="science-card-title"><h2>{packet.title}</h2><span className="session-status">{stateLabel[packet.status]}</span></div>
      {packet.error && <p className="science-error" role="alert">{packet.error}</p>}
      {pendingJob(packet) && <>
        <progress max={100} value={packet.progress} aria-label="Research session progress" />
        <div role="status">{packet.stage}</div>
        <button className="btn" disabled={busy} onClick={() => mutate("cancel")}><X size={16} aria-hidden="true" /> Pause research session</button>
      </>}
      {packet.canRetry && <>
        {packet.plan.budget.providerRequests > 0 && <label className="science-check">
          <input type="checkbox" checked={resume} onChange={event => allowResume(event.target.checked)} /> Confirm the saved public provider permissions
        </label>}
        <button className="btn" disabled={busy || !!packet.plan.budget.providerRequests && !resume} onClick={() =>
          mutate("resume", { approvePlan: packet.plan.id, authorizeExternal: resume })}>Resume from checkpoint</button>
      </>}
      {error && <p className="science-error" role="alert">{error}</p>}
      <div className="science-actions">
        {output && ["json", "md", "docx"].map(format => <button className="btn" key={format} disabled={busy}
          onClick={() => download(format)}><Download size={15} aria-hidden="true" /> {format === "md" ? "Markdown" : format.toUpperCase()}</button>)}
        {!pendingJob(packet) && (remove ? <>
          <button className="btn" disabled={busy} onClick={() => mutate("delete")}>Confirm delete session</button>
          <button className="btn" onClick={() => confirm(false)}>Keep session</button>
        </> : <button className="btn" onClick={() => confirm(true)}>Delete session</button>)}
      </div>
    </section>
    {output ? <ScienceTabs tabs={tabs} active={tab} label="Research results" onChange={setTab}>
      {tab === "report" && <Report output={output} inspect={setInspect} />}
      {tab === "evidence" && <EvidenceList rows={output.evidence} inspect={setInspect} />}
      {tab === "verification" && <Verification output={output} inspect={setInspect} pending={busy}
        review={(decision, note) => mutate("review", { decision, note, revision: packet.revision })} />}
      {tab === "usage" && <Usage plan={packet.plan} state={output.steps} usage={output.usage} search={output.search} approval={packet.approval} />}
    </ScienceTabs> : <Usage plan={packet.plan} state={context?.steps} usage={context?.usage} search={context?.search} approval={packet.approval} />}
    {inspect && <SourceInspector row={inspect} onClose={() => setInspect(null)} />}
  </div>;
}

export default function ScientificSessions({ project, session, initialReport }) {
  const navigate = useNavigate();
  const credential = sessionStorage.getItem(labSession()) || "";
  const path = project ? "/api/research-sessions/" + encodeURIComponent(project) : "";
  const request = useCallback((resource, options) => labRequest(resource, project, credential, options), [project, credential]);
  const context = useLabQuery(request, path && !session ? path + "/context" : "");
  const history = useLabQuery(request, path && !session ? path : "");
  return <div className="session-stack">
    <Link to={session ? sessionsPath : "/scientific-report"} className="science-back"><ArrowLeft size={16} aria-hidden="true" />
      {session ? "All research sessions" : "Scientific Report workspace"}</Link>
    <header className="science-heading"><div><h1>Research sessions</h1>
      <p>Plan a bounded research run, inspect the evidence, and save a report for review.</p></div></header>
    {!project ? <section className="science-card"><h2>Choose a research project</h2><Link className="btn" to="/projects">Research Projects <ArrowRight size={16} /></Link></section>
      : session ? <SessionDetail key={project + session} id={session} path={path} request={request} project={project} credential={credential} />
      : <div className="science-workspace-grid">
        <div className="session-stack">
          {context.error && <p className="science-error" role="alert">{context.error} {context.status === 401 && <Link to={labLocation(project)}>Open laboratory</Link>}</p>}
          {context.data ? <SessionForm key={project + initialReport} context={context.data} request={request} path={path}
            project={project} initialReport={initialReport} onRun={id => navigate(sessionPath(id))} />
            : !context.error && <p role="status">Loading project sources…</p>}
        </div>
        <section className="science-card science-jobs">
          <h2><Microscope size={19} aria-hidden="true" /> Session history</h2>
          {history.error && <p className="science-error" role="alert">{history.error}</p>}
          {history.data?.sessions.length === 0 && <p className="science-hint">Approved sessions for this project will appear here.</p>}
          <ul>{history.data?.sessions.map(item => <li key={item.id}><Link className="science-job-row" to={sessionPath(item.id)}>
            <span><strong>{item.title}</strong><small>{stateLabel[item.status]}{item.privateLabContext && " · Laboratory access"}</small></span>
            <FileText size={16} aria-hidden="true" />
          </Link></li>)}</ul>
        </section>
      </div>}
  </div>;
}
