import React, { useState } from "react";
import { Link } from "react-router-dom";
import { ArrowRight, ClipboardCheck, ListChecks } from "lucide-react";
import { labLocation, labWrite, useLabQuery } from "./laboratory-client.js";
import { SCIENCE_STUDY_DESIGNS } from "../shared/scientific-data.js";

export const stepNames = {
  documents: "Read extracted documents", literature: "Discover public records", screening: "Read screening decisions",
  chemistry: "Read validated chemical identity", figure: "Inspect figure evidence", statistics: "Read computed statistics",
  calculate: "Calculate descriptive statistics", graph: "Retrieve graph evidence", laboratory: "Read approved lab observations",
  retrieve: "Rank evidence", semantic: "Rank public evidence with embeddings", rerank: "Prioritize public sources",
  verify: "Verify evidence and review limitations", report: "Assemble the research report",
};

export function PlanSteps({ plan, state }) {
  const labels = { running: "In progress", complete: "Complete", limited: "Limited", failed: "Needs attention" };
  return <ol className="session-steps">{plan.steps.map(step => <li key={step.id}>
    <div><strong>{stepNames[step.tool]}</strong><small>{step.external ? "Public provider" : "Project-local"}
      {step.dependsOn.length > 0 && " · Follows " + step.dependsOn.map(id => stepNames[id]).join(", ")}</small></div>
    {state && <span className="session-status">{labels[state[step.id]?.status] || "Waiting"}</span>}
  </li>)}</ol>;
}

function Select({ label, value, onChange, choices, blank }) {
  return <label className="field-label">{label}<select value={value} onChange={event => onChange(event.target.value)}>
    <option value="">{blank || "None"}</option>
    {choices.map(item => <option key={item.id} value={item.id}>{item.title}</option>)}
  </select></label>;
}

function SourceOptions({ request, path, project, context, value, update }) {
  const report = useLabQuery(request, value.reportId ? path + "/context/" + value.reportId : "");
  const catalog = report.data;
  const selected = kind => value.artifacts.find(item => item.kind === kind)?.id || "";
  const setOne = (kind, id, extra = {}) => update({ artifacts: [
    ...value.artifacts.filter(item => item.kind !== kind), ...(id ? [{ kind, id, ...extra }] : []),
  ] });
  const option = (kind, label, items) => <Select label={label} value={selected(kind)} onChange={id => setOne(kind, id)} choices={items || []} />;
  const graphs = (catalog?.graphs || []).flatMap(graph => [
    { id: graph.id, title: graph.title, kind: "graph" },
    ...graph.snapshots.map(snapshot => ({ id: snapshot.id, title: snapshot.label + " · snapshot", kind: "snapshot", parentId: graph.id })),
  ]);
  const dataset = catalog?.datasets.find(item => item.id === value.calculation?.datasetId);
  return <>
    <Select label="Completed scientific report" value={value.reportId || ""} choices={context.reports} blank="Choose a report"
      onChange={id => update({ reportId: id || null, documentIds: [], artifacts: value.artifacts.filter(item => ["lab", "molecule"].includes(item.kind)),
        calculation: null })} />
    {!value.reportId && context.documents.length > 0 && <details className="science-collapse">
      <summary>Choose individual processed documents</summary>
      {context.documents.slice(0, 20).map(item => <label className="science-check" key={item.id}>
        <input type="checkbox" checked={value.documentIds.includes(item.id)}
          disabled={!value.documentIds.includes(item.id) && value.documentIds.length >= 4}
          onChange={event => update({ documentIds: event.target.checked ? [...value.documentIds, item.id] : value.documentIds.filter(id => id !== item.id) })} />
        {item.title}
      </label>)}
    </details>}
    {report.error && <p className="science-error" role="alert">{report.error}</p>}
    <details className="science-collapse">
      <summary>Attach existing evidence and calculations</summary>
      <div className="session-grid">
        {option("molecule", "Molecular structure", context.molecules)}
        {catalog && <>
          {option("screening", "Literature screening run", catalog.screening)}
          {option("figure", "Analyzed figure", catalog.figures)}
          {option("analysis", "Saved statistical analysis", catalog.analyses.map(row => ({ id: row.id, title: row.label })))}
          <Select label="Graph or snapshot" value={selected("graph") || selected("snapshot")} choices={graphs}
            onChange={id => {
              const graph = graphs.find(item => item.id === id);
              update({ artifacts: [...value.artifacts.filter(item => !["graph", "snapshot"].includes(item.kind)),
                ...(graph ? [{ kind: graph.kind, id, ...(graph.parentId && { parentId: graph.parentId }) }] : [])] });
            }} />
        </>}
        {context.labAuthorized && <Select label="Independently reviewed experiment" value={selected("lab")} choices={context.laboratory}
          onChange={id => setOne("lab", id, id ? { revision: context.laboratory.find(row => row.id === id).revision } : {})} />}
      </div>
      {!context.labAuthorized && <p className="science-hint"><Link to={labLocation(project)}>Open the project laboratory</Link> to use approved observations.</p>}
      {catalog && <div className="session-grid">
        <Select label="Run descriptive statistics on a saved dataset" value={value.calculation?.datasetId || ""}
          choices={catalog.datasets.filter(row => row.source.kind === "upload").map(row => ({ id: row.id, title: row.name }))}
          onChange={id => update({ calculation: id ? { datasetId: id, column: "", unit: "" } : null })} />
        {dataset && <>
          <Select label="Numeric column" value={value.calculation.column}
            choices={dataset.headers.map(column => ({ id: column, title: column }))}
            onChange={column => update({ calculation: { ...value.calculation, column } })} />
          <label className="field-label">Original unit<input maxLength={30} placeholder="For example, AU"
            value={value.calculation.unit} onChange={event => update({ calculation: { ...value.calculation, unit: event.target.value } })} /></label>
        </>}
      </div>}
    </details>
  </>;
}

function ScreenOptions({ value, update }) {
  const set = patch => update({ criteria: { ...value.criteria, ...patch } });
  return <details className="science-collapse"><summary>Screening filters and a claim to check</summary>
    <div className="session-grid">
      <label className="field-label">From publication year<input type="number" value={value.criteria.fromYear || ""}
        min="1800" onChange={event => set({ fromYear: event.target.value ? Number(event.target.value) : null })} /></label>
      <label className="field-label">To publication year<input type="number" value={value.criteria.toYear || ""}
        min="1800" onChange={event => set({ toYear: event.target.value ? Number(event.target.value) : null })} /></label>
    </div>
    <fieldset className="science-picks session-grid"><legend>Candidate study designs</legend>
      {Object.entries(SCIENCE_STUDY_DESIGNS).filter(([id]) => id !== "unclear").map(([id, label]) =>
        <label className="science-check" key={id}><input type="checkbox" checked={value.criteria.designs.includes(id)}
          onChange={event => set({ designs: event.target.checked ? [...value.criteria.designs, id] : value.criteria.designs.filter(item => item !== id) })} /> {label}</label>)}
    </fieldset>
    <label className="science-check"><input type="checkbox" checked={value.criteria.requireAbstract}
      onChange={event => set({ requireAbstract: event.target.checked })} /> Require a retrieved abstract</label>
    <label className="field-label">Claim to check<input maxLength={360} value={value.claimText} placeholder="Check exact wording or a recorded metric"
      onChange={event => update({ claimText: event.target.value })} /></label>
    {value.claimText && <div className="session-grid">
      <label className="field-label">Source identifier<input maxLength={180} value={value.claimSource}
        onChange={event => update({ claimSource: event.target.value })} /></label>
      <label className="field-label">Original numeric value<input maxLength={60} value={value.claimValue}
        onChange={event => update({ claimValue: event.target.value })} /></label>
      <label className="field-label">Original unit for the claim<input maxLength={36} value={value.claimUnit}
        onChange={event => update({ claimUnit: event.target.value })} /></label>
    </div>}
  </details>;
}

export default function SessionForm({ context, request, path, project, initialReport, onRun }) {
  const [value, setValue] = useState({
    question: "", reportId: context.reports.some(row => row.id === initialReport) ? initialReport : null, documentIds: [],
    artifacts: [], calculation: null, publicQuery: "", modelMode: "local", tokenBudget: 6000, toolBudget: 14,
    criteria: { fromYear: null, toYear: null, designs: [], requireAbstract: false },
    claimText: "", claimSource: "", claimValue: "", claimUnit: "",
  });
  const [plan, setPlan] = useState(null);
  const [approved, setApproved] = useState(false);
  const [external, setExternal] = useState(false);
  const [pending, setPending] = useState("");
  const [error, setError] = useState("");
  const publicMode = value.publicQuery.trim() !== "";
  function update(patch) {
    setValue(previous => ({ ...previous, ...patch }));
    setPlan(null);
    setApproved(false);
    setExternal(false);
    setError("");
  }
  const { claimText, claimSource, claimValue, claimUnit, ...rest } = value;
  const input = { ...rest, modelMode: publicMode ? value.modelMode : "local", claims: claimText.trim() ? [{
    text: claimText, sourceId: claimSource, value: claimValue, unit: claimUnit,
  }] : [] };
  async function preview(event) {
    event.preventDefault();
    setPending("preview");
    setError("");
    try {
      const result = await labWrite(request, path + "/plan", input);
      setPlan(result.plan);
      setApproved(false);
      setExternal(false);
    } catch (failure) { setError(failure.message); } finally { setPending(""); }
  }
  async function run() {
    setPending("run");
    setError("");
    try {
      const result = await labWrite(request, path, { request: input, approvePlan: plan.id, authorizeExternal: external });
      onRun(result.session.id);
    } catch (failure) { setError(failure.message); } finally { setPending(""); }
  }
  return <>
    <form className="science-card science-form research-session-form" onSubmit={preview}>
      <h2><ListChecks size={19} aria-hidden="true" /> Plan a research session</h2>
      <label className="field-label">Research question<input name="question" autoComplete="off" required maxLength={320}
        placeholder="What does the selected evidence show about the measured outcome?"
        value={value.question} onChange={event => update({ question: event.target.value })} /></label>
      <SourceOptions request={request} path={path} project={project} context={context} value={value} update={update} />
      <ScreenOptions value={value} update={update} />
      <details className="science-collapse">
        <summary>Public discovery and optional AI</summary>
        <label className="field-label">Public literature query<input maxLength={240} placeholder="Leave blank for project evidence only"
          value={value.publicQuery} onChange={event => update({ publicQuery: event.target.value })} /></label>
        <p className="science-hint">The public query is sent to Europe PMC after approval. Keep confidential project details in the research question.</p>
        {publicMode && <label className="field-label">Ranking mode<select value={value.modelMode} onChange={event => update({ modelMode: event.target.value })}>
          <option value="local">Local keyword and concept ranking</option>
          {context.models.semantic && <option value="semantic">ScrapeTx AI · Public semantic ranking</option>}
          {context.models.rerank && <option value="rerank">ScrapeTx AI · Public source prioritization</option>}
        </select></label>}
        <div className="session-grid">
          <label className="field-label">Tool execution budget<input type="number" min="3" max="14" required value={value.toolBudget || ""}
            onChange={event => update({ toolBudget: Number(event.target.value) })} /></label>
          {publicMode && value.modelMode !== "local" && <label className="field-label">Model token allowance
            <input type="number" min="512" max="16000" value={value.tokenBudget || ""} required
              onChange={event => update({ tokenBudget: Number(event.target.value) })} /></label>}
        </div>
      </details>
      {error && <p className="science-error" role="alert">{error}</p>}
      <button className="btn primary" disabled={!value.question.trim() || !!pending}>{pending === "preview" ? "Planning…" : "Preview research plan"}
        <ArrowRight size={16} aria-hidden="true" /></button>
    </form>
    {plan && <section className="science-card session-stack" aria-label="Proposed research plan">
      <h2><ClipboardCheck size={20} aria-hidden="true" /> Proposed research plan</h2>
      <p className="science-hint">{plan.intent.replaceAll("-", " ")} · {plan.steps.length} steps · {plan.budget.tools} tool executions available</p>
      <PlanSteps plan={plan} />
      {plan.publicQueries.length > 0 && <>
        <h3>Queries sent to Europe PMC</h3>
        <ul className="science-list">{plan.publicQueries.map(query => <li key={query.query}>{query.query}</li>)}</ul>
        <p className="science-hint">Up to {plan.budget.providerRequests} provider requests including retries.
          {plan.budget.modelRequests > 0 && " ScrapeTx AI receives only the public query and selected public metadata."}</p>
        <label className="science-check"><input type="checkbox" checked={external} onChange={event => setExternal(event.target.checked)} />
          Approve the listed public provider requests</label>
      </>}
      <label className="science-check"><input type="checkbox" checked={approved} onChange={event => setApproved(event.target.checked)} />
        Approve this research plan</label>
      <div className="science-actions"><button className="btn primary" type="button" onClick={run} disabled={!approved || !!pending
        || plan.budget.providerRequests > 0 && !external}>{pending === "run" ? "Starting…" : "Run research session"}</button></div>
    </section>}
  </>;
}
