import React, { useCallback, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { ArrowDownToLine, ArrowLeft, ArrowRight, Beaker, ClipboardList, FileText, FolderOpen, GitBranch,
  History, LockKeyhole, Plus, UserRound } from "lucide-react";
import { EntityResults, NeighborGraph, RelationshipList } from "./KnowledgeGraphExplorer.jsx";
import { LabCompare, LabRecord, LabRecordEditor } from "./LaboratoryRecord.jsx";
import { LabData, LabSource } from "./LaboratorySources.jsx";
import { labActions, labDate, labDownload, labLocation, labRequest, labRoute, labSession, labStatus,
  labWrite, useLabQuery } from "./laboratory-client.js";
import "./knowledge-graph.css";
import "./laboratory.css";

const tabs = [
  ["overview", "Overview"], ["experiment", "Experiments"], ["protocol", "Protocols"], ["formulation", "Formulations"],
  ["sample", "Samples"], ["plan", "Planning"], ["data", "Data & statistics"], ["graph", "Knowledge graph"],
  ["report", "Reports"], ["activity", "Activity"],
];
const workKinds = ["experiment", "protocol", "formulation", "sample", "plan", "milestone", "report"];
const graphKinds = {
  project: "Project", experiment: "Experiment", protocol: "Protocol", formulation: "Formulation", sample: "Sample",
  plan: "Research plan", milestone: "Milestone", report: "Report", observation: "Observation", paper: "Literature",
  document: "Document", dataset: "Dataset", measurement: "Measurement", statistic: "Statistic", compound: "Compound",
  figure: "Figure", claim: "Conclusion", trial: "Clinical trial", "graph-source": "Graph source",
};
const predicates = {
  "project-record": "Contains record", "related-record": "Links revision", "uses-protocol-version": "Pins reviewed protocol",
  "has-observation": "Records observation", "cites-source": "Cites source", "records-conclusion": "Records conclusion",
};

function AccessKey({ issued }) {
  const [copied, setCopied] = useState(false);
  const [show, setShow] = useState(false);
  const [error, setError] = useState("");
  const field = useRef(null);
  async function copy() {
    setError("");
    try {
      await navigator.clipboard.writeText(issued.key);
      setCopied(true);
    } catch {
      setShow(true);
      setError("Select and copy the access key.");
      requestAnimationFrame(() => field.current?.select());
    }
  }
  return <div className="lab-key lab-stack">
    <p>Save {issued.actor.label}’s access key securely. It is shown once and works with this browser workspace.</p>
    <label>New access key<input readOnly type={show ? "text" : "password"} value={issued.key} ref={field} autoComplete="off" /></label>
    <div className="lab-inline">
      <button type="button" className="btn" onClick={copy}>{copied ? "Copied access key" : "Copy access key"}</button>
      <button type="button" className="btn" onClick={() => setShow(!show)}>{show ? "Hide key" : "Show key"}</button>
    </div>
    {error && <small role="status">{error}</small>}
  </div>;
}

function Access({ initialized, boot, open, failure, blocked }) {
  const [label, setLabel] = useState("");
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    try {
      if (initialized) await open(key.trim());
      else await boot(label.trim());
    } finally { setBusy(false); }
  }
  return <section className="lab-panel lab-stack lab-access">
    <div className="lab-access-icon"><LockKeyhole aria-hidden="true" size={22} /></div>
    <h2>{initialized ? "Open your laboratory" : "Set up your laboratory"}</h2>
    <p>Activate a research identity to create records or review submitted work in this browser workspace.</p>
    <form className="lab-stack" onSubmit={submit}>
      {initialized ? <label>Laboratory access key<input required type="password" value={key} onChange={event => setKey(event.target.value)}
        autoComplete="off" pattern="[a-f0-9]{64}" maxLength={64} /></label>
        : <label>Display name<input value={label} onChange={event => setLabel(event.target.value)} required maxLength={100} autoComplete="name" /></label>}
      <button className="btn primary" disabled={busy || blocked}>{busy ? "Opening…" : initialized ? "Unlock laboratory" : "Create laboratory identity"}</button>
    </form>
    {failure && <p className="lab-error" role="alert">{failure}</p>}
  </section>;
}

function ManageAccess({ call, setKey }) {
  const [visible, setVisible] = useState(false);
  const [role, setRole] = useState("reviewer");
  const [label, setLabel] = useState("");
  const [issued, setIssued] = useState(null);
  const [pending, setPending] = useState(false);
  const [revoke, confirmRevoke] = useState("");
  const [revision, refresh] = useState(0);
  const [error, setError] = useState("");
  const { data, error: loadError } = useLabQuery(call, visible ? "/api/lab/identities" : "", revision);
  async function change(event) {
    event.preventDefault();
    setError("");
    setPending(true);
    try {
      setIssued(await labWrite(call, "/api/lab/identities", { label, role }));
      setLabel("");
      refresh(i => i + 1);
    } catch (failure) { setError(failure.message); } finally { setPending(false); }
  }
  async function revokeMember(id) {
    setPending(true);
    setError("");
    try {
      await call("/api/lab/identities/" + id, { method: "DELETE" });
      if (issued?.actor.id === id) setIssued(null);
      confirmRevoke("");
      refresh(i => i + 1);
    } catch (failure) { setError(failure.message); } finally { setPending(false); }
  }
  return <details className="lab-panel lab-expand" onToggle={event => setVisible(event.target.open)}>
    <summary><UserRound size={17} /> Manage researcher and reviewer access</summary>
    <p>Issue a separate reviewer key for independent review. Share keys privately with authorized workspace participants.</p>
    <form className="lab-stack" onSubmit={change}>
      <div className="lab-grid"><label>Member name<input required maxLength={100} value={label} onChange={event => setLabel(event.target.value)} /></label>
        <label>Role<select value={role} onChange={event => setRole(event.target.value)}>
          <option value="reviewer">Reviewer</option><option value="researcher">Researcher</option>
        </select></label></div>
      <button className="btn" disabled={pending || !label.trim()}>Issue access key</button>
    </form>
    {issued && <><AccessKey issued={issued} /><button className="btn" onClick={() => setIssued(null)}>Dismiss access key</button></>}
    {(error || loadError) && <p className="lab-error" role="alert">{error || loadError}</p>}
    {data?.members.map(member => <div className="lab-row lab-line" key={member.id}><div>
      <strong>{member.label}</strong><p>{member.role}{member.revoked_at ? " · Revoked" : ""}</p>
    </div>
      {member.role !== "owner" && !member.revoked_at && (revoke === member.id ? <div className="lab-inline">
        <button className="btn" disabled={pending} onClick={() => revokeMember(member.id)}>Confirm revoke</button>
        <button className="btn" disabled={pending} onClick={() => confirmRevoke("")}>Cancel</button>
      </div> : <button className="btn" disabled={pending} onClick={() => confirmRevoke(member.id)}>Revoke access</button>)}
    </div>)}
    <button className="btn" onClick={() => setKey("")}>Switch laboratory identity</button>
  </details>;
}

function Activity({ entries, project }) {
  return <section className="lab-panel lab-stack">
    <h2><History size={19} aria-hidden="true" /> Activity history</h2>
    {!entries.length && <p>New records, revisions and review decisions will appear here.</p>}
    {entries.map(row => <div className="lab-row lab-line" key={row.record_id + ":" + row.revision}><div>
      <strong>{row.title}</strong><p>{labActions[row.action]} · v{row.revision} · {labDate(row.created_at)}</p>
    </div><Link className="btn" to={labLocation(project, { record: row.record_id, revision: row.revision })}>Open revision</Link></div>)}
  </section>;
}

function RecordList({ data, project, view, search, setSearch }) {
  const scoped = data.records.filter(record => view === "overview" ? true : view === "plan"
    ? ["plan", "milestone"].includes(record.kind) : record.kind === view);
  const matches = scoped.filter(record => record.title.toLowerCase().includes(search.trim().toLowerCase()));
  return <section className="lab-panel lab-stack">
    <div className="lab-row"><h2>{view === "overview" ? "Recent records" : tabs.find(([id]) => id === view)?.[1]}</h2>
      {scoped.length > 0 && <label className="lab-list-filter">Find a record<input value={search} onChange={event => setSearch(event.target.value)} placeholder="Search by title" /></label>}
    </div>
    {!matches.length && <p>{search ? "No record titles match your search." : "No records in this section yet."}</p>}
    {matches.map(record => <div className="lab-row lab-line" key={record.id}>
      <div><strong>{record.title}</strong><p>{data.kinds[record.kind]} · v{record.revision} · {labStatus(record)}</p></div>
      <Link className="btn" to={labLocation(project, { record: record.id })}>Open <ArrowRight size={15} /></Link>
    </div>)}
  </section>;
}

function LabGraph({ call, path, project, credential }) {
  const [draft, setDraft] = useState("");
  const [filters, setFilters] = useState({ q: "", root: "", kind: "", predicate: "", depth: 1, page: 0 });
  const [edge, setEdge] = useState("");
  const [exporting, setExporting] = useState("");
  const [error, setError] = useState("");
  const query = new URLSearchParams(filters);
  const graph = useLabQuery(call, path + "/graph?" + query);
  const details = useLabQuery(call, edge && graph.data ? path + "/graph?" + new URLSearchParams({ edge, version: graph.data.version }) : "");
  const active = graph.data?.nodes.find(node => node.id === graph.data.root);
  function update(values) {
    setEdge("");
    setFilters(previous => ({ ...previous, ...values }));
  }
  async function exportFile(format) {
    setExporting(format);
    setError("");
    try {
      await labDownload(path + "/graph?" + new URLSearchParams({ format, version: graph.data.version }),
        "laboratory-graph." + format, project, credential);
    } catch (failure) { setError(failure.message); } finally { setExporting(""); }
  }
  return <section className="lab-panel lab-stack">
    <div className="lab-row"><div><h2><GitBranch size={19} aria-hidden="true" /> Laboratory knowledge graph</h2>
      <p>Explore private project relationships and reopen the exact revisions behind them.</p></div>
      <div className="lab-inline">{["json", "csv"].map(format => <button className="btn" key={format} disabled={!graph.data || !!exporting}
        onClick={() => exportFile(format)}><ArrowDownToLine size={15} /> {exporting === format ? "Exporting…" : "Export " + format.toUpperCase()}</button>)}</div></div>
    <form className="lab-row" onSubmit={event => { event.preventDefault(); update({ q: draft.trim(), root: "", page: 0 }); }}>
      <label className="lab-list-filter">Find an entity<input value={draft} maxLength={160} onChange={event => setDraft(event.target.value)} /></label>
      <button className="btn">Search graph</button>
    </form>
    <div className="lab-grid">
      <label>Entity type<select value={filters.kind} onChange={event => update({ kind: event.target.value, root: "", page: 0 })}>
        <option value="">All entities</option>{Object.entries(graphKinds).map(([value, text]) => <option value={value} key={value}>{text}</option>)}
      </select></label>
      <label>Relationship<select value={filters.predicate} onChange={event => update({ predicate: event.target.value })}>
        <option value="">All relationships</option>{Object.entries(predicates).map(([value, text]) => <option value={value} key={value}>{text}</option>)}
      </select></label>
      <label>Expansion depth<select value={filters.depth} onChange={event => update({ depth: event.target.value })}>
        <option value="1">One hop</option><option value="2">Two hops</option><option value="3">Three hops</option>
      </select></label>
    </div>
    {(error || graph.error || details.error) && <p className="lab-error" role="alert">{error || graph.error || details.error}</p>}
    {!graph.data && !graph.error && <p role="status">Building project connections…</p>}
    {graph.data && <>
      <NeighborGraph data={graph.data} labels={graphKinds} onEntity={root => update({ root })} />
      {graph.data.omitted > 0 && <p>{graph.data.omitted} connections exceed this graph’s coverage limit. The full records remain in the notebook.</p>}
      {active?.attributes.href?.startsWith("/") && <Link className="btn" to={active.attributes.href}>Open {active.label}</Link>}
      {active?.attributes.href?.startsWith("https://") && <a className="btn" href={active.attributes.href} target="_blank" rel="noreferrer">Open source</a>}
      <div className="lab-grid lab-graph-results">
        <EntityResults data={graph.data} labels={graphKinds} root={graph.data.root} onSelect={root => update({ root })} onPage={page => update({ page })} />
        <RelationshipList data={graph.data} labels={predicates} onEdge={setEdge} />
      </div>
    </>}
    {details.data && <section className="lab-panel lab-stack">
      <div className="lab-row"><h3>Relationship evidence</h3><button className="btn" onClick={() => setEdge("")}>Close evidence</button></div>
      {details.data.evidence.map(item => <div className="lab-stack" key={item.id}>
        <Link className="lab-evidence-link" to={item.source.href + (item.source.observationId ? "#observation-" + item.source.observationId : "")}>
          {item.source.title} · Revision {item.source.location.revision}</Link>
        <small>Record review: {item.context.reviewDecision} · {item.category} · SHA-256 {item.source.location.sha256.slice(0, 14)}</small>
        {item.source.attachment && <LabSource source={item.source.attachment} />}
      </div>)}
    </section>}
  </section>;
}

function LabProject({ project, credential, identity, issued, setIssued, signOut }) {
  const [params] = useSearchParams();
  const [revision, setRevision] = useState(0);
  const [search, setSearch] = useState("");
  const path = labRoute(project.id);
  const call = useCallback((url, options) => labRequest(url, project.id, credential, options), [project.id, credential]);
  const selected = /^[a-f0-9]{32}$/.test(params.get("record") || "") ? params.get("record") : "";
  const requested = /^[1-9][0-9]?$/.test(params.get("revision") || "") ? params.get("revision") : "";
  const { data, error, status } = useLabQuery(call, path, revision);
  const current = useLabQuery(call, selected ? path + "/records/" + selected + (requested ? "/revisions/" + requested : "") : "", revision);
  const [, setParams] = useSearchParams();
  const maybe = params.get("view") || "overview";
  const active = tabs.some(([id]) => id === maybe) ? maybe : maybe === "milestone" ? "plan" : "overview";
  const create = workKinds.includes(params.get("create")) ? params.get("create") : "";
  const refresh = () => setRevision(count => count + 1);
  function goto(options) {
    setParams({ lab: "1", project: project.id, ...options });
  }
  function open(id) {
    goto({ record: id });
    refresh();
  }
  if (error) return <div className="lab-panel lab-stack"><p role="alert" className="lab-error">{error}</p>
    <button className="btn" onClick={status === 401 ? signOut : refresh}>{status === 401 ? "Enter an access key" : "Retry"}</button></div>;
  if (!data) return <p role="status">Opening project records…</p>;
  const actor = identity.actor;
  const writer = actor.role !== "reviewer";
  return <div className="lab-stack">
    {issued && <div className="lab-panel lab-stack"><AccessKey issued={issued} /><button className="btn" onClick={() => setIssued(null)}>Dismiss access key</button></div>}
    <div className="lab-row lab-identity">
      <span><UserRound size={16} aria-hidden="true" /> {actor.label} · {actor.role}</span>
      <button className="btn" onClick={signOut}>Switch identity</button>
    </div>
    <nav className="lab-tabs" aria-label="Laboratory sections">{tabs.map(([id, label]) => <Link key={id}
      aria-current={!selected && active === id ? "page" : undefined} to={labLocation(project.id, { view: id })}
      onClick={() => setSearch("")}>{label}</Link>)}</nav>
    {create && writer ? <LabRecordEditor key={create} kind={create} projectData={data} path={path} call={call} open={open}
      onClose={() => goto({ view: active })} />
      : selected ? current.error ? <p className="lab-error" role="alert">{current.error}</p> : current.data
        ? <LabRecord key={selected + ":" + current.data.version.revision} packet={current.data} project={project.id} path={path}
          call={call} projectData={data} credential={credential} refresh={revision} onSaved={open} />
        : <p role="status">Opening record…</p>
      : active === "activity" ? <Activity entries={data.activity} project={project.id} />
      : active === "data" ? <LabData project={project.id} jobs={data.jobs} refresh={refresh} writer={writer} />
      : active === "graph" ? <LabGraph project={project.id} path={path} call={call} credential={credential} />
      : <div className="lab-stack">
        {active === "overview" && <section className="lab-panel lab-stack">
          <div className="lab-row"><div><h2>Project objective</h2>
            <p>{data.project.objective || "Add a research objective or gap in a research plan."}</p></div>
            <Link className="btn" to="/projects"><FolderOpen size={16} /> Project library</Link></div>
          <div className="lab-counts">
            {["draft", "in_progress", "under_review", "completed"].map(status => <div key={status}>
              <strong>{data.records.filter(record => record.status === status).length}</strong><span>{labStatus({ status })}</span></div>)}
          </div>
          {writer && <div className="lab-inline">
            <Link className="btn primary" to={labLocation(project.id, { create: "experiment" })}><Plus size={16} /> New experiment</Link>
            <Link className="btn" to={labLocation(project.id, { create: "protocol" })}><ClipboardList size={16} /> New protocol</Link>
            <Link className="btn" to={labLocation(project.id, { create: "report" })}><FileText size={16} /> New report</Link>
          </div>}
        </section>}
        {active === "overview" && actor.role === "owner" && <ManageAccess call={call} setKey={signOut} />}
        {active !== "overview" && writer && <div className="lab-inline">
          <Link className="btn primary" to={labLocation(project.id, { view: active, create: active })}><Plus size={17} /> New {data.kinds[active].toLowerCase()}</Link>
          {active === "plan" && <Link className="btn" to={labLocation(project.id, { view: active, create: "milestone" })}><Plus size={16} /> New milestone</Link>}
        </div>}
        {active === "formulation" && <LabCompare call={call} path={path} records={data.records} />}
        <RecordList data={data} project={project.id} view={active} search={search} setSearch={setSearch} />
      </div>}
  </div>;
}

export default function LaboratoryWorkspace({ project }) {
  const [key, setKey] = useState(() => sessionStorage.getItem(labSession()) || "");
  const [issued, setIssued] = useState(null);
  const [error, setError] = useState("");
  const identityCall = useCallback((path, options) => labRequest(path, "", key, options), [key]);
  const identity = useLabQuery(identityCall, "/api/lab/identity");
  function saveKey(value) {
    if (value) sessionStorage.setItem(labSession(), value);
    else sessionStorage.removeItem(labSession());
    setKey(value);
  }
  function signOut() {
    setIssued(null);
    setError("");
    saveKey("");
  }
  async function open(value) {
    setError("");
    try {
      const result = await labRequest("/api/lab/identity", "", value);
      if (!result.actor) throw Error("Enter a key issued for this workspace.");
      saveKey(value);
    } catch (failure) { setError(failure.message); }
  }
  async function bootstrap(label) {
    setError("");
    try {
      const result = await labWrite(identityCall, "/api/lab/identity/bootstrap", { label });
      saveKey(result.key);
      setIssued(result);
    } catch (failure) { setError(failure.message); }
  }
  return <section className="page lab-workspace">
    <div className="lab-top">
      <Link className="lab-back" to="/projects"><ArrowLeft size={16} /> Research Projects</Link>
      <div className="lab-row"><div><h1><Beaker size={29} aria-hidden="true" /> Project laboratory</h1><p>{project.title}</p></div></div>
    </div>
    {identity.data?.actor ? <LabProject key={project.id + ":" + identity.data.actor.id} project={project} identity={identity.data} credential={key}
      issued={issued} setIssued={setIssued} signOut={signOut} />
      : identity.data || identity.error ? <Access initialized={key || identity.data?.initialized} boot={bootstrap} open={open}
        failure={error || identity.error} blocked={identity.status === 503} />
        : <p role="status">Opening laboratory access…</p>}
  </section>;
}
