import { getWorkspaceToken } from "./workspace-scope.js";
import React, { lazy, Suspense, useEffect, useRef, useState } from "react";
import { ArrowRight, Download, ExternalLink, FlaskConical, ImageOff, ScanLine } from "lucide-react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { FIGURE_CLASSES } from "../shared/scientific-vision.js";
import { scientificLocation, SCIENCE_CHECK_LABELS } from "../shared/scientific-data.js";
import { api, download } from "./lib.js";
import { jobPath, pendingJobs, scienceFile, scientificPath, useScienceQuery, useSourceAsset } from "./scientific-client.js";
import { ScienceTabs } from "./ScienceTabs.jsx";
import FigureDigitizer, { sourceClick } from "./FigureDigitizer.jsx";
import ErrorBoundary from "./ErrorBoundary.jsx";
import "./scientific-vision.css";

const Sketcher = lazy(() => import("./MoleculeSketcher.jsx"));
const date = value => new Date(value).toLocaleString();
const basename = "vision-original";
const legend = {
  "unclear-legend": "Legend is unclear", "limited-resolution": "Limited image resolution",
  "multiple-panels": "Multiple panels may be present", "caption-missing": "No linked caption",
  "layout-uncertain": "Layout requires review",
};
const send = (path, projectId, body, method = "POST", signal) => api(path, { projectId, method, body: JSON.stringify(body), signal });
const pct = number => String(Number((number * 100).toFixed(4)));

function figureChoice(doc) {
  return doc && (doc.result.figures.length || doc.files.some(file => file.mediaType === "application/pdf"));
}
function ClassSelect({ value, onChange, fallback = "Use the source classification" }) {
  return <label className="field-label">Figure type<select value={value} onChange={event => onChange(event.target.value)}>
    <option value="">{fallback}</option>
    {Object.entries(FIGURE_CLASSES).map(([type, name]) => <option key={type} value={type}>{name}</option>)}
  </select></label>;
}

function RegionPreview({ report, doc, pdf, page, cancel, receive }) {
  useEffect(() => {
    const controller = new AbortController();
    let url;
    const header = report.projectId ? { "X-Research-Project": report.projectId } : {};
    fetch(jobPath(report.id) + "/figure-preview", {
      method: "POST", signal: controller.signal,
      headers: { ...header, "Content-Type": "application/json", "X-Workspace-Token": getWorkspaceToken() || "" },
      body: JSON.stringify({ documentId: doc.id, fileId: pdf.id, page }),
    }).then(async response => {
      if (!response.ok) throw Error((await response.json()).error || "The PDF page could not be rendered.");
      const img = await response.blob();
      if (controller.signal.aborted) return;
      url = URL.createObjectURL(img);
      receive({ url, count: response.headers.get("X-Figure-Page-Count") });
    }).catch(error => { if (!controller.signal.aborted) receive({ error: error.message }); });
    return () => { controller.abort(); if (url) URL.revokeObjectURL(url); };
  }, [report.id, report.projectId, doc.id, pdf.id, page, receive]);
  return <button className="btn" type="button" onClick={cancel}>Close preview</button>;
}

function FigureThumbnail({ doc, figure, active, select }) {
  const preview = useSourceAsset(doc.id, figure.fileId);
  return <button className="vision-thumbnail" type="button" aria-pressed={active} onClick={select}>
    <span className="vision-thumbnail-image">{preview.url ? <img src={preview.url} alt="" /> : <ImageOff size={20} aria-hidden="true" />}</span>
    <strong>{figure.label}</strong>
    <small>{figure.location.page ? "Page " + figure.location.page : FIGURE_CLASSES[figure.classification?.kind] || "Source image"}</small>
  </button>;
}

function FigureSourceForm({ report, doc, onOpen }) {
  const pdfs = doc.files.filter(file => file.mediaType === "application/pdf");
  const [fig, setFigure] = useState(doc.result.figures[0]?.id || "");
  const selected = doc.result.figures.find(item => item.id === fig);
  const [pdfId, setPdfId] = useState(pdfs[0]?.id || "");
  const pdf = pdfs.find(file => file.id === (selected?.location.page ? selected.location.fileId : pdfId));
  const [galleryPage, setGalleryPage] = useState(0);
  const [cropRequested, setCrop] = useState(false);
  const crop = cropRequested || !selected?.fileId;
  const [page, setPage] = useState(selected?.location.page || 1);
  const [previewPage, setPreviewPage] = useState(null);
  const [preview, setPreview] = useState(null);
  const [corner, setCorner] = useState(null);
  const [bounds, setBounds] = useState(["", "", "", ""]);
  const [kind, setKind] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const image = useSourceAsset(doc.id, !crop ? selected?.fileId : "");
  function resetPreview() { setPreviewPage(null); setPreview(null); setCorner(null); setBounds(["", "", "", ""]); }
  function selectFigure(figure) {
    setFigure(figure?.id || "");
    setPage(figure?.location.page || 1);
    setCrop(false);
    setKind("");
    resetPreview();
  }
  function pick(event) {
    const point = sourceClick(event);
    if (!corner) {
      setCorner(point);
      setBounds(["", "", "", ""]);
      return;
    }
    setBounds([Math.min(corner.x, point.x), Math.min(corner.y, point.y), Math.max(corner.x, point.x), Math.max(corner.y, point.y)].map(pct));
    setCorner(null);
  }
  async function submit(event) {
    event.preventDefault();
    setError("");
    setBusy(true);
    try {
      const result = await send(jobPath(report.id) + "/figures", report.projectId, {
        documentId: doc.id, figureId: selected?.id || "", classification: kind,
        ...(crop ? { fileId: pdf?.id, page: Number(page), region: bounds.map(value => Number(value) / 100) } : {}),
      });
      onOpen(result);
    } catch (failure) { setError(failure.message); }
    finally { setBusy(false); }
  }
  const available = crop ? pdf && bounds.every(value => value !== "") : selected?.fileId;
  const rect = bounds.every(value => value !== "") ? bounds.map(Number) : null;
  const first = galleryPage * 6;
  const figures = doc.result.figures;
  return <form className="science-form vision-stack" onSubmit={submit}>
    {figures.length > 0 && <div className="vision-stack" role="group" aria-label="Figures in this source">
      <div className="vision-gallery">{figures.slice(first, first + 6).map(figure => <FigureThumbnail key={figure.id}
        doc={doc} figure={figure} active={fig === figure.id} select={() => selectFigure(figure)} />)}</div>
      {figures.length > 6 && <div className="science-actions">
        <button className="btn" type="button" disabled={!galleryPage} onClick={() => setGalleryPage(galleryPage - 1)}>Previous figures</button>
        <span role="status">{first + 1}–{Math.min(first + 6, figures.length)} of {figures.length}</span>
        <button className="btn" type="button" disabled={first + 6 >= figures.length} onClick={() => setGalleryPage(galleryPage + 1)}>Next figures</button>
      </div>}
    </div>}
    {pdfs.length > 0 && figures.length > 0 && <button className="btn vision-start" type="button" aria-pressed={!fig}
      onClick={() => selectFigure(null)}>Select an uncatalogued PDF region</button>}
    {selected?.caption && <p className="science-hint">{selected.caption}</p>}
    {selected?.classification && <p className="science-hint">Caption suggests {FIGURE_CLASSES[selected.classification.kind] || "Other illustration"}.</p>}
    <ClassSelect value={kind} onChange={setKind} />
    {pdf && selected?.fileId && <label className="science-check"><input type="checkbox" checked={cropRequested} onChange={event => {
      setCrop(event.target.checked); resetPreview();
    }} /> Select a region from the original PDF</label>}
    {image.url && <img className="vision-preview" src={image.url} alt={selected?.label || "Source figure"} />}
    {image.error && <p className="science-error" role="alert">{image.error}</p>}
    {crop && pdf && <>
      <div className="science-actions">
        {pdfs.length > 1 && !selected?.location.page && <label className="field-label">Original PDF<select value={pdfId}
          onChange={event => { setPdfId(event.target.value); resetPreview(); }}>
          {pdfs.map(file => <option key={file.id} value={file.id}>{file.name}</option>)}
        </select></label>}
        <label className="field-label">PDF page<input required type="number" min="1" max="60" value={page} onChange={event => { setPage(event.target.value); resetPreview(); }} /></label>
        {!previewPage ? <button className="btn" type="button" disabled={!Number.isInteger(Number(page)) || Number(page) < 1 || Number(page) > 60}
          onClick={() => setPreviewPage(Number(page))}>Load page preview</button>
          : <RegionPreview report={report} doc={doc} pdf={pdf} page={previewPage} receive={setPreview} cancel={resetPreview} />}
      </div>
      {previewPage && !preview && <p className="science-hint" role="status">Rendering page…</p>}
      {preview?.error && <p className="science-error" role="alert">{preview.error}</p>}
      {preview?.url && <>
        <p className="science-hint" role="status">{corner ? "Select the opposite corner." : "Select two opposite corners, or enter the crop coordinates."} Page {page} of {preview.count}.</p>
        <div className="vision-map"><img src={preview.url} alt={"Original PDF page " + page} />
          <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true" onClick={pick}>
            {corner && <circle className="vision-anchor" cx={pct(corner.x)} cy={pct(corner.y)} r="1" />}
            {rect && <rect className="vision-region" x={rect[0]} y={rect[1]} width={Math.max(0, rect[2] - rect[0])} height={Math.max(0, rect[3] - rect[1])} />}
          </svg></div>
      </>}
      <div className="vision-fields vision-four">{["Left", "Top", "Right", "Bottom"].map((label, i) => <label className="field-label" key={label}>
        {label} (%)<input type="number" required step="any" min="0" max="100" value={bounds[i]} onChange={event =>
          setBounds(values => values.map((value, index) => i === index ? event.target.value : value))} />
      </label>)}</div>
    </>}
    {crop && !pdf && <p className="science-hint">Choose an attached image or a PDF for this report.</p>}
    {error && <p className="science-error" role="alert">{error}</p>}
    <button className="btn primary" disabled={!available || busy}>{busy ? "Opening…" : "Open figure intelligence"} <ArrowRight size={16} aria-hidden="true" /></button>
  </form>;
}

export function FigureAttachments({ runs }) {
  const structures = runs.flatMap(run => (run.attachments || []).map(structure => ({ ...structure, run })));
  return <section className="science-card vision-stack"><h2><FlaskConical size={18} aria-hidden="true" /> Verified figure structures</h2>
    {!structures.length && <p className="science-hint">Confirm a source match and add the structure from Figure Intelligence.</p>}
    {structures.map(item => <div className="science-document-line" key={item.run.id + item.id}>
      <div><strong>{item.label} · {item.formula}</strong><small>{item.isomericSmiles}</small>
        <small>{item.run.source?.label} · {scientificLocation(item.run.source?.location)}</small></div>
      <Link className="btn" to={scientificPath(item.run.id, "structures")}>View structure</Link>
    </div>)}
  </section>;
}

export function AttachedFigureStructures({ report }) {
  const data = useScienceQuery(jobPath(report.id) + "/figures", report.projectId, 0);
  return data.data?.jobs?.some(job => job.attachments.length) ? <FigureAttachments runs={data.data.jobs} /> : null;
}

export function FigureGallery({ report, docs }) {
  const navigate = useNavigate();
  const choices = docs.filter(figureChoice);
  const [document, setDocument] = useState(choices[0]?.id || "");
  const doc = choices.find(item => item.id === document);
  const runs = useScienceQuery(jobPath(report.id) + "/figures", report.projectId, 0, pendingJobs);
  return <>
    <section className="science-card vision-stack">
      <h2><ScanLine size={18} aria-hidden="true" /> Figure Intelligence</h2>
      {doc ? <>
        <label className="field-label">Report source <select value={document} onChange={event => setDocument(event.target.value)}>
          {choices.map(item => <option value={item.id} key={item.id}>{item.title}</option>)}</select></label>
        <FigureSourceForm key={doc.id} report={report} doc={doc} onOpen={job => navigate(scientificPath(job.id))} />
      </> : <p className="science-hint">Attach a document with figures, an authorized image, or a PDF to use this workspace.</p>}
    </section>
    <section className="science-card science-jobs">
      <h2>Figure review queue</h2>
      {runs.error && <p className="science-error" role="alert">{runs.error}</p>}
      {!runs.error && !runs.data && <p className="science-hint" role="status">Loading figure jobs…</p>}
      {runs.data?.jobs.length === 0 && <p className="science-hint">Opened figures and analysis jobs will appear here.</p>}
      <ul>{runs.data?.jobs.map(job => <li key={job.id}><Link className="science-job-row" to={scientificPath(job.id)}>
        <span><strong>{job.title}</strong><small>{job.stage}{job.attachments.length ? " · " + job.attachments.length + " verified structures" : ""}
          {job.source?.location?.page ? " · PDF page " + job.source.location.page : ""}</small></span>
        <ArrowRight size={16} aria-hidden="true" />
      </Link></li>)}</ul>
    </section>
    {runs.data && <FigureAttachments runs={runs.data.jobs} />}
  </>;
}

function FigureActions({ job, availability, image }) {
  const navigate = useNavigate();
  const fresh = useRef("");
  const [type, setType] = useState(job.result.classification.kind);
  const [mode, setMode] = useState("prepare");
  const [segments, setSegments] = useState("single");
  const [manual, setManual] = useState("");
  const [corner, setCorner] = useState(null);
  const [consent, setConsent] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const chemical = ["chemical-structure", "multi-compound"].includes(type);
  function pickRegion(event) {
    const point = sourceClick(event);
    if (!corner) { setCorner(point); return; }
    const row = [Math.min(corner.x, point.x), Math.min(corner.y, point.y), Math.max(corner.x, point.x), Math.max(corner.y, point.y)].map(pct);
    if (manual.trim().split(/\n+/).filter(Boolean).length < 6) setManual(value => [value.trim(), row.join(", ")].filter(Boolean).join("\n"));
    setCorner(null);
  }
  async function run(event) {
    event.preventDefault(); setBusy(true); setError("");
    try {
      const regions = segments === "manual" && mode === "recognize"
        ? manual.trim().split(/\n+/).map(row => row.split(",").map(value => value.trim() ? Number(value) / 100 : NaN)) : [];
      const next = await send(jobPath(job.reportId) + "/figures", job.projectId, {
        documentId: job.sourceDocumentId, figureId: job.selection.figureId, ...job.selection.crop,
        classification: type, mode, segmentation: segments, regions, shareWithAi: consent,
        ...(job.figureMode === mode && mode !== "prepare" ? { fresh: fresh.current ||= crypto.randomUUID() } : {}),
      });
      navigate(scientificPath(next.id, mode === "recognize" ? "structures" : mode === "interpret" ? "interpretation" : undefined));
    } catch (failure) { setError(failure.message); }
    finally { setBusy(false); }
  }
  return <form className="science-card science-form" onSubmit={run}>
    <h2>Process this figure</h2>
    <ClassSelect value={type} onChange={setType} fallback="Choose a type" />
    <label className="field-label">Action<select value={mode} onChange={event => { setMode(event.target.value); setConsent(false); }}>
      <option value="prepare">Save figure type</option><option value="recognize" disabled={!chemical || !!job.result.restrictions}>Recognize 2D structures</option>
      <option value="interpret">Interpret layout and caption</option>
    </select></label>
    {mode === "recognize" && <>
      {!availability?.recognition && <p className="science-hint">Automatic recognition needs the optional CPU worker. The structure editor is available below.</p>}
      <label className="field-label">Compound regions <select value={segments} onChange={event => setSegments(event.target.value)}>
        <option value="single">One 2D structure</option><option value="panels">Split whitespace-separated panels</option><option value="manual">Enter each region</option>
      </select></label>
      {segments === "manual" && <>
        {image && <><p className="science-hint" role="status">{corner ? "Select the opposite corner." : "Select two corners per structure. Keep surrounding names outside the crop."}</p>
          <div className="vision-map"><img src={image} alt="Original figure for selecting compound regions" />
            <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true" onClick={pickRegion}>
              {corner && <circle className="vision-anchor" cx={pct(corner.x)} cy={pct(corner.y)} r="1" />}
              {manual.trim().split(/\n+/).map((line, i) => {
                const [x, y, x2, y2] = line.split(",").map(Number);
                return x < x2 && y < y2 ? <rect className="vision-region" key={i} x={x} y={y} width={x2 - x} height={y2 - y} /> : null;
              })}
            </svg>
          </div></>}
        <label className="field-label">Regions as left, top, right, bottom (%)<textarea maxLength={400} required
          rows={3} value={manual} onChange={event => setManual(event.target.value)} placeholder="One region per line" /></label>
      </>}
    </>}
    {mode === "interpret" && <>
      {!availability?.interpretation && <p className="science-hint">Configure the native AI connection to interpret figures.</p>}
      <label className="science-check"><input type="checkbox" checked={consent} onChange={event => setConsent(event.target.checked)} />
        Allow Google to receive this figure, its caption and linked excerpts for this run.</label>
    </>}
    {error && <p className="science-error" role="alert">{error}</p>}
    <button className="btn primary" disabled={busy || !type || (mode === "recognize" && (!chemical || !availability?.recognition)) || (mode === "interpret" && (!consent || !availability?.interpretation))}>
      {busy ? "Starting…" : mode === "prepare" ? "Save figure type" : mode === "recognize" ? "Generate candidates" : "Interpret figure"}
    </button>
  </form>;
}

function StructureEditor({ job, initial, suggested, onSaved }) {
  const [smiles, setSmiles] = useState(initial?.inputSmiles || suggested?.smiles || "");
  const [label, setLabel] = useState(initial?.label || suggested?.label || "");
  const [note, setNote] = useState("");
  const [stereo, setStereo] = useState(false);
  const [verify, setVerify] = useState(false);
  const [attach, setAttach] = useState(true);
  const [lookup, setLookup] = useState(false);
  const [sketch, setSketch] = useState(false);
  const [comparison, setComparison] = useState("");
  const [similarity, setSimilarity] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function request(action) {
    setBusy(true); setError("");
    try {
      if (action === "compare") {
        const result = await send(jobPath(job.id) + "/structure-comparison", job.projectId, { structureId: initial.id, comparisonSmiles: comparison.trim() });
        setSimilarity(result);
      } else {
        const data = await send(jobPath(job.id) + "/structures", job.projectId, {
          revision: job.revision, structureId: initial?.id || suggested?.id, label, smiles: smiles.trim(), note, lookup, attach,
          status: action === "reject" ? "rejected" : verify ? "human-verified" : "needs-review",
          confirmSource: verify, confirmUnassigned: stereo,
        }, "PATCH");
        onSaved(data);
      }
    } catch (failure) { setError(failure.message); }
    finally { setBusy(false); }
  }
  async function exportStructure(extension) {
    setError("");
    try {
      const blob = await scienceFile(job.id, "structure-" + initial.id + "." + extension);
      download("molecular-structure." + extension, await blob.text(), blob.type);
    } catch (failure) { setError(failure.message); }
  }
  const molecule = initial?.molecule;
  return <section className="science-card vision-stack">
    <h2>Structure editor</h2>
    {molecule && <div>
      <div><strong>{molecule.formula} · {SCIENCE_CHECK_LABELS[initial.verification]}</strong><dl className="vision-meta">
        <dt>Canonical connectivity</dt><dd><code>{molecule.connectivitySmiles}</code></dd>
        <dt>Isomeric SMILES</dt><dd><code>{molecule.isomericSmiles}</code></dd>
        <dt>InChI</dt><dd><code>{molecule.inchi || "Unavailable"}</code></dd>
        <dt>InChIKey</dt><dd><code>{molecule.inchiKey || "Unavailable"}</code></dd>
        <dt>Stereochemistry</dt><dd>{molecule.stereochemistry.specified} specified · {molecule.stereochemistry.unassigned} unresolved</dd>
      </dl></div>
    </div>}
    {molecule && <details><summary>Molecular properties and functional groups</summary>
      <ul>{molecule.properties.map(item => <li key={item.name}>{item.name} · {item.value} {item.unit}</li>)}</ul>
      <p>{molecule.functionalGroups.map(item => item.name + " (" + item.count + ")").join(" · ") || "No motifs from the inspection list were identified."}</p>
    </details>}
    {initial?.registry && <div className="vision-supplement"><strong>PubChem and ChEMBL identity lookup</strong>
      {!initial.registry.records.length && <p className="science-hint">{initial.registry.status === "unavailable" ? "Registry lookup was unavailable." : "No exact InChIKey match was returned."}</p>}
      <ul>{initial.registry.records.map(record => <li key={record.cid}>{record.title} · <a href={"https://pubchem.ncbi.nlm.nih.gov/compound/" + record.cid} target="_blank" rel="noreferrer">PubChem CID {record.cid}</a>
        {record.chemblId && <> · <a href={"https://www.ebi.ac.uk/chembl/explore/compound/" + record.chemblId} target="_blank" rel="noreferrer">{record.chemblId}</a></>}</li>)}</ul>
    </div>}
    <button className="btn vision-start" type="button" onClick={() => setSketch(value => !value)}>
      {sketch ? "Close drawing editor" : "Open drawing editor"}
    </button>
    {sketch && <ErrorBoundary fallback={<p role="alert" className="science-error">The drawing editor could not load. You can edit the SMILES below.</p>}>
      <Suspense fallback={<p role="status">Loading the standalone drawing editor…</p>}>
        <Sketcher initial={smiles} onApply={value => { setSmiles(value); setVerify(false); setStereo(false); }} />
      </Suspense>
    </ErrorBoundary>}
    <form className="science-form" onSubmit={event => { event.preventDefault(); void request("save"); }}>
      <div className="vision-fields"><label className="field-label">Structure label<input value={label} maxLength={120} onChange={event => setLabel(event.target.value)} /></label>
        <label className="field-label">Small-molecule SMILES<input value={smiles} maxLength={1200} required onChange={event => { setSmiles(event.target.value); setVerify(false); setStereo(false); }} /></label></div>
      <label className="field-label">Review note<input value={note} maxLength={500} onChange={event => setNote(event.target.value)} /></label>
      <label className="science-check"><input type="checkbox" checked={lookup} onChange={event => setLookup(event.target.checked)} /> Look up this InChIKey in PubChem and ChEMBL</label>
      <label className="science-check"><input type="checkbox" checked={verify} disabled={!!job.result.restrictions} onChange={event => setVerify(event.target.checked)} />
        I checked connectivity and visible stereochemistry against the figure.</label>
      {verify && <>
        <label className="science-check"><input type="checkbox" checked={stereo} onChange={event => setStereo(event.target.checked)} /> Any unresolved stereo assignments are unspecified in the source.</label>
        <label className="science-check"><input type="checkbox" checked={attach} onChange={event => setAttach(event.target.checked)} /> Add this verified structure to the report.</label>
      </>}
      <div className="science-actions"><button className="btn primary" disabled={busy || !smiles.trim()}>{busy ? "Checking…" : verify ? "Save verified structure" : "Validate and save draft"}</button>
        {initial && initial.verification !== "rejected" && <button className="btn" type="button" disabled={busy} onClick={() => request("reject")}>Reject this structure</button>}
      </div>
    </form>
    {initial && <div className="vision-stack">
      <div className="vision-fields"><label className="field-label">Compare with SMILES<input value={comparison} maxLength={1200} onChange={event => { setComparison(event.target.value); setSimilarity(null); }} /></label></div>
      <div className="science-actions"><button className="btn" disabled={busy || !comparison.trim()} onClick={() => request("compare")}>Compare similarity</button>
        <button className="btn" onClick={() => exportStructure("mol")}>MOL</button><button className="btn" onClick={() => exportStructure("sdf")}>SDF</button></div>
      {similarity && <p className="science-hint" role="status">{similarity.method} · {similarity.similarity.toFixed(4)}</p>}
    </div>}
    {error && <p className="science-error" role="alert">{error}</p>}
  </section>;
}

function StructureList({ job, image, onSaved }) {
  const { candidates, structures, source } = job.result;
  const [chosen, choose] = useState(structures[0]?.id || candidates[0]?.id || "");
  const selected = structures.find(item => item.id === chosen);
  const raw = candidates.find(item => item.id === chosen);
  const bounds = selected?.bounds || raw?.bounds;
  const rendered = useSourceAsset(job.id, selected ? "structure-" + selected.id : "", job.revision);
  return <>
    <section className="science-card vision-stack"><h2>Source and reconstruction</h2>
      <div className="vision-structure-record">
      {image && <figure><div className="vision-map"><img src={image} alt={source.caption || source.label} />
        {bounds && <svg viewBox={"0 0 " + source.dimensions.width + " " + source.dimensions.height} aria-hidden="true">
          <rect className="vision-region" x={bounds[0]} y={bounds[1]} width={bounds[2] - bounds[0]} height={bounds[3] - bounds[1]} />
          {raw?.inputBounds && raw.inputBounds[3] !== bounds[3] && <rect className="vision-model-crop"
            x={raw.inputBounds[0]} y={raw.inputBounds[1]} width={raw.inputBounds[2] - raw.inputBounds[0]} height={raw.inputBounds[3] - raw.inputBounds[1]} />}
        </svg>}</div><figcaption>Original figure {source.number || ""}</figcaption></figure>}
      {rendered.url && <figure><img src={rendered.url} alt="RDKit reconstruction from the current revision" /><figcaption>RDKit reconstruction</figcaption></figure>}
      {rendered.error && <p className="science-error" role="alert">{rendered.error}</p>}
      </div>
      {job.result.recognition && <p className="science-hint">{job.result.recognition.engine} · {job.result.recognition.segmentation} segmentation</p>}
      {job.result.restrictions && <p className="science-hint">{job.result.restrictions}</p>}
      <div className="science-actions">
        {[...new Map([...candidates, ...structures].map(item => [item.id, item])).values()].map(item => <button className="btn" key={item.id}
          aria-pressed={item.id === chosen} onClick={() => choose(item.id)}>{item.label} · {SCIENCE_CHECK_LABELS[item.verification] || "Needs review"}</button>)}
        <button className="btn" aria-pressed={!chosen} onClick={() => choose("")}>New structure</button>
      </div>
      {raw && <p className="science-hint">{raw.note}{raw.meanTokenConfidence != null && " Mean token confidence " + raw.meanTokenConfidence.toFixed(2) + "."}</p>}
    </section>
    <StructureEditor key={chosen + "/" + job.revision} job={job} initial={selected} suggested={raw} onSaved={next => {
      if (!selected) choose(next.result.structures.at(-1)?.id || "");
      onSaved(next);
    }} />
  </>;
}

function Interpretation({ result, inspect }) {
  return <section className="science-card vision-stack"><h2>Figure interpretation</h2>
    {!result.interpretation ? <p className="science-hint">Choose Interpret layout and caption from Overview to check this figure.</p> : <>
      <p><strong>{FIGURE_CLASSES[result.interpretation.layout]}</strong> · Needs review</p>
      <ul>{result.interpretation.limitations.map(key => <li key={key}>{legend[key]}</li>)}</ul>
      {result.interpretation.passages.map(item => <blockquote className="vision-passage" key={item.quote}>
        <p>{item.quote}</p><button className="btn" onClick={() => inspect({ evidence: { ...item.evidence, quote: item.quote } })}>{item.heading} evidence</button>
      </blockquote>)}
      {result.interpretation.omittedExcerpts > 0 && <p className="science-hint">{result.interpretation.omittedExcerpts} proposed excerpts could not be verified against the supplied text.</p>}
    </>}
  </section>;
}

export function FigureJobOutput({ job, inspect, onSaved }) {
  const [params, update] = useSearchParams();
  const image = useSourceAsset(job.id, basename);
  const status = useScienceQuery("/api/scientific/status", job.projectId, 0);
  const { result } = job;
  const tabs = [["overview", "Overview"], ["structures", "Structures"],
    ...(["line-graph", "scatter-plot"].includes(result.classification.kind) ? [["digitize", "Digitize graph"]] : []),
    ["interpretation", "Interpretation"], ["history", "Review history"]];
  const tab = tabs.some(([id]) => id === params.get("tab")) ? params.get("tab") : "overview";
  const links = <div className="science-actions">
    <button className="btn" onClick={() => inspect({ evidence: { ...result.source, quote: result.source.caption } })}>Source and location</button>
    {result.source.url && <a className="science-original" href={result.source.url} target="_blank" rel="noreferrer">Original publication <ExternalLink size={14} aria-hidden="true" /></a>}
    <button className="btn" onClick={() => download("figure-intelligence.json", JSON.stringify(job, null, 2), "application/json")}><Download size={16} aria-hidden="true" /> Export evidence JSON</button>
  </div>;
  const views = {
    overview: <><section className="science-card vision-stack"><h2>Original figure</h2>
      <p className="science-hint">{FIGURE_CLASSES[result.classification.kind]} · {scientificLocation(result.source.location)}</p>
      {image.url && <img className="vision-preview" src={image.url} alt={result.source.caption || result.source.label} />}
      {result.source.caption && <p>{result.source.caption}</p>}
      {image.error && <p className="science-error" role="alert">{image.error}</p>}
      {result.warnings.map(warning => <p key={warning} className="science-hint">{warning}</p>)}
      {links}</section><FigureActions job={job} image={image.url} availability={status.data?.figureIntelligence} /></>,
    structures: <StructureList job={job} image={image.url} onSaved={onSaved} />,
    digitize: <FigureDigitizer job={job} image={image.url} onSaved={onSaved} />,
    interpretation: <Interpretation result={result} inspect={inspect} />,
    history: <section className="science-card vision-stack"><h2>Source-linked review history</h2>
      {!result.structures.some(item => item.reviews.length) && !result.digitizations.length && <p className="science-hint">Confirmed, corrected and rejected readings will appear here.</p>}
      {result.structures.flatMap(item => item.reviews.map((revision, index) => <div className="vision-history" key={item.id + index}>
        <strong>{item.label} · {SCIENCE_CHECK_LABELS[revision.status]}</strong>
        <small>{date(revision.at)}{revision.attached ? " · Included in report" : ""}</small>
        <code>{revision.isomericSmiles}</code>{revision.note && <p>{revision.note}</p>}
      </div>))}
      {result.digitizations.map(entry => <div className="vision-history" key={entry.revision}>
        <strong>{params.get("digitization") === String(entry.revision) ? "Linked graph estimate" : "Saved graph estimate"} · revision {entry.revision}</strong><small>{date(entry.at)}</small>
        <div className="science-actions">
          <button className="btn" onClick={() => download("graph-estimates-" + entry.revision + ".json", JSON.stringify(entry, null, 2), "application/json")}>Export revision</button>
        </div>
      </div>)}
    </section>,
  };
  return <>
    <Link className="science-back" to={scientificPath(job.reportId, "figure-intelligence")}>Back to the figure gallery</Link>
    <ScienceTabs tabs={tabs} active={tab} label="Figure intelligence sections" onChange={key => update({ job: job.id, tab: key })}>{views[tab]}</ScienceTabs>
  </>;
}
