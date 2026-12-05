import React, { useState } from "react";
import { Link } from "react-router-dom";
import { ArrowUpRight, Download, FileText, Link2, Upload } from "lucide-react";
import { download } from "./lib.js";
import { pendingJob, scienceFile, scientificPath, submitScientificFiles } from "./scientific-client.js";
import { sourceLabels, useLabQuery } from "./laboratory-client.js";

const parents = { file: "document", measurement: "document", digitized: "figure", graph: "report",
  dataset: "report", analysis: "report", snapshot: "graph", entity: "graph" };

function reset(set, next) {
  set({ kind: next, parentId: "", reportId: "", choice: "", url: "", label: "" });
}

export function LabSource({ source }) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const location = source.details?.evidence?.location || source.details?.source?.location || source.details;
  const digest = location?.sha256 || source.details?.digest || source.details?.recordDigest || source.details?.source?.sha256;
  const suffix = [sourceLabels[source.kind], source.dataKind?.replaceAll("-", " "),
    location?.page ? "Page " + location.page : "", location?.line ? "Line " + location.line : ""].filter(Boolean);
  async function original() {
    setBusy(true);
    setError("");
    try {
      const blob = await scienceFile(source.parentId, source.id);
      download(source.details.name, blob, blob.type);
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }
  return <div className="lab-source">
    <FileText size={17} aria-hidden="true" />
    <div><strong>{source.label}</strong><small>{suffix.join(" · ")}</small>
      {digest && <small title={digest}>SHA-256 {digest.slice(0, 14)}</small>}
      {error && <small role="alert">{error}</small>}
    </div>
    <div className="lab-inline">
      {source.kind === "file" && <button type="button" className="btn" disabled={busy} onClick={original}><Download size={15} /> Original</button>}
      {source.href?.startsWith("/") ? <Link className="btn" to={source.href}>Open source <ArrowUpRight size={14} /></Link>
        : source.href && <a className="btn" href={source.href} target="_blank" rel="noreferrer">Open source <ArrowUpRight size={14} /></a>}
      {source.details?.originalSource && <a className="btn" href={source.details.originalSource} target="_blank" rel="noreferrer">Publication <ArrowUpRight size={14} /></a>}
    </div>
  </div>;
}

export function LabSourcePicker({ call, path, jobs, sources, onAdd, onRemove }) {
  const [pick, setPick] = useState({ kind: "", parentId: "", reportId: "", choice: "", url: "", label: "" });
  const { kind, parentId, reportId, choice } = pick;
  const parent = parents[kind];
  const graphParent = parent === "graph";
  const graphs = useLabQuery(call, graphParent && reportId ? path + "/sources/graph?parent=" + reportId : "");
  const options = useLabQuery(call, kind && kind !== "reference" && (!parent || parentId)
    ? path + "/sources/" + kind + (parentId ? "?parent=" + parentId : "") : "");
  const available = (options.data?.sources || []).filter(item => !sources.some(source =>
    source.kind === item.kind && source.id === item.id && source.parentId === item.parentId));
  const update = patch => setPick(previous => ({ ...previous, ...patch }));
  function add() {
    if (kind === "reference") {
      onAdd({ kind, label: pick.label.trim(), url: pick.url.trim() });
    } else {
      const item = available.find(item => item.id === choice);
      if (!item) return;
      onAdd(item);
    }
    setPick(previous => ({ ...previous, choice: "", url: "", label: "" }));
  }
  return <div className="lab-editor-section">
    <h3>Sources and attachments</h3>
    {sources.length > 0 && <ul className="lab-chips">{sources.map(source => <li key={source.key || [source.kind, source.id, source.parentId, source.url].join(":")}>
      {source.label} <button type="button" className="btn" onClick={() => onRemove(source)} aria-label={"Remove " + source.label}>Remove</button>
    </li>)}</ul>}
    <label>Source type<select value={kind} onChange={event => reset(setPick, event.target.value)}>
      <option value="">Choose a source type</option>
      {Object.entries(sourceLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
    </select></label>
    {kind === "reference" && <div className="lab-grid">
      <label>Source label<input maxLength={160} value={pick.label} onChange={event => update({ label: event.target.value })} /></label>
      <label>HTTPS URL<input type="url" value={pick.url} onChange={event => update({ url: event.target.value })} /></label>
    </div>}
    {graphParent && <label>Scientific report<select value={reportId} onChange={event => update({ reportId: event.target.value, parentId: "", choice: "" })}>
      <option value="">Choose a report</option>{jobs.filter(job => job.kind === "report" && job.status === "completed").map(job =>
        <option value={job.id} key={job.id}>{job.title}</option>)}</select></label>}
    {parent && <label>{sourceLabels[parent]}<select value={parentId} onChange={event => update({ parentId: event.target.value, choice: "" })}>
      <option value="">Choose a {sourceLabels[parent].toLowerCase()}</option>
      {(graphParent ? graphs.data?.sources || [] : jobs.filter(job => job.kind === parent && job.status === "completed")).map(item =>
        <option key={item.id} value={item.id}>{item.label || item.title}</option>)}
    </select></label>}
    {kind && kind !== "reference" && (!parent || parentId) && <label>Source record
      <select value={choice} onChange={event => update({ choice: event.target.value })}>
        <option value="">{options.data ? available.length ? "Choose a source" : "No matching sources" : "Loading sources…"}</option>
        {available.map(item => <option key={item.id} value={item.id}>{item.label}</option>)}
      </select>
    </label>}
    {(options.error || graphs.error) && <p className="lab-error" role="alert">{options.error || graphs.error}</p>}
    {kind && <button type="button" className="btn" disabled={sources.length >= 24 || (kind === "reference" ? !pick.label.trim() || !pick.url.startsWith("https://") : !choice)} onClick={add}>
      <Link2 size={15} /> Link source
    </button>}
  </div>;
}

export function LabData({ project, jobs, refresh, writer }) {
  const [files, setFiles] = useState([]);
  const [authorized, setAuthorized] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(event) {
    event.preventDefault();
    if (!authorized) return;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const job = await submitScientificFiles(files, project);
      setMessage(job.reused ? "Opened the existing source job." : "Source job queued.");
      setFiles([]);
      setAuthorized(false);
      refresh();
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }
  return <section className="lab-stack">
    <div className="lab-panel lab-stack">
      <div className="lab-row"><div><h2>Project data</h2><p>Upload authorized originals or reuse the project’s existing scientific reports, datasets and molecular records.</p></div>
        <Link className="btn" to="/scientific-report">Scientific Report <ArrowUpRight size={15} /></Link>
      </div>
      {writer && <form className="lab-stack" onSubmit={submit}>
        <label>Source files<input type="file" accept=".pdf,.csv,.tsv,.png,.jpg,.jpeg,.xml,.jats" multiple onChange={event => setFiles(Array.from(event.target.files))} /></label>
        <label className="lab-check"><input type="checkbox" checked={authorized} onChange={event => setAuthorized(event.target.checked)} /> I have permission to process these sources in this project.</label>
        <button className="btn primary" disabled={!files.length || !authorized || busy}><Upload size={16} /> {busy ? "Uploading…" : "Process source files"}</button>
      </form>}
      {error && <p className="lab-error" role="alert">{error}</p>}
      {message && <p role="status">{message}</p>}
    </div>
    <div className="lab-panel lab-stack">
      <div className="lab-row"><h2>Scientific records and jobs</h2><button className="btn" onClick={refresh}>Refresh jobs</button></div>
      {jobs.length === 0 && <p>No scientific records are linked to this project yet.</p>}
      {jobs.map(job => <div className="lab-row lab-line" key={job.id}>
        <div><strong>{job.title}</strong><p>{job.kind} · {pendingJob(job) ? job.stage + " · " + job.progress + "%" : job.status}</p></div>
        <div className="lab-inline">
          {job.kind === "report" && job.status === "completed" && <Link className="btn" to={scientificPath(job.id, "statistics")}>Statistics</Link>}
          <Link className="btn" to={scientificPath(job.id)}>{pendingJob(job) ? "Progress and cancellation" : "Open"}</Link>
        </div>
      </div>)}
    </div>
  </section>;
}
