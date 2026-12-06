import { getWorkspaceToken } from "./workspace-scope.js";
import React, { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { ArrowRight, Download, FileText, GitBranch, RefreshCw } from "lucide-react";
import { Modal } from "./App.jsx";
import { api, download } from "./lib.js";
import { jobPath, pendingJob, pendingJobs, scientificPath, useScienceQuery } from "./scientific-client.js";
import { EntityResults, ExplorerFilters, NeighborGraph, RelationshipList } from "./KnowledgeGraphExplorer.jsx";
import { GraphInspectors, GraphSource } from "./KnowledgeGraphEvidence.jsx";
import { graphFilters, previewDate, relations } from "./knowledge-graph-options.js";
import "./knowledge-graph.css";

const post = (path, projectId, value, signal) => api(path, { projectId, method: "POST", body: JSON.stringify(value), signal });

function GraphPaths({ paths, inspect }) {
  return <ol className="kg-items">{paths.map((path, index) => <li key={path.edges.join("-")} className="kg-path">
    <strong>{path.inferred ? "Exploratory path · " + path.steps.length + " hops" : "Direct evidence · " + (index + 1)}</strong>
    <ul className="kg-items">{path.steps.map(step => <li key={step.edge}>
      <p className="kg-edge-title">{step.subject.label} <ArrowRight size={13} aria-hidden="true" /> {step.object.label}</p>
      <small className="science-hint">{relations[step.predicate]}</small>
      {step.evidence.map(proof => <GraphSource key={proof.id} source={proof.source} inspect={inspect} />)}
    </li>)}</ul>
  </li>)}</ol>;
}

function GraphResearch({ version, projectId, root, depth, predicate, inspect }) {
  const [query, setQuery] = useState("");
  const [useEntity, setUseEntity] = useState(true);
  const [memory, setMemory] = useState(false);
  const [result, setResult] = useState(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const operation = useRef(null);
  useEffect(() => () => operation.current?.abort(), []);
  async function run(event) {
    event.preventDefault();
    setPending(true);
    setError("");
    const controller = new AbortController();
    operation.current = controller;
    try {
      setResult(await post(version + "/research", projectId, { q: query, root: useEntity ? root?.id || "" : "",
        depth, predicate, includeMemory: memory }, controller.signal));
    } catch (reason) {
      if (!controller.signal.aborted) setError(reason.message);
    } finally {
      setPending(false);
      operation.current = null;
    }
  }
  return <section className="science-card kg-card">
    <h2><FileText size={17} aria-hidden="true" /> Graph-assisted research</h2>
    <form className="science-form" onSubmit={run}>
      <label className="field-label">Research question<input value={query} maxLength={220}
        onChange={event => { setQuery(event.target.value); if (!query) setUseEntity(false); }}
        placeholder="Compare two formulations or trace a related compound" /></label>
      {root && <label className="science-check"><input type="checkbox" checked={useEntity} onChange={event => setUseEntity(event.target.checked)} />
        Start from {root.label}
      </label>}
      <label className="science-check"><input type="checkbox" checked={memory} onChange={event => setMemory(event.target.checked)} />
        Include reviewed snapshots shared within this workspace
      </label>
      <div className="science-actions">
        <button className="btn" disabled={pending || !query.trim() && !(root && useEntity)}>{pending ? "Finding evidence…" : "Find research evidence"}</button>
        {pending && <button type="button" className="btn" onClick={() => operation.current?.abort()}>Cancel retrieval</button>}
      </div>
    </form>
    {error && <p className="science-error" role="alert">{error}</p>}
    {result && <div className="kg-research-results">
      <div><h3>Graph evidence</h3>
        <p className="science-hint">A multi-hop path connects source records for exploration. Each step needs its own evidence.</p>
        {result.paths.length ? <GraphPaths paths={result.paths} inspect={inspect} />
          : <p className="science-hint">No eligible relationships matched this query in the selected graph.</p>}
      </div>
      <div><h3>Linked literature</h3><p className="science-hint">{result.rankMethod}</p>
        {result.literature.length ? <ol className="kg-items">{result.literature.map(item => <li className="kg-path" key={item.source.sourceId}>
          {item.previousSemanticRank && <small className="science-hint">Previous semantic search rank {item.previousSemanticRank}</small>}
          <GraphSource source={item.source} inspect={inspect} />
        </li>)}</ol> : <p className="science-hint">No ranked literature matched the supplied question.</p>}
      </div>
      {!!result.formulations?.length && <div><h3>Formulation comparison</h3>
        <div className="science-table-wrap"><table className="science-table">
          <thead><tr><th>Formulation</th><th>Reviewed excipient records</th></tr></thead>
          <tbody>{result.formulations.map(row => <tr key={row.entity.id}><th scope="row">{row.entity.label}</th>
            <td>{row.excipients.length ? row.excipients.map(item => <div className="kg-path" key={item.edge}>
              <strong>{item.object.label}</strong>
              {item.evidence.map(proof => <GraphSource key={proof.id} source={proof.source} inspect={inspect} />)}
            </div>) : "No eligible excipient relationships in this version"}</td></tr>)}</tbody>
        </table></div>
      </div>}
      {!!result.gaps.length && <details className="science-collapse"><summary>Potential evidence gaps</summary>
        {result.gaps.map(gap => <div className="kg-path" key={gap.entity.id + gap.reason}><strong>{gap.entity.label}</strong><p>{gap.reason}</p>
          {gap.evidence.map(item => <GraphSource source={item.source} key={item.id} inspect={inspect} />)}</div>)}
      </details>}
      {!!result.memory.length && <details className="science-collapse" open><summary>Reviewed workspace memory</summary>
        {result.memory.map((entry, index) => <div className="kg-path" key={entry.versionId + index}>
          <Link className="science-original" to={scientificPath(entry.reportId, "knowledge-graph") + "&version=" + entry.versionId}>
            {entry.snapshot}
          </Link><GraphPaths paths={entry.paths} inspect={inspect} />
        </div>)}
      </details>}
    </div>}
  </section>;
}

function GraphSnapshots({ version, projectId, filters, root, snapshotId, selectSnapshot, refresh, onSaved }) {
  const [label, setLabel] = useState("");
  const [shared, setShared] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [removeId, setRemoveId] = useState("");
  const { data, error: listError } = useScienceQuery(version + "/snapshots", projectId, refresh);
  async function save(event) {
    event.preventDefault();
    setError("");
    setPending(true);
    const { page, ...selection } = filters;
    try {
      await post(version + "/snapshots", projectId, { ...selection, root, label, shared });
      setLabel("");
      setShared(false);
      onSaved();
    } catch (failure) {
      setError(failure.message);
    } finally {
      setPending(false);
    }
  }
  async function remove() {
    setError("");
    setPending(true);
    try {
      await api(version + "/snapshots/" + removeId, { projectId, method: "DELETE" });
      if (snapshotId === removeId) selectSnapshot("");
      setRemoveId("");
      onSaved();
    } catch (failure) {
      setError(failure.message);
    } finally {
      setPending(false);
    }
  }
  return <details className="science-card kg-card kg-snapshot">
    <summary>Graph snapshots{data?.snapshots.length ? " (" + data.snapshots.length + ")" : ""}</summary>
    {root && !snapshotId && <form className="science-form" onSubmit={save}>
      <label className="field-label">Snapshot name<input value={label} maxLength={100} onChange={event => setLabel(event.target.value)} required /></label>
      {projectId && <label className="science-check"><input type="checkbox" checked={shared} onChange={event => setShared(event.target.checked)} />
        Make verified, unopposed relationships available to my other projects
      </label>}
      <button className="btn" disabled={!label.trim() || pending}>Save snapshot</button>
    </form>}
    {!!data?.snapshots.length && <div className="kg-snapshot-pick">
      <label className="field-label">Open a snapshot<select value={snapshotId} onChange={event => selectSnapshot(event.target.value)}>
        <option value="">Current view</option>{data.snapshots.map(item => <option key={item.id} value={item.id}>
          {item.label}{item.shared ? " · Shared in workspace" : ""}</option>)}
      </select></label>
      {snapshotId && <button className="btn" onClick={() => setRemoveId(snapshotId)}>Remove snapshot</button>}
    </div>}
    {(error || listError) && <p className="science-error" role="alert">{error || listError}</p>}
    {removeId && <Modal title="Remove this snapshot?" onClose={() => setRemoveId("")}>
      <div className="modal-body science-form">
        <p>Remove the saved selection and revoke its workspace research access.</p>
        {error && <p className="science-error" role="alert">{error}</p>}
        <div className="science-actions"><button className="btn" onClick={() => setRemoveId("")}>Cancel</button>
          <button className="btn primary" disabled={pending} onClick={remove}>Remove snapshot</button></div>
      </div>
    </Modal>}
  </details>;
}

function GraphVersion({ path, projectId, inspect, initialEntity = "", initialSnapshot = "", initialEdge = "" }) {
  const [filters, setFilters] = useState(() => ({ ...graphFilters, root: initialEntity }));
  const [draft, setDraft] = useState("");
  const [entityId, setEntity] = useState(initialEntity);
  const [edgeId, setEdge] = useState(initialEdge);
  const [revision, setRevision] = useState(0);
  const [snapshotId, selectSnapshot] = useState(initialSnapshot);
  const [exporting, setExporting] = useState("");
  const [error, setError] = useState("");
  const query = new URLSearchParams(Object.entries(filters).filter(([, value]) => value !== ""));
  const normal = useScienceQuery(snapshotId ? "" : path + "?" + query, projectId, revision);
  const snapshot = useScienceQuery(snapshotId ? path + "/snapshots/" + snapshotId : "", projectId, revision);
  const visible = snapshotId ? snapshot : normal;
  const view = visible.data;
  const root = view?.nodes.find(node => node.id === view.root);
  const refresh = () => setRevision(value => value + 1);
  function update(values) {
    setFilters(previous => ({ ...previous, ...values }));
    setEdge("");
  }
  function openEntity(id) {
    selectSnapshot("");
    update({ root: id });
    setEntity(id);
  }
  async function exportFile(format) {
    setError("");
    setExporting(format);
    try {
      const filters = new URLSearchParams({ format, ...(snapshotId && { snapshot: snapshotId }) });
      const response = await fetch(path + "/export?" + filters, { headers: {
        "X-Workspace-Token": getWorkspaceToken() || "", "X-Research-Project": projectId,
      } });
      if (!response.ok) throw Error((await response.json().catch(() => ({}))).error || "Could not export this graph.");
      download("scrapetx-knowledge-graph." + format, await response.blob(), response.headers.get("content-type"));
    } catch (failure) {
      setError(failure.message);
    } finally {
      setExporting("");
    }
  }
  return <>
    <div className="kg-utilities">
      <div className="science-actions">
        <button className="btn" disabled={!!exporting} onClick={() => exportFile("json")}><Download size={15} aria-hidden="true" />Export graph JSON</button>
        <button className="btn" disabled={!!exporting} onClick={() => exportFile("csv")}><Download size={15} aria-hidden="true" />Export edges CSV</button>
      </div>
      {(error || visible.error) && <p className="science-error" role="alert">{error || visible.error}</p>}
    </div>
    <section className="science-card kg-card">
      {snapshotId ? <div className="science-card-title"><h2>{view?.label || "Saved snapshot"}</h2>
        <button className="btn" onClick={() => selectSnapshot("")}>Return to current view</button></div>
        : <ExplorerFilters filters={filters} draft={draft} setDraft={setDraft} update={update} />}
      {!view && !visible.error && <p className="science-hint" role="status">Loading graph…</p>}
      {view && <div className={snapshotId ? "kg-saved-view" : "kg-explorer"}>
        {!snapshotId && <EntityResults data={view} root={view.root} onSelect={openEntity} onPage={page => update({ page })} />}
        <div className="kg-connections"><NeighborGraph data={view} onEntity={openEntity} />
          <RelationshipList data={view} onEdge={setEdge} /></div>
      </div>}
    </section>
    <GraphInspectors version={path} projectId={projectId} revision={revision} entityId={entityId} edgeId={edgeId}
      closeEntity={() => setEntity("")} closeEdge={() => setEdge("")} inspect={inspect} onSaved={refresh} />
    <GraphSnapshots version={path} projectId={projectId} filters={filters} root={view?.root}
      snapshotId={snapshotId} selectSnapshot={selectSnapshot} refresh={revision} onSaved={refresh} />
    <GraphResearch version={path} projectId={projectId} root={root} depth={filters.depth} predicate={filters.predicate} inspect={inspect} />
  </>;
}

export default function KnowledgeGraph({ report, inspect }) {
  const route = "/api/scientific/knowledge-graph/" + report.id;
  const [params, setParams] = useSearchParams();
  const [revision, setRevision] = useState(0);
  const [versionId, setVersion] = useState(params.get("version") || "");
  const [share, setShare] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [remove, confirmRemove] = useState(false);
  const { data, error: loadingError } = useScienceQuery(route, report.projectId, revision, pendingJobs);
  const version = data?.versions.find(item => item.id === versionId) || data?.versions[0];
  const active = data?.jobs.find(pendingJob) || data?.jobs[0];
  async function change(action) {
    setError("");
    setBusy(true);
    try {
      if (action === "build") {
        const job = await post(route + "/versions", report.projectId, { aiMode: share ? "text" : "off", shareWithAi: share });
        setVersion(job.id);
        setShare(false);
      } else if (action === "remove") {
        await api(route + "/versions/" + version.id, { projectId: report.projectId, method: "DELETE" });
        setVersion("");
        setParams({ job: report.id, tab: "knowledge-graph" });
        confirmRemove(false);
      } else {
        await post(jobPath(active.id) + "/" + action, report.projectId, { shareWithAi: share });
        setShare(false);
      }
      setRevision(value => value + 1);
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }
  return <div className="kg-workspace">
    <section className="science-card kg-card">
      <div className="science-card-title">
        <h2><GitBranch size={18} aria-hidden="true" /> Knowledge Graph</h2>
        <div className="science-actions">
          <button className="btn" onClick={() => setRevision(value => value + 1)} aria-label="Refresh graph versions"><RefreshCw size={16} aria-hidden="true" /></button>
          <button className="btn primary" onClick={() => change("build")} disabled={busy || pendingJob(active)}>
            {version ? "Build graph from current sources" : "Build knowledge graph"}
          </button>
        </div>
      </div>
      {!version && <p className="science-hint">Build from this report’s sources, molecular records, and saved analyses.</p>}
      <details className="science-collapse">
        <summary>Extraction options</summary>
        <label className="science-check kg-consent"><input type="checkbox" checked={share} onChange={event => setShare(event.target.checked)} />
          Share up to six short excerpts with ScrapeTx AI to look for relationships to review
        </label>
      </details>
      {active && <div className="kg-status">
        <p role="status">{active.stage}{pendingJob(active) ? " · " + active.progress + "%" : ""}</p>
        {active.error && <p className="science-error" role="alert">{active.error}</p>}
        {pendingJob(active) && <button className="btn" onClick={() => change("cancel")} disabled={busy}>Cancel build</button>}
        {active.canRetry && <button className="btn" onClick={() => change("retry")} disabled={busy}>Retry build</button>}
      </div>}
      {version && <>
        <div className="kg-snapshot-pick">
          <label className="field-label">Graph version<select value={version.id} onChange={event => {
            setVersion(event.target.value);
            setParams({ job: report.id, tab: "knowledge-graph", version: event.target.value });
          }}>
            {data.versions.map(item => <option value={item.id} key={item.id}>{previewDate(item.created_at)} · {item.meta.entities} entities</option>)}
          </select></label>
          <button className="btn" onClick={() => confirmRemove(true)}>Remove version</button>
        </div>
        <p className="science-hint">{version.meta.entities} entities · {version.meta.relationships} relationships · {version.meta.evidence} evidence records</p>
        {(version.meta.omitted > 0 || version.meta.warnings.length > 0) && <details className="science-collapse">
          <summary>Build coverage</summary>
          {version.meta.omitted > 0 && <p>{version.meta.omitted} candidates were outside validation or size limits.</p>}
          <ul className="science-list">{version.meta.warnings.map(note => <li key={note}>{note}</li>)}</ul>
        </details>}
      </>}
      {(error || loadingError) && <p className="science-error" role="alert">{error || loadingError}</p>}
      {data && params.get("version") && !data.versions.some(item => item.id === params.get("version")) &&
        <p className="science-hint" role="status">The requested graph version is unavailable.</p>}
    </section>
    {version && <GraphVersion key={version.id} path={route + "/versions/" + version.id} projectId={report.projectId} inspect={inspect}
      initialEntity={/^[a-f0-9]{64}$/.test(params.get("entity") || "") ? params.get("entity") : ""}
      initialEdge={/^[a-f0-9]{64}$/.test(params.get("edge") || "") && versionId === version.id ? params.get("edge") : ""}
      initialSnapshot={/^[a-f0-9]{64}$/.test(params.get("snapshot") || "") ? params.get("snapshot") : ""} />}
    {remove && <Modal title="Remove this graph version?" onClose={() => confirmRemove(false)}>
      <div className="modal-body science-form">
        <p>Remove the graph records, reviews, and snapshots for this version.</p>
        {error && <p className="science-error" role="alert">{error}</p>}
        <div className="science-actions"><button className="btn" onClick={() => confirmRemove(false)}>Cancel</button>
          <button className="btn primary" disabled={busy} onClick={() => change("remove")}>Remove version</button></div>
      </div>
    </Modal>}
  </div>;
}
