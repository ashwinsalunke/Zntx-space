import React, { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowLeft, CircleCheck, Download, History, Pencil, Plus, ShieldCheck } from "lucide-react";
import { LabSource, LabSourcePicker } from "./LaboratorySources.jsx";
import { labActions, labAsset, labDate, labDownload, labLocation, labStatus, labWrite, useLabQuery } from "./laboratory-client.js";

const experimentIntro = ["objective", "hypothesis", "design", "dependentVariables"];
const experimentResults = ["deviations", "interpretation", "limitations", "conclusions"];
const roles = ["Active ingredient", "Excipient", "Solvent", "Other"];
const units = ["µg", "mg", "g", "kg"];

function FieldGroup({ fields, names, draft, setField }) {
  return <div className="lab-grid">{fields.map(name => <label key={name}>{names[name]}
    {name === "replicates" ? <input type="number" min="1" max="100000" value={draft[name] ?? ""} onChange={event =>
      setField(name, event.target.value === "" ? null : Number(event.target.value))} />
      : <textarea maxLength={4000} rows={2} value={draft[name] || ""} onChange={event => setField(name, event.target.value)} />}
  </label>)}</div>;
}

function MassFields({ value, update, label }) {
  return <>
    <label>{label} amount<input inputMode="decimal" value={value.amount} maxLength={24} onChange={event => update({ amount: event.target.value })} /></label>
    <label>{label} unit<select value={value.unit} onChange={event => update({ unit: event.target.value })}>
      <option value="">Choose a mass unit</option>
      {Array.from(new Set([...units, ...(value.unit ? [value.unit] : [])])).map(unit => <option key={unit}>{unit}</option>)}
    </select></label>
  </>;
}

function CompositionEditor({ value, setValue, sources }) {
  const chemistry = sources.filter(source => source.key && (["molecule", "reference"].includes(source.kind) ||
    source.kind === "entity" && ["compound", "drug", "excipient"].includes(source.details.entityKind)));
  const ingredients = value.ingredients;
  function change(index, patch) {
    setValue({ ...value, ingredients: ingredients.map((ingredient, i) => i === index ? { ...ingredient, ...patch } : ingredient) });
  }
  return <div className="lab-editor-section">
    <h3>Batch and ingredients</h3>
    <div className="lab-grid"><MassFields value={value.batchSize} label="Batch" update={patch => setValue({ ...value, batchSize: { ...value.batchSize, ...patch } })} /></div>
    {ingredients.map((item, index) => <fieldset className="lab-ingredient lab-grid" key={index}>
      <legend>Ingredient {index + 1}</legend>
      <label>Ingredient name<input required maxLength={160} value={item.name} onChange={event => change(index, { name: event.target.value })} /></label>
      <label>Role<select value={item.role} onChange={event => change(index, { role: event.target.value })}>
        {roles.map(role => <option key={role}>{role}</option>)}
      </select></label>
      <MassFields value={item} label={"Ingredient " + (index + 1)} update={patch => change(index, patch)} />
      {chemistry.length > 0 && <label>Chemical or source reference<select value={item.sourceKey} onChange={event => change(index, { sourceKey: event.target.value })}>
        <option value="">Choose an optional reference</option>
        {chemistry.map(source => <option value={source.key} key={source.key}>{source.label}</option>)}
      </select></label>}
      <button type="button" className="btn" onClick={() => setValue({ ...value, ingredients: ingredients.filter((_, i) => i !== index) })}>
        Remove ingredient {index + 1}
      </button>
    </fieldset>)}
    <button type="button" className="btn" disabled={ingredients.length >= 30} onClick={() =>
      setValue({ ...value, ingredients: [...ingredients, { name: "", role: "Excipient", amount: "", unit: "", sourceKey: "" }] })}>
      <Plus size={16} /> Add ingredient
    </button>
  </div>;
}

function RevisionPicker({ call, path, selected, set, candidates, reviewed = false, label }) {
  const history = useLabQuery(call, selected?.id ? path + "/records/" + selected.id + "/revisions" : "");
  const revisions = (history.data?.revisions || []).filter(item => !reviewed || item.status === "completed" && item.action === "review");
  return <div className="lab-grid">
    <label>{label}<select value={selected?.id || ""} onChange={event => set(event.target.value ? { id: event.target.value, revision: 0 } : null)}>
      <option value="">Choose a record</option>
      {candidates.map(item => <option key={item.id} value={item.id}>{item.title}</option>)}
    </select></label>
    {selected?.id && <label>Revision<select value={selected.revision || ""} onChange={event => set({ ...selected, revision: Number(event.target.value) })}>
      <option value="">{history.data ? revisions.length ? "Choose a revision" : reviewed ? "No reviewed versions" : "No revisions" : "Loading revisions…"}</option>
      {revisions.map(entry => <option key={entry.revision} value={entry.revision}>v{entry.revision} · {labActions[entry.action]} · {labDate(entry.created_at)}</option>)}
    </select></label>}
    {history.error && <p className="lab-error" role="alert">{history.error}</p>}
  </div>;
}

export function LabRecordEditor({ kind, current, projectData, call, path, open, onClose }) {
  const saved = current?.version?.entry;
  const [identity] = useState(() => crypto.randomUUID().replaceAll("-", ""));
  const [title, setTitle] = useState(saved?.title || "");
  const [fields, setFields] = useState(saved?.data.fields || {});
  const [sources, setSources] = useState(saved?.data.links || []);
  const [steps, setSteps] = useState(saved?.data.steps || []);
  const [composition, setComposition] = useState(saved?.data.composition || { batchSize: { amount: "", unit: "" }, ingredients: [] });
  const [protocol, setProtocol] = useState(saved?.data.protocol || null);
  const [related, setRelated] = useState(saved?.data.related || []);
  const [candidate, setCandidate] = useState(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const names = projectData.fields[kind];
  const started = saved?.status === "in_progress";
  const existing = current?.record;
  const setField = (name, value) => setFields(previous => ({ ...previous, [name]: value }));
  const primaryFields = kind === "experiment" ? started ? experimentResults : experimentIntro : Object.keys(names);
  const extraFields = Object.keys(names).filter(name => !primaryFields.includes(name));
  const relatedKinds = projectData.relations[kind];
  const serialize = ({ id, revision }) => ({ id, revision });
  async function save(event) {
    event.preventDefault();
    setError("");
    setPending(true);
    const data = { fields: started && kind === "experiment" ? Object.fromEntries(experimentResults
      .filter(key => fields[key] !== undefined).map(key => [key, fields[key]])) : fields,
    links: sources.map(source => source.key ? { key: source.key } : source), related: related.map(serialize) };
    if (kind === "formulation") data.composition = composition;
    if (kind === "protocol") data.steps = steps;
    if (kind === "experiment" && !started) data.protocol = protocol ? serialize(protocol) : null;
    try {
      const value = existing ? await labWrite(call, path + "/records/" + existing.id, {
        action: "edit", expectedRevision: current.version.revision, title, data,
      }, "PATCH") : await labWrite(call, path + "/records", { id: identity, kind, title, data });
      open(value.record.id);
    } catch (failure) {
      setError(failure.message);
    } finally {
      setPending(false);
    }
  }
  return <form className="lab-panel lab-stack" onSubmit={save}>
    <div className="lab-row"><h2>{existing ? "Edit " : "New "}{projectData.kinds[kind].toLowerCase()}</h2><button type="button" className="btn" onClick={onClose} disabled={pending}>Cancel</button></div>
    <label>Title<input autoFocus required maxLength={160} value={title} onChange={event => setTitle(event.target.value)} /></label>
    <FieldGroup names={names} fields={primaryFields} draft={fields} setField={setField} />
    {kind === "experiment" && !started && <details className="lab-expand">
      <summary>Method, study design and planned analysis</summary>
      <FieldGroup names={names} fields={extraFields.filter(name => !experimentResults.includes(name))} draft={fields} setField={setField} />
      <RevisionPicker call={call} path={path} selected={protocol} set={setProtocol} reviewed label="Reviewed protocol"
        candidates={projectData.records.filter(record => record.kind === "protocol")} />
    </details>}
    {kind === "protocol" && <div className="lab-editor-section">
      <h3>Recorded steps</h3>
      {steps.map((step, index) => <label key={index}>Step {index + 1}<textarea required rows={2} maxLength={1400} value={step} onChange={event =>
        setSteps(previous => previous.map((value, i) => index === i ? event.target.value : value))} />
        <button type="button" className="btn" onClick={() => setSteps(previous => previous.filter((_, i) => i !== index))}>Remove step {index + 1}</button>
      </label>)}
      <button type="button" className="btn" disabled={steps.length >= 32} onClick={() => setSteps(previous => [...previous, ""])}><Plus size={16} /> Add step</button>
    </div>}
    {kind === "formulation" && <CompositionEditor value={composition} setValue={setComposition} sources={sources} />}
    <details className="lab-expand" open={kind === "report" || undefined}>
      <summary>Link related records and sources</summary>
      {relatedKinds.length > 0 && <div className="lab-editor-section">
        <h3>Related revisions</h3>
        {related.map(item => <div key={item.id + ":" + item.revision} className="lab-row">
          <span>{item.title || projectData.records.find(row => row.id === item.id)?.title} · v{item.revision}</span>
          <button type="button" className="btn" onClick={() => setRelated(previous => previous.filter(row => row.id !== item.id || row.revision !== item.revision))}>Remove</button>
        </div>)}
        <RevisionPicker call={call} path={path} selected={candidate} set={setCandidate} label="Related record"
          candidates={projectData.records.filter(record => existing?.id !== record.id && relatedKinds.includes(record.kind))} />
        {candidate?.revision > 0 && <button type="button" className="btn" disabled={related.length >= 12
          || related.some(row => row.id === candidate.id && row.revision === candidate.revision)} onClick={() => {
            setRelated(previous => [...previous, candidate]);
            setCandidate(null);
          }}>Add revision</button>}
      </div>}
      <LabSourcePicker call={call} path={path} jobs={projectData.jobs} sources={sources}
        onAdd={value => setSources(previous => [...previous, value])} onRemove={value =>
          setSources(previous => previous.filter(item => item !== value))} />
    </details>
    {error && <p className="lab-error" role="alert">{error}</p>}
    <div className="lab-inline"><button className="btn primary" disabled={pending || !title.trim() || (!!protocol && !protocol.revision)}>
      {pending ? "Saving…" : existing ? "Save revision" : "Create draft"}
    </button></div>
  </form>;
}

export function Composition({ value, computed }) {
  if (!value.ingredients.length) return <p>No ingredients recorded.</p>;
  return <div className="lab-stack">
    <p>Known mass <strong>{computed.knownTotalGrams} g</strong> · {computed.declaredGrams === null ? "Batch size pending"
      : "Declared batch " + value.batchSize.amount + " " + value.batchSize.unit}</p>
    {!computed.complete && <p>Enter all quantities and mass units to calculate percentages.</p>}
    {computed.matchesBatchSize === false && <p className="lab-error">Difference from declared batch: {computed.differenceGrams} g.</p>}
    <div className="lab-table-wrap" tabIndex={0} aria-label="Ingredient composition"><table>
      <thead><tr><th scope="col">Ingredient</th><th scope="col">Role</th><th scope="col">Original mass</th><th scope="col">Mass %</th></tr></thead>
      <tbody>{value.ingredients.map((row, i) => <tr key={i}><th scope="row">{row.name}</th><td>{row.role}</td>
        <td>{row.amount && row.unit ? row.amount + " " + row.unit : "Pending"}</td><td>{computed.ingredients[i].weightPercent ?? "Pending"}</td></tr>)}</tbody>
    </table></div>
    <small>Research batch record · Mass fractions rounded for display</small>
  </div>;
}

export function LabCompare({ call, path, records }) {
  const [left, setLeft] = useState(null);
  const [right, setRight] = useState(null);
  const [comparison, setComparison] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const choices = records.filter(record => record.kind === "formulation");
  async function compare(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      setComparison((await labWrite(call, path + "/compare", { formulations: [left, right] })).formulations);
    } catch (failure) { setError(failure.message); } finally { setBusy(false); }
  }
  return <details className="lab-panel lab-expand"><summary>Compare formulation versions</summary>
    <form className="lab-stack" onSubmit={compare}>
      <RevisionPicker call={call} path={path} selected={left} set={setLeft} candidates={choices} label="First formulation" />
      <RevisionPicker call={call} path={path} selected={right} set={setRight} candidates={choices} label="Second formulation" />
      <button className="btn" disabled={busy || !left?.revision || !right?.revision}>{busy ? "Comparing…" : "Compare masses"}</button>
    </form>
    {error && <p className="lab-error" role="alert">{error}</p>}
    <div className="lab-grid">{comparison.map(row => <div key={row.id + ":" + row.revision} className="lab-panel lab-stack">
      <Link to={row.href}>{row.title} · v{row.revision}</Link><Composition value={row.formulation} computed={row.calculation} />
    </div>)}</div>
  </details>;
}

function ObservationForm({ correcting, record, action, close, busy }) {
  const existing = record.data.observations?.find(item => item.id === correcting);
  const [note, setNote] = useState(existing?.note || "");
  const [value, setValue] = useState(existing?.value || "");
  const [unit, setUnit] = useState(existing?.unit || "");
  const [reason, setReason] = useState("");
  const [sourceKeys, setSources] = useState(existing?.sourceKeys || []);
  return <form className="lab-stack lab-line" onSubmit={event => {
    event.preventDefault();
    action(correcting ? "correct" : "observe", { observation: { note, value, unit, sourceKeys,
      ...(correcting ? { corrects: correcting, reason } : {}) } });
  }}>
    <h3>{correcting ? "Append a correction" : "Record an observation"}</h3>
    <label>Observation<textarea required maxLength={1400} rows={3} value={note} onChange={event => setNote(event.target.value)} /></label>
    <div className="lab-grid">
      <label>Observed value<input value={value} maxLength={64} inputMode="decimal" onChange={event => setValue(event.target.value)} /></label>
      <label>Original unit<input value={unit} maxLength={48} onChange={event => setUnit(event.target.value)} /></label>
    </div>
    {correcting && <label>Correction reason<textarea required maxLength={600} rows={2} value={reason} onChange={event => setReason(event.target.value)} /></label>}
    {record.data.links.length > 0 && <fieldset className="lab-ingredient"><legend>Supporting attachments</legend>{record.data.links.map(item =>
      <label className="lab-check" key={item.key}><input type="checkbox" checked={sourceKeys.includes(item.key)}
        disabled={!sourceKeys.includes(item.key) && sourceKeys.length >= 8} onChange={event =>
          setSources(previous => event.target.checked ? [...previous, item.key] : previous.filter(key => key !== item.key))} /> {item.label}</label>)}</fieldset>}
    <div className="lab-inline"><button className="btn primary" disabled={busy}>{busy ? "Saving…" : correcting ? "Save correction" : "Save observation"}</button>
      <button type="button" className="btn" disabled={busy} onClick={close}>Cancel</button></div>
  </form>;
}

function ReviewPanel({ detail, action, pending }) {
  const [decision, setDecision] = useState("approve");
  const [note, setNote] = useState("");
  return <form className="lab-panel lab-stack" onSubmit={event => { event.preventDefault(); action("review", { decision, note }); }}>
    <h3><ShieldCheck size={18} /> {detail.data.submission?.target === "design" ? "Review the proposed design" : "Review the submitted revision"}</h3>
    <label>Decision<select value={decision} onChange={event => setDecision(event.target.value)}>
      <option value="approve">Approve this revision</option><option value="changes_requested">Request changes</option>
    </select></label>
    <label>Review note<textarea required rows={3} maxLength={1000} value={note} onChange={event => setNote(event.target.value)} /></label>
    <button className="btn primary" disabled={pending || !note.trim()}>Save review</button>
  </form>;
}

function RecordAssistant({ call, path, version, data }) {
  const [result, setResult] = useState(null);
  const [interpretation, setInterpretation] = useState(null);
  const [analysisKey, setAnalysis] = useState("");
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const active = useRef(null);
  useEffect(() => () => active.current?.abort(), []);
  const runs = data.links.filter(item => item.kind === "analysis");
  async function run(ai) {
    const controller = new AbortController();
    active.current = controller;
    setError("");
    setBusy(true);
    if (ai) setInterpretation(null);
    try {
      const packet = await labWrite(call, path + "/assistant", {
        revision: version, ...(ai && { analysisKey, shareWithAi: consent }),
      }, "POST", controller.signal);
      if (ai) { setInterpretation(packet); setConsent(false); }
      else setResult(packet);
    } catch (failure) {
      if (!controller.signal.aborted) setError(failure.message);
    } finally {
      if (!controller.signal.aborted) setBusy(false);
    }
  }
  return <details className="lab-panel lab-expand">
    <summary>Research assistant</summary>
    <p>Review the selected revision for missing information, sources and analysis assumptions.</p>
    <div className="lab-inline"><button className="btn" onClick={() => run(false)} disabled={busy}>Review this revision</button>
      {busy && <button className="btn" onClick={() => { active.current?.abort(); setBusy(false); }}>Cancel review</button>}</div>
    {result && <ul className="lab-findings">{result.suggestions.map(item => <li key={item.title}>
      <strong>{item.title}</strong><p>{item.text}</p>
      {data.links.filter(source => item.sourceKeys.includes(source.key)).map(source => <LabSource source={source} key={source.key} />)}
    </li>)}</ul>}
    {result?.comparison.length > 0 && <div className="lab-stack lab-line">
      <h3>Linked measurements</h3>
      {result.comparison.map(item => <div className="lab-stack" key={item.sourceKey}>
        <p><strong>{item.label}</strong> · {item.value} {item.unit} · {item.dataKind} · {item.verification || "review pending"}</p>
        {item.conditions.length > 0 && <small>{item.conditions.map(condition => condition.name + " " + condition.value).join(" · ")}</small>}
        <LabSource source={data.links.find(source => source.key === item.sourceKey)} />
      </div>)}
    </div>}
    {runs.length > 0 && <div className="lab-stack lab-line"><h3>Interpret a saved analysis</h3>
      <label>Analysis<select value={analysisKey} onChange={event => { setAnalysis(event.target.value); setConsent(false); }}>
        <option value="">Choose an analysis</option>{runs.map(item => <option key={item.key} value={item.key}>{item.label}</option>)}
      </select></label>
      <label className="lab-check"><input type="checkbox" checked={consent} onChange={event => setConsent(event.target.checked)} />
        Share the selected method and aggregate results with ScrapeTx AI</label>
      <button className="btn" disabled={!analysisKey || !consent || busy} onClick={() => run(true)}>Interpret verified results</button>
      {interpretation && <ul className="lab-findings">{interpretation.statements.map((item, i) => <li key={item.metricId + i}>
        <p>{item.explanation}</p><Link to={interpretation.sourceHref}>Open estimate and source rows</Link>
      </li>)}</ul>}
    </div>}
    {error && <p className="lab-error" role="alert">{error}</p>}
  </details>;
}

export function LabRecord({ packet, call, path, project, projectData, credential, refresh, onSaved }) {
  const { version, record } = packet;
  const detail = version.entry;
  const data = detail.data;
  const { actor } = projectData;
  const route = path + "/records/" + record.id;
  const history = useLabQuery(call, route + "/revisions", refresh);
  const [editor, setEditor] = useState(false);
  const [observation, setObservation] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [exporting, setExporting] = useState("");
  const [preview, setPreview] = useState("");
  const [archive, setArchive] = useState(false);
  const downloadOperation = useRef(null);
  useEffect(() => () => downloadOperation.current?.abort(), []);
  const latest = version.revision === record.revision;
  const author = actor.id === record.author_id;
  const editable = latest && (actor.role === "owner" || actor.role === "researcher" && author);
  const canReview = latest && record.status === "under_review" && (actor.role === "owner" || actor.role === "reviewer")
    && !author && data.submission?.actorId !== actor.id && !data.editorIds?.includes(actor.id);
  const changes = ["draft", "in_progress"].includes(record.status);
  const superseded = new Set((data.observations || []).map(item => item.corrects).filter(Boolean));
  const source = new Map(data.links.map(item => [item.key, item]));
  const showObservation = editable && record.kind === "experiment" && record.status === "in_progress";

  async function action(name, payload = {}) {
    setError("");
    setPending(true);
    try {
      const saved = await labWrite(call, route, { expectedRevision: version.revision, action: name, ...payload }, "PATCH");
      onSaved(saved.record.id);
    } catch (failure) {
      setError(failure.message);
    } finally {
      setPending(false);
    }
  }
  async function exportFile(format) {
    const controller = new AbortController();
    downloadOperation.current = controller;
    setError("");
    setExporting(format);
    try {
      const endpoint = route + "/exports/" + (format === "preview" ? "md" : format) + "?revision=" + version.revision;
      if (format === "preview") setPreview(await (await labAsset(endpoint, project, credential, controller.signal)).text());
      else await labDownload(endpoint, "laboratory-v" + version.revision + "." + format, project, credential, controller.signal);
    } catch (failure) {
      if (!controller.signal.aborted) setError(failure.message);
    } finally {
      if (!controller.signal.aborted) setExporting("");
    }
  }

  if (editor) return <LabRecordEditor kind={record.kind} current={packet} projectData={projectData} call={call} path={path}
    open={onSaved} onClose={() => setEditor(false)} />;
  return <div className="lab-stack">
    <Link className="lab-back" to={labLocation(project, { view: record.kind })}><ArrowLeft size={16} /> Back to {projectData.kinds[record.kind].toLowerCase()} records</Link>
    <section className="lab-panel lab-stack">
      <div className="lab-row">
        <div><p>{projectData.kinds[record.kind]} · Revision {version.revision} · {labStatus({ ...record, status: version.status })}</p><h2>{detail.title}</h2></div>
        {editable && changes && <button className="btn" onClick={() => setEditor(true)}><Pencil size={16} /> Edit record</button>}
      </div>
      <div className="lab-meta"><span>Record {record.id}</span><span>Created {labDate(record.created_at)}</span>
        <span>Revision by {detail.actor.label} · {labDate(version.created_at)}</span></div>
      {!latest && <p><Link to={labLocation(project, { record: record.id })}>Open the latest revision</Link></p>}
      {editable && record.status !== "archived" && record.status !== "under_review" && <div className="lab-inline">
        {record.kind === "experiment" && record.status === "draft" &&
          (data.designReview?.decision === "approve" ? <button className="btn primary" disabled={pending} onClick={() => action("start")}>Start experiment</button>
            : <button className="btn primary" disabled={pending} onClick={() => action("submit_design")}>Request design review</button>)}
        {["plan", "milestone"].includes(record.kind) && record.status === "draft" &&
          <button className="btn" disabled={pending} onClick={() => action("start")}>Start work</button>}
        {record.status === "in_progress" && <button className="btn" disabled={pending} onClick={() => action("complete")}>Mark complete</button>}
        {record.status === (record.kind === "experiment" ? "completed" : "draft") &&
          <button className="btn" disabled={pending} onClick={() => action("submit")}>Request review</button>}
        {record.status === "completed" && <button className="btn" disabled={pending} onClick={() => action("reopen")}>Reopen for edits</button>}
        {archive ? <><button className="btn" disabled={pending} onClick={() => action("archive")}>Confirm archive</button>
          <button className="btn" onClick={() => setArchive(false)}>Cancel archive</button></>
          : <button className="btn" disabled={pending} onClick={() => setArchive(true)}>Archive</button>}
      </div>}
      {error && <p className="lab-error" role="alert">{error}</p>}
      {[["Design review", data.designReview], ["Record review", data.review]].filter(([, value]) => value).map(([label, value]) =>
        <div className="lab-feedback" key={label}><CircleCheck size={17} aria-hidden="true" />
          <div><strong>{label} · {value.decision === "approve" ? "Approved" : "Changes requested"}</strong>
            <p>{value.note}</p><small>{value.actor.label} · Submitted revision {value.reviewedRevision}</small></div>
        </div>)}
      {detail.status === "under_review" && !canReview && <p>Awaiting an independent reviewer.</p>}
    </section>

    {canReview && <ReviewPanel detail={detail} action={action} pending={pending} />}
    {Object.entries(data.fields).some(([, value]) => value) && <section className="lab-panel lab-stack">
      <h3>Record details</h3>
      <dl className="lab-details lab-grid">{Object.entries(projectData.fields[record.kind]).filter(([key]) => data.fields[key]).map(([key, label]) =>
        <div key={key}><dt>{label}</dt><dd>{data.fields[key]}</dd></div>)}</dl>
    </section>}
    {record.kind === "protocol" && data.steps?.length > 0 && <section className="lab-panel lab-stack"><h3>Recorded steps</h3>
      <ol className="lab-findings">{data.steps.map((step, i) => <li key={i}>{step}</li>)}</ol></section>}
    {data.calculation && <section className="lab-panel lab-stack"><h3>Research batch composition</h3>
      <Composition value={data.composition} computed={data.calculation} /></section>}

    {record.kind === "experiment" && <section className="lab-panel lab-stack">
      <div className="lab-row"><h3>Observations</h3>
        {showObservation && !observation && <button className="btn primary" onClick={() => setObservation("new")}><Plus size={16} /> Record observation</button>}</div>
      {!data.observations?.length && <p>Recorded results will appear here after the experiment starts.</p>}
      {(data.observations || []).map(item => <article key={item.id} className="lab-line lab-stack" id={"observation-" + item.id}>
        <div className="lab-row"><strong>{item.corrects ? "Correction" : "Observation"}{superseded.has(item.id) ? " · Amended" : ""}</strong>
          <small>{item.actor.label} · {labDate(item.recordedAt)}</small></div>
        <p>{item.note}{item.value ? " · " + item.value + " " + item.unit : ""}</p>
        {item.corrects && <small>Corrects {item.corrects.slice(0, 10)} · {item.reason}</small>}
        {item.sourceKeys.map(key => source.has(key) && <LabSource key={key} source={source.get(key)} />)}
        {editable && ["in_progress", "completed"].includes(record.status) && !superseded.has(item.id) && !observation &&
          <button className="btn" onClick={() => setObservation(item.id)}>Correct observation</button>}
      </article>)}
      {observation && <ObservationForm key={observation} correcting={observation === "new" ? "" : observation}
        record={detail} action={action} busy={pending} close={() => setObservation("")} />}
    </section>}

    <section className="lab-panel lab-stack"><h3>Sources and linked records</h3>
      {!data.links.length && !data.related.length && !data.protocol && <p>Source attachments can be added when editing this record.</p>}
      {data.protocol && <Link className="lab-evidence-link" to={data.protocol.href}>Reviewed protocol · {data.protocol.title} · v{data.protocol.revision}</Link>}
      {data.related.map(item => <Link className="lab-evidence-link" key={item.id + ":" + item.revision} to={item.href}>
        {projectData.kinds[item.kind]} · {item.title} · v{item.revision}</Link>)}
      {data.links.map(item => <div className="lab-stack" key={item.key}><LabSource source={item} />
        {record.kind === "formulation" && item.kind === "dataset" && <div className="lab-inline" aria-label="Analyze linked dataset">
          {[["dissolution", "Dissolution"], ["calibration", "Calibration"], ["stability", "Stability"]].map(([method, label]) =>
            <Link className="btn" key={method} to={item.href + "&method=" + method}>{label}</Link>)}
        </div>}
      </div>)}
    </section>
    <RecordAssistant call={call} path={route} version={version.revision} data={data} />
    <details className="lab-panel lab-expand"><summary><History size={17} /> Revision history</summary>
      {history.error && <p className="lab-error" role="alert">{history.error}</p>}
      <p className="lab-hash">SHA-256 {version.digest}</p>
      {history.data?.revisions.map(row => <div className="lab-row lab-line" key={row.revision}>
        <span>v{row.revision} · {labActions[row.action]} · {labDate(row.created_at)}</span>
        <Link className="btn" to={labLocation(project, { record: record.id, revision: row.revision })}>Open revision {row.revision}</Link>
      </div>)}
    </details>
    <section className="lab-panel lab-stack"><h3><Download size={18} /> Report and reproducibility</h3>
      <div className="lab-inline">{[["preview", "Preview report"], ["docx", "Download DOCX"], ["md", "Download Markdown"], ["zip", "Download evidence bundle"]].map(([format, label]) =>
        <button className="btn" key={format} disabled={!!exporting} onClick={() => exportFile(format)}>{exporting === format ? "Preparing…" : label}</button>)}
        {exporting && <button className="btn" onClick={() => { downloadOperation.current?.abort(); setExporting(""); }}>Cancel export</button>}
      </div>
      {preview && <div className="lab-stack"><div className="lab-row"><h3>Report preview · Revision {version.revision}</h3>
        <button className="btn" onClick={() => setPreview("")}>Close preview</button></div><pre className="lab-report-preview">{preview}</pre></div>}
    </section>
  </div>;
}
