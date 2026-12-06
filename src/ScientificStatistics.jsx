import { getWorkspaceToken } from "./workspace-scope.js";
import React, { useEffect, useId, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { BarChart3, Database, Download, FileText } from "lucide-react";
import { api, download } from "./lib.js";
import { scientificPath, useScienceQuery } from "./scientific-client.js";
import { scientificLocation } from "../shared/scientific-data.js";
import { initialColumns, methods, statisticNumber } from "./statistics-options.js";
import { StatisticsGraph } from "./StatisticsGraph.jsx";
import "./scientific-statistics.css";

function post(path, projectId, body, signal) {
  return api(path, { projectId, method: "POST", body: JSON.stringify(body), signal });
}

function base64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",", 2)[1]);
    reader.onerror = () => reject(Error("The selected file could not be read."));
    reader.readAsDataURL(file);
  });
}

function DatasetCard({ path, report, docs, datasets, active, onSelect, onSaved, limit, locked }) {
  const [mode, setMode] = useState("upload");
  const [file, setFile] = useState(null);
  const [documentId, setDocument] = useState("");
  const [authorized, setAuthorized] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const preview = useScienceQuery(active ? path + "/datasets/" + active.id : "", report.projectId, active?.archived);
  const fileInput = useRef(null);
  async function save(event) {
    event.preventDefault();
    setError("");
    setPending(true);
    try {
      if (mode === "upload" && file.size > limit) throw Error("Choose a file of up to 512 KiB.");
      const body = mode === "upload" ? { source: mode, name: file.name, data: await base64(file), authorized }
        : { source: mode, documentId };
      const created = await post(path + "/datasets", report.projectId, body);
      onSelect(created.id);
      onSaved();
      setFile(null);
      setAuthorized(false);
      if (fileInput.current) fileInput.current.value = "";
    } catch (failure) {
      setError(failure.message);
    } finally {
      setPending(false);
    }
  }
  async function toggleArchive() {
    setPending(true);
    setError("");
    try {
      await api(path + "/datasets/" + active.id, {
        projectId: report.projectId, method: "PATCH", body: JSON.stringify({ archived: !active.archived }),
      });
      onSaved();
    } catch (failure) {
      setError(failure.message);
    } finally {
      setPending(false);
    }
  }
  return <section className="science-card stats-card">
    <h2><Database size={19} aria-hidden="true" /> Datasets</h2>
    <form className="science-form" onSubmit={save}>
      <label className="field-label">Dataset source
        <select value={mode} disabled={pending || locked} onChange={event => { setMode(event.target.value); setError(""); }}>
          <option value="upload">Upload CSV or TSV</option>
          <option value="document">Import measured values from a report source</option>
        </select>
      </label>
      {mode === "upload" ? <>
        <label className="field-label">Dataset file
          <input ref={fileInput} type="file" accept=".csv,.tsv" disabled={pending || locked} onChange={event => {
            setFile(event.target.files[0] || null);
            setAuthorized(false);
          }} />
        </label>
        <p className="science-hint">UTF-8, with a header row. Up to 512 KiB or 5,000 rows.</p>
        <label className="science-check"><input type="checkbox" checked={authorized} disabled={pending || locked}
          onChange={event => setAuthorized(event.target.checked)} />
          I have permission to store and analyze this file.
        </label>
      </> : <label className="field-label">Report source
        <select value={documentId} disabled={pending || locked} onChange={event => setDocument(event.target.value)}>
          <option value="">Choose a source</option>{docs.map(doc => <option value={doc.id} key={doc.id}>{doc.title}</option>)}
        </select>
        <small className="science-hint">Imports source-matched measured values with their units and locations.</small>
      </label>}
      <button className="btn" disabled={pending || locked || (mode === "upload" ? !file || !authorized : !documentId)}>
        {pending ? "Saving…" : "Add dataset"}
      </button>
    </form>
    {!!datasets.length && <div className="stats-dataset-selected">
      <label className="field-label">Dataset
        <select value={active?.id || ""} disabled={pending || locked} onChange={event => onSelect(event.target.value)}>
          <option value="">Choose a dataset</option>
          {datasets.map(item => <option value={item.id} key={item.id}>{item.name} · {item.rowCount} rows{item.archived ? " · archived" : ""}</option>)}
        </select>
      </label>
      {active && <button className="btn" disabled={pending || locked} onClick={toggleArchive}>{active.archived ? "Restore dataset" : "Archive dataset"}</button>}
      {preview.data && <details className="science-collapse">
        <summary>Preview source data</summary>
        <div className="science-table-wrap"><table className="science-table">
          <thead><tr>{preview.data.headers.map(name => <th key={name}>{name}</th>)}</tr></thead>
          <tbody>{preview.data.preview.map((row, index) => <tr key={index}>{row.map((value, column) => <td key={column}>{value || "—"}</td>)}</tr>)}</tbody>
        </table></div>
      </details>}
      {preview.error && <p className="science-error" role="alert">{preview.error}</p>}
    </div>}
    {error && <p className="science-error" role="alert">{error}</p>}
  </section>;
}

function ColumnPicker({ headers, label, value, onChange, optional }) {
  return <label className="field-label">{label}
    <select value={value || ""} onChange={event => onChange(event.target.value)} required={!optional}>
      <option value="">{optional ? "None" : "Choose a column"}</option>
      {headers.map(name => <option key={name}>{name}</option>)}
    </select>
  </label>;
}

function AnalysisSettings({ method, dataset, running, onRun, onCancel }) {
  const setup = methods[method];
  const [columns, setColumns] = useState(() => initialColumns(setup, dataset.headers));
  const [units, setUnits] = useState({});
  const [options, setOptions] = useState({});
  const [filters, setFilters] = useState([{ column: "", value: "" }]);
  const [missing, setMissing] = useState("error");
  const meta = method === "meta-analysis";
  const disabled = setup.fields.some(([key]) => !columns[key]) || setup.time && !units.x
    || meta && !options.reviewed || new Set(Object.values(columns).filter(Boolean)).size !== Object.values(columns).filter(Boolean).length;
  const capturedY = dataset.headers.includes("unit") || dataset.headers.includes("y_unit");
  function submit(event) {
    event.preventDefault();
    const selected = Object.fromEntries(Object.entries(columns).filter(([, name]) => name));
    const numeric = Object.fromEntries(Object.entries(options).filter(([, value]) => value !== "").map(([key, value]) =>
      [key, typeof value === "string" && key !== "model" ? Number(value) : value]));
    onRun(dataset.id, { method, columns: selected, units: { ...units, ...(method === "dissolution" ? { y: "%" } : {}) },
      options: numeric, filters: filters.filter(rule => rule.column), missing });
  }
  function updateFilter(position, rule) {
    setFilters(previous => previous.map((item, index) => index === position ? { ...item, ...rule } : item));
  }
  return <form className="science-form" onSubmit={submit}>
    <div className="stats-fields">
      {setup.fields.map(([key, label]) => <ColumnPicker key={key} headers={dataset.headers} label={label} value={columns[key]}
        onChange={name => setColumns(previous => ({ ...previous, [key]: name }))} />)}
      {setup.optional && <ColumnPicker optional headers={dataset.headers} label="Group column (optional)" value={columns.group}
        onChange={name => setColumns(previous => ({ ...previous, group: name }))} />}
      {setup.time ? <label className="field-label">Time unit
        <select value={units.x || ""} required onChange={event => setUnits(previous => ({ ...previous, x: event.target.value }))}>
          <option value="">Choose a unit</option>
          {["s", "min", "h", "d"].map(unit => <option key={unit}>{unit}</option>)}
        </select>
      </label> : (setup.xunit || method === "paired-t") && <label className="field-label">{setup.xunit || "First measurement unit"}
        <input maxLength={50} value={units.x || ""} required={!!setup.requireUnits && !dataset.headers.includes("x_unit")}
          onChange={event => setUnits(previous => ({ ...previous, x: event.target.value }))} />
      </label>}
      {method !== "dissolution" && <label className="field-label">{setup.yunit || (meta ? "Common unit for mean differences" : "Value unit")}
        <input maxLength={50} value={units.y || ""} required={!!setup.requireUnits && !capturedY}
          onChange={event => setUnits(previous => ({ ...previous, y: event.target.value }))} />
      </label>}
      {setup.options?.map(([key, label, required]) => <label className="field-label" key={key}>{label}
        <input type="number" step={key === "terminalPoints" ? 1 : "any"} min={key === "terminalPoints" ? 3 : undefined}
          max={key === "terminalPoints" ? 8 : undefined} placeholder={key === "terminalPoints" ? "3" : undefined}
          value={options[key] || ""} required={required} onChange={event => setOptions(previous => ({ ...previous, [key]: event.target.value }))} />
      </label>)}
    </div>
    {meta ? <>
      <label className="field-label">Pooling model
        <select value={options.model || "fixed"} onChange={event => setOptions(previous => ({ ...previous, model: event.target.value }))}>
          <option value="fixed">Fixed effect</option><option value="random">Random effects with adjusted interval</option>
        </select>
      </label>
      <p className="science-hint">Use MD, SMD, logRR, logOR or logHR. Record include, exclude or review for every study.</p>
      <label className="science-check"><input type="checkbox" checked={!!options.reviewed}
        onChange={event => setOptions(previous => ({ ...previous, reviewed: event.target.checked }))} />
        I reviewed the screening decisions and checked that the included cohorts and outcomes can be compared.
      </label>
    </> : <details className="science-collapse stats-preprocess">
      <summary>Filter and missing values</summary>
      <div className="stats-filters">
        {filters.map((rule, index) => <div className="stats-fields" key={index}>
          <ColumnPicker optional label={index === 0 ? "Filter column" : "Filter column " + (index + 1)}
            headers={dataset.headers} value={rule.column} onChange={column => updateFilter(index, { column, value: "" })} />
          {rule.column && <label className="field-label">Exact match
            <input maxLength={2000} value={rule.value} onChange={event => updateFilter(index, { value: event.target.value })} />
          </label>}
          {filters.length > 1 && <button type="button" className="btn" onClick={() => setFilters(previous => previous.filter((_, position) => position !== index))}>
            Remove filter {index + 1}
          </button>}
        </div>)}
        {filters.length < 4 && filters.every(rule => rule.column) && <button type="button" className="btn"
          onClick={() => setFilters(previous => [...previous, { column: "", value: "" }])}>Add filter</button>}
        <label className="field-label">Missing values
          <select value={missing} onChange={event => setMissing(event.target.value)}>
            <option value="error">Stop and review</option><option value="drop">Exclude incomplete rows</option>
          </select>
        </label>
      </div>
    </details>}
    {dataset.source.kind === "document" && <p className="science-hint">Filter mixed observations to one metric, unit and study condition.</p>}
    <div className="science-actions">
      <button className="btn primary" disabled={disabled || running}>{running ? "Running…" : "Run analysis"}</button>
      {running && <button type="button" className="btn" onClick={onCancel}>Cancel run</button>}
    </div>
  </form>;
}

function EvidencePanel({ base, projectId, evidence, selected, onSelect, onClose }) {
  const heading = useId();
  const panel = useRef(null);
  const [offset, setOffset] = useState(0);
  const { data, error } = useScienceQuery(base + "/rows/" + selected, projectId, 0);
  useEffect(() => { panel.current?.focus(); setOffset(0); }, [evidence]);
  return <section className="science-card stats-card stats-evidence" tabIndex={-1} ref={panel} aria-labelledby={heading}>
    <div className="science-card-title"><h2 id={heading}>Evidence behind this result</h2><button className="btn" onClick={onClose}>Close evidence</button></div>
    {evidence.length > 1 && <div className="science-actions">
      <label className="field-label">Contributing observation
        <select value={selected} onChange={event => onSelect(Number(event.target.value))}>
          {evidence.slice(offset, offset + 40).map(index => <option value={index} key={index}>Observation {index + 1}</option>)}
        </select>
      </label>
      {offset > 0 && <button className="btn" onClick={() => { setOffset(offset - 40); onSelect(evidence[offset - 40]); }}>Previous observations</button>}
      {offset + 40 < evidence.length && <button className="btn" onClick={() => { setOffset(offset + 40); onSelect(evidence[offset + 40]); }}>More observations</button>}
    </div>}
    {error && <p className="science-error" role="alert">{error}</p>}
    {!error && !data && <p className="science-hint" role="status">Loading the source observation…</p>}
    {data && <>
      <p className="science-hint">{data.locator.documentId
        ? scientificLocation(data.locator.location)
        : data.source.name + " · line " + data.locator.line}</p>
      {data.locator.quote && <blockquote className="science-passage">{data.locator.quote}</blockquote>}
      {data.locator.documentId && <Link className="science-original" to={scientificPath(data.locator.documentId, "experimental-data")}>Open source document</Link>}
      <dl className="stats-cells">{Object.entries(data.cells).map(([name, value]) =>
        <React.Fragment key={name}><dt>{name}</dt><dd>{value || "—"}</dd></React.Fragment>)}</dl>
    </>}
  </section>;
}

function Interpretation({ run, path, projectId, inspect }) {
  const [consent, setConsent] = useState(false);
  const [pending, setPending] = useState(false);
  const [selection, setSelection] = useState(run.interpretation || null);
  const [error, setError] = useState("");
  const operation = useRef(null);
  useEffect(() => () => operation.current?.abort(), []);
  async function request() {
    setPending(true);
    setError("");
    const controller = new AbortController();
    operation.current = controller;
    try {
      setSelection(await post(path + "/analyses/" + run.id + "/interpret", projectId, { shareWithAi: true }, controller.signal));
      setConsent(false);
    } catch (failure) {
      if (!controller.signal.aborted) setError(failure.message);
    } finally {
      setPending(false);
      operation.current = null;
    }
  }
  const result = selection || run.interpretation;
  const metrics = new Map(run.result.metrics.map(item => [item.id, item]));
  return <details className="science-card stats-card stats-interpretation">
    <summary>ScrapeTx AI interpretation</summary>
    {result ? <ul className="science-list">
      {result.statements.map((statement, index) => {
        const item = metrics.get(statement.metricId);
        return item && <li key={index}><strong>{item.label} · {statisticNumber(item.value)} {item.unit}</strong>
          <p>{statement.explanation}</p><button className="btn" onClick={() => inspect(item.rows || run.result.preprocessing.usedRows)}>View evidence</button></li>;
      })}
    </ul> : <div className="science-form">
      <p className="science-hint">Uses aggregate estimates only. Source files, rows, and study names stay in this workspace.</p>
      <label className="science-check"><input type="checkbox" checked={consent} onChange={event => setConsent(event.target.checked)} />
        Share the aggregate estimates for interpretation.
      </label>
      <div className="science-actions">
        <button className="btn" disabled={pending || !consent} onClick={request}>{pending ? "Interpreting…" : "Interpret results"}</button>
        {pending && <button className="btn" onClick={() => operation.current?.abort()}>Cancel interpretation</button>}
      </div>
      {error && <p className="science-error" role="alert">{error}</p>}
    </div>}
  </details>;
}

function StatisticalResult({ run, path, projectId }) {
  const [evidence, setEvidence] = useState(null);
  const [selected, setSelected] = useState(0);
  const [exporting, setExporting] = useState(false);
  const [error, setError] = useState("");
  const { result: computation, id, datasetId } = run;
  const audit = computation.preprocessing;
  const diagnostics = computation.details;
  const details = [
    ["Observations per release model", diagnostics.pointsPerModel && Object.entries(diagnostics.pointsPerModel).map(([name, count]) => name + " " + count).join(" · ")],
    ["Calibrated range", diagnostics.standardsMin !== undefined && statisticNumber(diagnostics.standardsMin) + " to " + statisticNumber(diagnostics.standardsMax)],
    ["Observed time range", diagnostics.observedFrom !== undefined && statisticNumber(diagnostics.observedFrom) + " to " + statisticNumber(diagnostics.observedTo)],
    ["Pooling model", diagnostics.model],
    ["Filters", computation.spec.filters?.length > 0 && computation.spec.filters.map(rule =>
      rule.column + " = " + (rule.value || "(empty)")).join(" · ")],
  ].filter(([, value]) => value);
  function inspect(rows) {
    if (!rows?.length) return;
    setSelected(rows[0]);
    setEvidence(rows);
  }
  async function exportBundle() {
    setError("");
    setExporting(true);
    try {
      const saved = await fetch(path + "/analyses/" + id + "/export", {
        headers: { "X-Workspace-Token": getWorkspaceToken() || "", "X-Research-Project": projectId },
      });
      if (!saved.ok) throw Error((await saved.json().catch(() => ({}))).error || "The analysis could not be exported.");
      download("scrapetx-statistics.zip", await saved.blob(), "application/zip");
    } catch (failure) {
      setError(failure.message);
    } finally {
      setExporting(false);
    }
  }
  return <div className="stats-results">
    <section className="science-card stats-card">
      <div className="science-card-title"><h2><BarChart3 size={19} aria-hidden="true" />{computation.label}</h2>
        <button className="btn" disabled={exporting} onClick={exportBundle}><Download size={16} aria-hidden="true" />{exporting ? "Preparing export…" : "Export analysis ZIP"}</button></div>
      <p className="science-hint">{audit.usedRows.length} rows analyzed · {audit.filteredRows} filtered · {audit.missingRows.length} excluded for missing values</p>
      {audit.missingRows.length > 0 && <div className="science-actions">
        <button className="btn" onClick={() => inspect(audit.missingRows)}>View observations excluded for missing values</button>
      </div>}
      {computation.details.contrast && <p className="science-hint">Contrast {computation.details.contrast}</p>}
      {error && <p className="science-error" role="alert">{error}</p>}
      <div className="science-table-wrap"><table className="science-table">
        <thead><tr><th>Statistic</th><th>Estimate</th><th>95% interval</th><th>Source</th></tr></thead>
        <tbody>{computation.metrics.map(item => <tr key={item.id}>
          <th scope="row">{item.label}</th><td>{statisticNumber(item.value)} {item.unit}</td>
          <td>{item.interval ? statisticNumber(item.interval.lower) + " to " + statisticNumber(item.interval.upper) : "—"}</td>
          <td><button className="btn" aria-label={"Evidence for " + item.label} onClick={() => inspect(item.rows || audit.usedRows)}>Evidence</button></td>
        </tr>)}</tbody>
      </table></div>
      {computation.warnings.length > 0 && <details className="science-collapse"><summary>Assumptions and limitations</summary>
        <ul className="science-list">{computation.warnings.map(warning => <li key={warning}>{warning}</li>)}</ul></details>}
      {details.length > 0 && <details className="science-collapse"><summary>Analysis details</summary>
        <dl className="stats-cells">{details.map(([name, value]) => <React.Fragment key={name}><dt>{name}</dt><dd>{value}</dd></React.Fragment>)}</dl>
      </details>}
    </section>
    {evidence && <EvidencePanel base={path + "/datasets/" + datasetId} projectId={projectId}
      evidence={evidence} selected={selected} onSelect={setSelected} onClose={() => setEvidence(null)} />}
    {computation.chart && <section className="science-card"><StatisticsGraph chart={computation.chart}
      onEvidence={index => inspect(index === undefined ? audit.usedRows : [index])} /></section>}
    {computation.details.screening && <section className="science-card stats-card">
      <h2>Study screening</h2><p className="science-hint">{computation.details.outcome} · {computation.details.comparisonContext}</p>
      <div className="science-table-wrap"><table className="science-table"><thead><tr><th>Study</th><th>Decision</th><th>Reason</th><th>Risk of bias</th><th>Evidence</th></tr></thead>
        <tbody>{computation.details.screening.map(study => <tr key={study.row}><td><a className="science-original" href={study.source}
          target="_blank" rel="noopener noreferrer">{study.study}</a></td>
          <td>{study.decision}</td><td>{study.reason}</td><td>{study.risk || "—"}</td>
          <td><button className="btn" onClick={() => inspect([study.row])}>Evidence</button></td></tr>)}</tbody></table></div>
    </section>}
    <Interpretation run={run} path={path} projectId={projectId} inspect={inspect} />
  </div>;
}

export default function ScientificStatistics({ report, docs }) {
  const path = "/api/scientific/statistics/" + report.id;
  const [params] = useSearchParams();
  const [refresh, setRefresh] = useState(0);
  const [datasetId, setDataset] = useState(() => /^[0-9a-f]{64}$/.test(params.get("dataset") || "") ? params.get("dataset") : "");
  const [method, setMethod] = useState(() => Object.hasOwn(methods, params.get("method")) ? params.get("method") : "descriptive");
  const [analysisId, setAnalysis] = useState(() => /^[0-9a-f]{64}$/.test(params.get("analysis") || "") ? params.get("analysis") : "");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [failure, setFailure] = useState("");
  const operation = useRef(null);
  useEffect(() => () => operation.current?.abort(), []);
  const { data, error } = useScienceQuery(path, report.projectId, refresh);
  const { data: analysis, error: analysisError } = useScienceQuery(analysisId ? path + "/analyses/" + analysisId : "", report.projectId, refresh);
  async function run(identity, spec) {
    const controller = new AbortController();
    operation.current = controller;
    setBusy(true);
    setFailure("");
    setMessage("");
    try {
      const result = await post(path + "/analyses", report.projectId, { datasetId: identity, spec }, controller.signal);
      setAnalysis(result.id);
      setRefresh(value => value + 1);
      setMessage(result.reused ? "Opened the saved result." : "Analysis saved to this report.");
    } catch (error) {
      if (controller.signal.aborted) setMessage("Run cancelled.");
      else setFailure(error.message);
    } finally {
      setBusy(false);
      operation.current = null;
    }
  }
  if (error) return <p className="science-error" role="alert">{error}</p>;
  if (!data) return <p className="science-hint" role="status">Loading statistics workspace…</p>;
  const dataset = data.datasets.find(item => item.id === datasetId) ?? (!datasetId ? data.datasets.find(item => !item.archived) : undefined);
  return <div className="stats-workspace">
    <div className="stats-layout">
      <DatasetCard path={path} report={report} docs={docs} datasets={data.datasets} active={dataset} onSelect={setDataset}
        onSaved={() => setRefresh(value => value + 1)} limit={data.maxFileBytes} locked={busy} />
      <section className="science-card stats-card">
        <h2><BarChart3 size={19} aria-hidden="true" /> Run a statistical analysis</h2>
        {dataset && !dataset.archived ? <>
          <label className="field-label">Method
            <select value={method} disabled={busy} onChange={event => setMethod(event.target.value)}>
              {Object.entries(methods).map(([key, setup]) => <option value={key} key={key}>{setup.label}</option>)}
            </select>
          </label>
          <AnalysisSettings key={dataset.id + method} dataset={dataset} method={method} onRun={run} running={busy} onCancel={() => operation.current?.abort()} />
        </> : <p className="science-hint">{dataset?.archived ? "Restore this dataset to run a new analysis." : "Add or select a dataset to begin."}</p>}
        {message && <p className="science-hint" role="status">{message}</p>}
        {failure && <p className="science-error" role="alert">{failure}</p>}
      </section>
    </div>
    {data.analyses.length > 0 && <section className="science-card stats-card">
      <h2><FileText size={19} aria-hidden="true" /> Saved analyses</h2>
      <label className="field-label">Open a saved analysis
        <select value={analysisId} onChange={event => setAnalysis(event.target.value)}>
          <option value="">Choose an analysis</option>
          {data.analyses.map(item => <option value={item.id} key={item.id}>
            {item.label} · {data.datasets.find(dataset => dataset.id === item.datasetId)?.name || "Dataset"} · {new Date(item.createdAt).toLocaleString()}
          </option>)}
        </select>
      </label>
    </section>}
    {analysisError && <p className="science-error" role="alert">{analysisError}</p>}
    {analysis && <StatisticalResult key={analysis.id} run={analysis} path={path} projectId={report.projectId} />}
  </div>;
}
