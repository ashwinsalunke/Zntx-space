import React, { lazy, Suspense, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Check, Download, ExternalLink, FileText, Search } from "lucide-react";
import { Modal } from "./App.jsx";
import { api, download } from "./lib.js";
import { jobPath, scientificPath, useSourceAsset } from "./scientific-client.js";
import { ScienceTabs } from "./ScienceTabs.jsx";
import { IntelligenceLauncher, ScientificUsage } from "./ScientificIntelligence.jsx";
import { AttachedFigureStructures, FigureGallery } from "./FigureIntelligence.jsx";
import {
  measurementGroups, scientificLocation, scientificMeasurementCsv,
  SCIENCE_CHECK_LABELS, SCIENCE_DATA_LABELS, SCIENCE_METHOD_LABELS,
} from "../shared/scientific-data.js";

const ScientificStatistics = lazy(() => import("./ScientificStatistics.jsx"));
const KnowledgeGraph = lazy(() => import("./KnowledgeGraph.jsx"));

const tabs = [
  ["overview", "Overview"], ["literature", "Literature"], ["chemistry", "Chemistry"],
  ["experimental-data", "Experimental data"], ["figures", "Figures"], ["graphs", "Graphs"],
  ["research-gaps", "Research gaps"], ["limitations", "Limitations"], ["references", "References"],
];
const formatLabel = { jats: "JATS XML", pdf: "PDF", csv: "Dataset", image: "Scientific image" };
const number = new Intl.NumberFormat(undefined, { maximumSignificantDigits: 8 });
const endpoint = (job, measurement) => jobPath(job) + "/measurements/" + encodeURIComponent(measurement);

function OriginalLink({ url, children = "Original source" }) {
  return url ? <a className="science-original" href={url} target="_blank" rel="noopener noreferrer">{children}<ExternalLink size={14} aria-hidden="true" /></a> : null;
}

function EvidenceButton({ onClick, children = "Evidence" }) {
  return <button className="btn science-evidence-button" type="button" onClick={onClick}>
    <Search size={14} aria-hidden="true" /> {children}
  </button>;
}

function FigureImage({ docId, fileId, alt }) {
  const source = useSourceAsset(docId, fileId);
  if (!fileId) return null;
  if (source.error) return <p className="science-hint" role="status">{source.error}</p>;
  return source.url ? <img src={source.url} alt={alt} /> : <p className="science-hint" role="status">Loading image…</p>;
}

export function EvidenceDialog({ entry, onClose, onReview }) {
  const { evidence, reading, jobId, projectId, claim } = entry;
  const [loadFile, setLoadFile] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const location = evidence.location;
  const asset = useSourceAsset(evidence.documentId, loadFile ? location?.fileId : "");
  async function review(status) {
    setBusy(true);
    setError("");
    try {
      const path = claim ? jobPath(jobId) + "/claims/" + encodeURIComponent(claim.id) : endpoint(jobId, reading.id);
      await api(path, { projectId, method: "PATCH", body: JSON.stringify({ status }) });
      onReview();
      onClose();
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }
  return <Modal title="Source evidence" onClose={onClose} wide>
    <div className="modal-body science-evidence">
      <h3>{evidence.title}</h3>
      {evidence.field && <p className="science-hint">{evidence.field}</p>}
      {location && <p className="science-hint">{scientificLocation(location)}</p>}
      {location?.bbox && <p className="science-hint">Page region in points from the upper left · {location.bbox.join(", ")}</p>}
      {evidence.quote && <blockquote>{evidence.quote}</blockquote>}
      {evidence.fileId && <FigureImage docId={evidence.documentId} fileId={evidence.fileId} alt={evidence.label || "Original figure preview"} />}
      <div className="science-actions">
        <OriginalLink url={evidence.url} />
        {!location?.page && evidence.pdf && <OriginalLink url={evidence.pdf}>Open source PDF</OriginalLink>}
        {!loadFile && location?.fileId && <button className="btn" onClick={() => setLoadFile(true)}>
          <FileText size={15} aria-hidden="true" /> Prepare original file
        </button>}
        {loadFile && !asset.url && !asset.error && <span className="science-hint" role="status">Loading authorized source file…</span>}
        {asset.url && <>
          {location.page && <a className="btn" href={asset.url + "#page=" + location.page} target="_blank" rel="noopener noreferrer">
            Open PDF at page {location.page}<ExternalLink size={14} aria-hidden="true" />
          </a>}
          <a className="btn" href={asset.url} download={location.fileName}><Download size={15} aria-hidden="true" /> Download original</a>
        </>}
      </div>
      {asset.error && <p className="science-error" role="alert">{asset.error}</p>}
      {reading && <>
        <dl className="science-evidence-meta">
          <div><dt>Value</dt><dd>{reading.originalValue} {reading.unit}</dd></div>
          <div><dt>Extraction</dt><dd>{SCIENCE_METHOD_LABELS[reading.method]}</dd></div>
          <div><dt>Verification</dt><dd>{SCIENCE_CHECK_LABELS[reading.verificationStatus]}</dd></div>
        </dl>
        {reading.reviewReasons?.map(reason => <p className="science-hint" key={reason}>{reason}</p>)}
        <div className="science-actions">
          {reading.verificationStatus !== "human-verified" && <button className="btn primary" disabled={busy || reading.value === null || !reading.unit}
            onClick={() => review("human-verified")}><Check size={16} aria-hidden="true" /> Confirm source match</button>}
          {reading.verificationStatus !== "rejected" && <button className="btn" disabled={busy} onClick={() => review("rejected")}>Reject extraction</button>}
        </div>
      </>}
      {claim && <div className="science-actions">
        {claim.status !== "human-verified" && <button className="btn primary" disabled={busy} onClick={() => review("human-verified")}><Check size={16} aria-hidden="true" /> Confirm passage support</button>}
        {claim.status !== "rejected" && <button className="btn" disabled={busy} onClick={() => review("rejected")}>Reject claim</button>}
      </div>}
      {error && <p className="science-error" role="alert">{error}</p>}
    </div>
  </Modal>;
}

function where(doc, entry, quote = "") {
  const source = doc.result.source;
  return { documentId: doc.id, title: source.title, url: source.url, location: entry.location, quote };
}

function DocumentItem({ doc, inspect }) {
  const { source, format } = doc.result;
  return <div className="science-document-line">
    <FileText size={19} aria-hidden="true" />
    <div><strong>{doc.title}</strong><small>{formatLabel[format]} · {source.acquisition}</small></div>
    <div className="science-actions">
      <OriginalLink url={source.url} />
      <EvidenceButton onClick={() => inspect({ evidence: where(doc, { location: source }) })}>Source file</EvidenceButton>
    </div>
  </div>;
}

function Overview({ docs, molecules, readings, report }) {
  const counts = [
    ["Sources", docs.length],
    ["Experimental readings", readings.length],
    ["Figure records", docs.reduce((total, doc) => total + doc.result.figures.length, 0)],
    ["Molecular calculations", molecules.length],
  ];
  return <>
    <div className="science-metrics">{counts.map(([label, count]) => <div className="science-card" key={label}><strong>{count}</strong><span>{label}</span></div>)}</div>
    <section className="science-card">
      <h2>Evidence coverage</h2>
      {!docs.length && <p className="science-hint">This workspace item contains a molecular calculation.</p>}
      {docs.map(doc => <div className="science-job-row" key={doc.id}>
        <span><strong>{doc.title}</strong><small>{doc.result.sections.length} sections · {doc.result.tables.length} tables · {doc.result.figures.length} figure records</small></span>
        {report.kind !== "document" && <Link className="btn" to={scientificPath(doc.id, "literature")}>Inspect source</Link>}
      </div>)}
      {report.result.aiCoverage && <p className="science-hint">External AI reviewed {report.result.aiCoverage.passages} excerpts and {report.result.aiCoverage.figures} figure previews. Proposals are listed with their source locations.</p>}
    </section>
  </>;
}

function SourceTable({ table }) {
  const [open, setOpen] = useState(false);
  return <details className="science-collapse" onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>{table.label} <small>{table.rows.length} rows</small></summary>
    {open && <>
      <p className="science-hint">{table.caption || scientificLocation(table.location)}</p>
      <div className="science-table-wrap" tabIndex={0} aria-label={table.label}>
        <table className="science-table">
          {table.headerRows > 0 && <thead>{table.rows.slice(0, table.headerRows).map((row, index) => <tr key={index}>
            {row.map((cell, column) => <th key={column} scope="col">{cell}</th>)}
          </tr>)}</thead>}
          <tbody>{table.rows.slice(table.headerRows).map((row, index) => <tr key={index}>
            {row.map((cell, column) => <td key={column}>{cell}</td>)}
          </tr>)}</tbody>
        </table>
      </div>
    </>}
  </details>;
}

function Literature({ docs, inspect }) {
  if (!docs.length) return <p className="science-empty">This item has no literature sources.</p>;
  return docs.map(doc => <section className="science-card" key={doc.id}>
    <DocumentItem doc={doc} inspect={inspect} />
    {doc.result.sections.map(section => <details key={section.id} className="science-collapse">
      <summary>{section.title}{section.location.page && <small>Page {section.location.page}</small>}</summary>
      <p className="science-passage">{section.text}</p>
      <EvidenceButton onClick={() => inspect({ evidence: where(doc, section, section.text) })}>Section source</EvidenceButton>
    </details>)}
    {doc.result.tables.map(table => <SourceTable key={table.id} table={table} />)}
  </section>);
}

function Chemistry({ molecules }) {
  if (!molecules.length) return <p className="science-empty">Add a completed molecular calculation when you build a report to show structures here.</p>;
  return molecules.map(molecule => {
    const result = molecule.result;
    const source = result.source;
    return <section className="science-card science-molecule" key={molecule.id}>
      <h2>{molecule.title}</h2>
      <div className="science-structure">
        <figure><FigureImage docId={molecule.id} fileId={result.figureId} alt={"RDKit 2D depiction of " + molecule.title} /></figure>
        <div>
          <p className="science-hint">Calculated · RDKit {result.rdkitVersion}</p>
          <dl className="science-evidence-meta">
            <div><dt>Formula</dt><dd>{result.formula}</dd></div>
            <div><dt>Validated SMILES</dt><dd><code>{result.canonicalSmiles}</code></dd></div>
            <div><dt>Structure source</dt><dd>{source.provider} · {source.identity}</dd></div>
          </dl>
          <div className="science-actions">
            <OriginalLink url={source.url} />
            <OriginalLink url={source.chemblId && "https://www.ebi.ac.uk/chembl/explore/compound/" + encodeURIComponent(source.chemblId)}>ChEMBL record</OriginalLink>
          </div>
          <details className="science-collapse"><summary>Input provenance</summary>
            {source.notation && <p className="science-hint">{source.notation}</p>}
            <p><code>{source.smiles}</code></p><p className="science-hint science-digest">SHA-256 {source.digest}</p>
          </details>
        </div>
      </div>
      <table className="science-table">
        <thead><tr><th scope="col">Property</th><th scope="col">Calculated result</th><th scope="col">Method</th></tr></thead>
        <tbody>{result.properties.map(property => <tr key={property.name}>
          <th scope="row">{property.name}</th><td>{number.format(property.value)} {property.unit}</td><td>{property.method}</td>
        </tr>)}</tbody>
      </table>
    </section>;
  });
}

function Pagination({ page, pages, onPage }) {
  if (pages < 2) return null;
  return <div className="science-pages">
    <button className="btn" onClick={() => onPage(page - 1)} disabled={page === 0}>Previous</button>
    <span>Page {page + 1} of {pages}</span>
    <button className="btn" onClick={() => onPage(page + 1)} disabled={page + 1 >= pages}>Next</button>
  </div>;
}

function uncertaintyText(uncertainty) {
  if (!uncertainty) return "";
  return (Object.hasOwn(uncertainty, "value") ? "± " : "") + uncertainty.raw
    + (uncertainty.kind === "unspecified" ? " (type unspecified)" : " " + uncertainty.kind.toUpperCase())
    + (uncertainty.confidenceLevel ? " · " + uncertainty.confidenceLevel : "");
}

function Conditions({ conditions }) {
  return !!conditions.length && <small>{conditions.map(({ name, value }) => name + " " + value).join(" · ")}</small>;
}

function ExperimentalData({ readings, inspect, measurementId }) {
  const [onlyReview, setOnlyReview] = useState(false);
  const [offset, setOffset] = useState(() => Math.max(0, Math.floor(readings.findIndex(row => row.id === measurementId) / 30)));
  const filtered = onlyReview ? readings.filter(row => row.verificationStatus === "needs-review") : readings;
  const pages = Math.ceil(filtered.length / 30);
  const page = Math.max(0, Math.min(offset, pages - 1));
  if (!readings.length) return <p className="science-empty">No numeric observations were mapped. You can still inspect the original tables and source text.</p>;
  return <section className="science-card">
    <div className="science-card-title">
      <h2>Extracted observations</h2>
      <label className="science-check"><input type="checkbox" checked={onlyReview} onChange={event => { setOnlyReview(event.target.checked); setOffset(0); }} /> Needs review only</label>
    </div>
    {measurementId && readings.some(row => row.id === measurementId) && <div className="science-actions">
      <button className="btn" onClick={() => {
        const row = readings.find(item => item.id === measurementId);
        inspect({ evidence: row.evidence, reading: row, jobId: row.jobId });
      }}>Open linked measurement evidence</button>
    </div>}
    {filtered.length ? <div className="science-table-wrap" tabIndex={0} aria-label="Experimental observations">
      <table className="science-table">
        <thead><tr><th scope="col">Metric</th><th scope="col">Original value</th><th scope="col">Uncertainty</th><th scope="col">Provenance</th><th scope="col">Source check</th></tr></thead>
        <tbody>{filtered.slice(page * 30, page * 30 + 30).map(row => <tr key={row.jobId + row.id}>
          <th scope="row">{row.metric}<small>{row.label}</small><Conditions conditions={row.conditions} /></th>
          <td>{row.originalValue} {row.unit}</td>
          <td>{uncertaintyText(row.uncertainty) || "Unspecified"}</td>
          <td>{SCIENCE_DATA_LABELS[row.dataKind]}<small>{SCIENCE_METHOD_LABELS[row.method]}</small></td>
          <td><span className={"science-review " + row.verificationStatus}>{SCIENCE_CHECK_LABELS[row.verificationStatus]}</span>
            <EvidenceButton onClick={() => inspect({ evidence: row.evidence, reading: row, jobId: row.jobId })} /></td>
        </tr>)}</tbody>
      </table>
    </div> : <p className="science-hint">No observations currently need review.</p>}
    <Pagination page={page} pages={pages} onPage={setOffset} />
  </section>;
}

function Figures({ docs, labels, inspect }) {
  const figures = docs.flatMap(doc => doc.result.figures.map(figure => ({ doc, figure })));
  if (!figures.length && !labels.length) return <p className="science-empty">The selected sources contain no extracted figures or captions.</p>;
  return <>
    <div className="science-figures">{figures.map(({ doc, figure }) => <figure className="science-card" key={doc.id + figure.id}>
      <strong>{figure.label}</strong>
      {figure.fileId ? <FigureImage docId={doc.id} fileId={figure.fileId} alt={figure.caption || figure.label} />
        : <div className="science-figure-placeholder">Original image file unavailable</div>}
      <figcaption>{figure.caption || "Caption unavailable"}</figcaption>
      {figure.location.page && <p className="science-hint">Check the crop and caption against the original PDF page.</p>}
      <p className="science-hint">{scientificLocation(figure.location)}</p>
      <EvidenceButton onClick={() => inspect({ evidence: { ...where(doc, figure, figure.caption), fileId: figure.fileId, label: figure.label } })}>Figure source</EvidenceButton>
    </figure>)}</div>
    {!!labels.length && <section className="science-card"><h2>Proposed image transcriptions</h2><p className="science-hint">Compare each proposed label with the image.</p>
      {labels.map(label => <div className="science-job-row" key={label.id}>
        <span><strong>{label.label}</strong><small>{label.evidence.label} · Needs review</small></span>
        <EvidenceButton onClick={() => inspect({ evidence: label.evidence })}>Inspect image</EvidenceButton>
      </div>)}
    </section>}
  </>;
}

function rangeFor(row) {
  const uncertainty = row.uncertainty;
  if (!uncertainty || uncertainty.kind === "unspecified") return null;
  const pair = Object.hasOwn(uncertainty, "value") && Number.isFinite(uncertainty.value) && uncertainty.value >= 0
    ? [row.value - uncertainty.value, row.value + uncertainty.value]
    : [uncertainty.lower, uncertainty.upper];
  return pair.every(Number.isFinite) && pair[0] <= row.value && pair[1] >= row.value ? pair : null;
}

function Graphs({ readings, inspect }) {
  const [choice, select] = useState("");
  const [offset, setOffset] = useState(0);
  const groups = measurementGroups(readings);
  const selected = groups.find(group => group.key === choice) || groups[0];
  if (!selected) return <p className="science-empty">A graph needs a source-matched scalar with an original unit. Inspect any flagged data before plotting it.</p>;
  const values = selected.rows.flatMap(row => [row.value, ...(rangeFor(row) || [])]);
  const min = Math.min(...values), max = Math.max(...values), scale = Math.max(Math.abs(min), Math.abs(max), Number.MIN_VALUE);
  const span = max / scale - min / scale;
  const position = value => {
    if (min === max) return 50;
    const fraction = span ? (value / scale - min / scale) / span : (value - min) / (max - min);
    return 5 + 90 * Math.min(1, Math.max(0, fraction));
  };
  const pages = Math.ceil(selected.rows.length / 18);
  const page = Math.min(offset, pages - 1);
  const rows = selected.rows.slice(18 * page, 18 * page + 18);
  return <section className="science-card science-graph">
    <label className="field-label">Observation group
      <select value={selected.key} onChange={event => { select(event.target.value); setOffset(0); }}>
        {groups.map(group => <option key={group.key} value={group.key}>
          {group.metric} ({group.unit}) · {SCIENCE_DATA_LABELS[group.dataKind]}
          {group.conditions.length ? " · " + group.conditions.map(({ name, value }) => name + " " + value).join(", ") : ""}
        </option>)}
      </select>
    </label>
    <h2>{selected.metric} <span className="science-hint">({selected.unit})</span></h2>
    <p className="science-hint">Each point opens its source. Whiskers show reported uncertainty where a compatible range was supplied.</p>
    <div className={"science-axis" + (min === max ? " single" : "")}>
      <span>{number.format(min)}</span>{min !== max && <span>{number.format(max)}</span>}
    </div>
    <div className="science-points">
      {rows.map(row => {
        const range = rangeFor(row);
        const label = row.label + " · " + row.evidence.title;
        return <div className="science-point-row" key={row.jobId + row.id}>
          <div className="science-point-label"><strong>{row.label}</strong><small>{row.evidence.title}</small></div>
          <div className="science-point-scale">
            {range && <span className="science-whisker" aria-hidden="true" style={{ left: position(range[0]) + "%", width: position(range[1]) - position(range[0]) + "%" }} />}
            <button type="button" className="science-point" style={{ left: position(row.value) + "%" }}
              aria-label={label + " · " + row.originalValue + " " + row.unit + " · View evidence"}
              title={label + " · " + row.originalValue + " " + row.unit}
              onClick={() => inspect({ evidence: row.evidence, reading: row, jobId: row.jobId })}><span aria-hidden="true" /></button>
          </div>
          <strong className="science-point-value">{row.originalValue}</strong>
        </div>;
      })}
    </div>
    <Pagination page={page} pages={pages} onPage={setOffset} />
  </section>;
}

function Gaps({ docs, readings }) {
  const missing = docs.filter(doc => !doc.result.measurements.some(row => row.value !== null));
  const review = readings.filter(row => row.verificationStatus === "needs-review");
  return <section className="science-card"><h2>Gaps in the selected evidence</h2>
    <p className="science-hint">These checks describe the material in this report.</p>
    <ul className="science-list">
      {missing.map(doc => <li key={doc.id}><Link to={scientificPath(doc.id, "literature")}>{doc.title}</Link> has no mapped numeric observations.</li>)}
      {!!review.length && <li>{review.length} observations need a source check. Open Experimental data and filter by review status.</li>}
      {!!readings.some(row => !row.conditions.length) && <li>Some observations have no structured study conditions. Check the source context before comparing them.</li>}
      {!missing.length && !review.length && !readings.some(row => !row.conditions.length) && <li>Check study design and applicability in the original sources before drawing conclusions.</li>}
    </ul>
  </section>;
}

function Limitations({ docs, report }) {
  return <section className="science-card"><h2>Extraction limits</h2>
    <ul className="science-list">
      <li>Source matching checks where a value came from. Scientific interpretation depends on the original study and its methods.</li>
      {docs.map(doc => doc.result.warnings.map((warning, index) => <li key={doc.id + index}>
        <Link to={scientificPath(doc.id, "literature")}>{doc.title}</Link> · {warning}
      </li>))}
      {report.kind === "report" && report.result.warnings.map(warning => <li key={warning}>{warning}</li>)}
      <li>Charts retain the original units and show individual values. Compare methods and conditions before using them together.</li>
    </ul>
  </section>;
}

function References({ docs, molecules, inspect }) {
  return <section className="science-card"><h2>Sources in this report</h2>
    {docs.map(doc => <div key={doc.id}>
      <DocumentItem doc={doc} inspect={inspect} />
      {doc.result.source.doi && <p className="science-hint">DOI {doc.result.source.doi}</p>}
      {doc.result.source.licenseUrl && <OriginalLink url={doc.result.source.licenseUrl}>Source license</OriginalLink>}
      {!!doc.result.references?.length && <details className="science-collapse"><summary>References cited in this article</summary>
        <ol className="science-list">{doc.result.references.map(reference => <li key={reference.id}>
          {reference.text} <OriginalLink url={reference.url}>DOI</OriginalLink>
          <EvidenceButton onClick={() => inspect({ evidence: where(doc, reference, reference.text) })}>Citation location</EvidenceButton>
        </li>)}</ol>
      </details>}
    </div>)}
    {molecules.map(molecule => <div key={molecule.id} className="science-document-line">
      <div><strong>{molecule.title}</strong><small>{molecule.result.source.provider} · {molecule.result.source.identity}</small></div>
      <OriginalLink url={molecule.result.source.url} />
    </div>)}
  </section>;
}

function useReportItems(job, refresh) {
  const [state, setState] = useState({ id: "", docs: [], molecules: [], error: "" });
  useEffect(() => {
    if (job.kind !== "report") return;
    const controller = new AbortController();
    const fetchItems = ids => Promise.all(ids.map(id => api(jobPath(id), { signal: controller.signal, projectId: job.projectId })));
    Promise.all([fetchItems(job.documentIds), fetchItems(job.moleculeIds)])
      .then(([docs, molecules]) => { if (!controller.signal.aborted) setState({ id: job.id, docs, molecules, error: "" }); })
      .catch(error => { if (!controller.signal.aborted) setState({ id: job.id, docs: [], molecules: [], error: error.message }); });
    return () => controller.abort();
  }, [job.id, job.kind, job.projectId, job.documentIds.join("|"), job.moleculeIds.join("|"), refresh]);
  if (job.kind === "document") return { id: job.id, docs: [job], molecules: [], error: "" };
  if (job.kind === "molecule") return { id: job.id, docs: [], molecules: [job], error: "" };
  return state;
}

export function ReportOutput({ job, onReview }) {
  const [params, setParams] = useSearchParams();
  const available = job.kind === "report" ? [
    ["overview", "Overview"], ["intelligence", "Research intelligence"], ["figure-intelligence", "Figure Intelligence"],
    ...tabs.slice(1, 4), ["statistics", "Statistics"], ["knowledge-graph", "Knowledge Graph"], ...tabs.slice(4),
  ] : tabs;
  const defaultTab = job.kind === "molecule" ? "chemistry" : "overview";
  const tab = available.some(([id]) => id === params.get("tab")) ? params.get("tab") : defaultTab;
  const [entry, inspect] = useState(null);
  const [refresh, setRefresh] = useState(0);
  const [exporting, setExporting] = useState(false);
  const [exportNote, setExportNote] = useState("");
  const items = useReportItems(job, refresh);
  if (items.id !== job.id) return <p role="status" className="science-hint">Loading linked sources…</p>;
  if (items.error) return <div className="science-error" role="alert">{items.error} <button className="btn" onClick={() => setRefresh(value => value + 1)}>Retry sources</button></div>;
  const { docs, molecules } = items;
  const readings = [...docs, ...(job.kind === "report" ? [job] : [])]
    .flatMap(item => item.result.measurements.map(row => ({ ...row, jobId: item.id })));
  async function exportReport() {
    setExporting(true);
    setExportNote("");
    const report = { job, documents: docs, molecules, measurements: readings };
    if (job.kind === "report") {
      try {
        const { jobs } = await api(jobPath(job.id) + "/figures", { projectId: job.projectId });
        report.verifiedFigureStructures = jobs.flatMap(figure => figure.attachments.map(structure =>
          ({ ...structure, evidence: figure.source, figureJobId: figure.id })));
      } catch {
        report.figureEvidenceStatus = "unavailable-at-export";
        setExportNote("Core report exported. Figure evidence was unavailable. Export again to include it.");
      }
    }
    download("scientific-report.json", JSON.stringify(report, null, 2), "application/json");
    setExporting(false);
  }
  const sections = {
    overview: <><Overview docs={docs} molecules={molecules} readings={readings} report={job} />
      {!!job.usage?.length && <section className="science-card"><h2>AI usage</h2><ScientificUsage usage={job.usage} /></section>}</>,
    intelligence: <IntelligenceLauncher report={job} />,
    "figure-intelligence": <FigureGallery report={job} docs={docs} />,
    literature: <Literature docs={docs} inspect={inspect} />,
    chemistry: <><Chemistry molecules={molecules} />{job.kind === "report" && <AttachedFigureStructures report={job} />}</>,
    "experimental-data": <ExperimentalData readings={readings} inspect={inspect} measurementId={params.get("measurement")} />,
    statistics: <Suspense fallback={<p className="science-hint" role="status">Loading statistics…</p>}>
      <ScientificStatistics key={job.id} report={job} docs={docs} />
    </Suspense>,
    "knowledge-graph": <Suspense fallback={<p className="science-hint" role="status">Loading Knowledge Graph…</p>}>
      <KnowledgeGraph key={job.id} report={job} inspect={evidence => inspect({ evidence })} />
    </Suspense>,
    figures: <Figures docs={docs} labels={job.result.figureLabels || []} inspect={inspect} />,
    graphs: <Graphs readings={readings} inspect={inspect} />,
    "research-gaps": <Gaps docs={docs} readings={readings} />,
    limitations: <Limitations docs={docs} report={job} />,
    references: <References docs={docs} molecules={molecules} inspect={inspect} />,
  };
  return <>
    <div className="science-actions science-exports">
      {!!readings.length && <button className="btn" onClick={() => download("scientific-measurements.csv", scientificMeasurementCsv(readings), "text/csv;charset=utf-8")}><Download size={16} aria-hidden="true" /> Export CSV</button>}
      <button className="btn" onClick={exportReport} disabled={exporting}><Download size={16} aria-hidden="true" />{exporting ? "Exporting…" : "Export JSON"}</button>
    </div>
    {exportNote && <p className="science-hint" role="status">{exportNote}</p>}
    <ScienceTabs tabs={available} active={tab} onChange={id => setParams({ job: job.id, tab: id })} label="Scientific report sections">{sections[tab]}</ScienceTabs>
    {entry && <EvidenceDialog entry={entry} onClose={() => inspect(null)} onReview={() => { setRefresh(value => value + 1); onReview(); }} />}
  </>;
}
