import React, { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowRight, ExternalLink, FileText } from "lucide-react";
import { api } from "./lib.js";
import { scientificPath, useScienceQuery, useSourceAsset } from "./scientific-client.js";
import { scientificLocation } from "../shared/scientific-data.js";
import { entityTypes, relations, reviewStates } from "./knowledge-graph-options.js";

const categories = {
  observed: "Observed", calculated: "Calculated", predicted: "Predicted", proposed: "Proposed", "externally-curated": "Externally curated",
};

function SourceLinks({ source, inspect }) {
  return <div className="science-actions">
    {source.documentId && <button className="btn" onClick={() => inspect(source)}>
      <FileText size={15} aria-hidden="true" />{source.location?.page ? "Inspect PDF page " + source.location.page : "Inspect source location"}
    </button>}
    {source.analysisId && <Link className="science-original" to={scientificPath(source.reportId, "statistics") + "&analysis=" + source.analysisId}>
      Open statistical run
    </Link>}
    {source.analysisJobId && <Link className="science-original" to={scientificPath(source.analysisJobId)}>Open literature analysis</Link>}
    {source.url && <a className="science-original" href={source.url} target="_blank" rel="noopener noreferrer">
      Original record <ExternalLink size={14} aria-hidden="true" />
    </a>}
  </div>;
}

export function GraphSource({ source, inspect }) {
  return <div className="kg-source">
    <strong>{source.title}</strong>
    {source.location && <small className="science-hint">{scientificLocation(source.location)}</small>}
    {source.quote && <blockquote className="science-passage">{source.quote}</blockquote>}
    {source.rowIndexes?.length > 0 && <p className="science-hint">
      Observations {source.rowIndexes.map(index => index + 1).join(", ")}{source.observationCount > source.rowIndexes.length ? " and more in the saved run" : ""}
    </p>}
    <SourceLinks source={source} inspect={inspect} />
  </div>;
}

function contextValue(value) {
  if (Array.isArray(value)) return value.map(item => [item.name, item.value, item.unit].filter(Boolean).join(" ")).join(", ");
  if (value && typeof value === "object") return Object.entries(value).map(([key, item]) => key + " " + item).join(" · ");
  return String(value);
}

function Witness({ proof, inspect }) {
  const context = Object.entries(proof.context).filter(([, value]) => value !== null && value !== "");
  return <li className="kg-witness">
    <p className="science-hint">{categories[proof.category]} · {proof.method.replaceAll("-", " ")} · {reviewStates[proof.status]}</p>
    <GraphSource source={proof.source} inspect={inspect} />
    {!!context.length && <dl className="kg-details">
      {context.map(([key, value]) => <React.Fragment key={key}><dt>{key}</dt><dd>{contextValue(value)}</dd></React.Fragment>)}
    </dl>}
  </li>;
}

export function GraphEntity({ detail, inspect, onClose }) {
  const asset = useSourceAsset(detail?.attributes.structureJobId, detail?.attributes.structureJobId ? "structure" : "");
  if (!detail) return null;
  const { attributes, names } = detail;
  const aliases = names.filter(item => item.namespace === "alias" && item.value !== detail.label);
  const identifiers = names.filter(item => item.namespace !== "alias");
  return <section className="science-card kg-card" aria-label="Entity details">
    <div className="science-card-title"><h2>{detail.label}</h2><button className="btn" onClick={onClose}>Close entity</button></div>
    <p className="science-hint">{entityTypes[detail.kind]}{detail.qualifier && " · " + detail.qualifier} · {detail.degree} relationships</p>
    {attributes.identityTrust && <p className="science-hint">Identity source {attributes.identityTrust.replaceAll("-", " ")}</p>}
    {asset.url && <img className="kg-structure" src={asset.url} alt={"Molecular structure of " + detail.label} />}
    {asset.error && <p className="science-error" role="alert">{asset.error}</p>}
    <dl className="kg-details">
      {attributes.formula && <><dt>Formula</dt><dd>{attributes.formula}</dd></>}
      {attributes.value !== undefined && <><dt>Value</dt><dd>{attributes.originalValue || attributes.value} {attributes.unit}</dd></>}
      {attributes.interval && <><dt>Interval</dt><dd>{contextValue(attributes.interval)}</dd></>}
      {!!aliases.length && <><dt>Aliases</dt><dd>{aliases.map(alias => alias.value).join(", ")}</dd></>}
      {identifiers.map(item => <React.Fragment key={item.namespace + item.value}>
        <dt>{item.namespace === "inchi" ? "InChIKey" : item.namespace}</dt>
        <dd>{item.url ? <a className="science-original" href={item.url} target="_blank" rel="noopener noreferrer">{item.value}</a>
          : item.namespace === "record" ? item.value.split(":").at(-1) : item.value}</dd>
      </React.Fragment>)}
    </dl>
    {attributes.source && <GraphSource source={attributes.source} inspect={inspect} />}
  </section>;
}

export function RelationshipEvidence({ path, receipt, projectId, close, inspect, onSaved }) {
  const [decision, setDecision] = useState("verified");
  const [note, setNote] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const panel = useRef(null);
  useEffect(() => { panel.current?.focus(); }, []);
  async function review(event) {
    event.preventDefault();
    setError("");
    setPending(true);
    try {
      await api(path + "/reviews", { projectId, method: "POST",
        body: JSON.stringify({ decision, note, revision: receipt.edge.revision }) });
      setNote("");
      onSaved();
    } catch (failure) {
      setError(failure.message);
      onSaved();
    } finally {
      setPending(false);
    }
  }
  const groups = [["supports", "Supporting records"], ["contradicts", "Contradicting records"]];
  return <section className="science-card kg-card kg-evidence" tabIndex={-1} ref={panel} aria-label="Relationship evidence">
    <div className="science-card-title"><h2>Relationship evidence</h2><button className="btn" onClick={close}>Close evidence</button></div>
    <p className="kg-edge-title">{receipt.subject.label} <ArrowRight size={14} aria-hidden="true" /> {receipt.object.label}</p>
    <p className="science-hint">{relations[receipt.edge.predicate]} · {reviewStates[receipt.edge.review]}</p>
    {groups.map(([value, label]) => {
      const proofs = receipt.evidence.filter(item => item.polarity === value);
      return proofs.length > 0 && <div key={value}><h3>{label}</h3>
        <ul className="kg-items">{proofs.map(item => <Witness key={item.id} proof={item} inspect={inspect} />)}</ul></div>;
    })}
    <details className="science-collapse">
      <summary>Review or record a correction</summary>
      <form className="science-form kg-review" onSubmit={review}>
        <label className="field-label">Review decision<select value={decision} onChange={event => setDecision(event.target.value)}>
          <option value="verified">Verify source support</option><option value="rejected">Reject relationship</option>
          <option value="pending">Return to review</option>
        </select></label>
        <label className="field-label">Reason or correction note<textarea rows={3} value={note} maxLength={500}
          onChange={event => setNote(event.target.value)} required /></label>
        <button className="btn" disabled={pending || !note.trim() || receipt.edge.revision >= 12}>{pending ? "Saving…" : "Save review"}</button>
        {receipt.edge.revision >= 12 && <p className="science-hint">This edge has reached its review limit.</p>}
        {error && <p className="science-error" role="alert">{error}</p>}
      </form>
    </details>
    {!!receipt.reviews.length && <details className="science-collapse"><summary>Review history ({receipt.reviews.length})</summary>
      <ul className="science-list">{receipt.reviews.map(row => <li key={row.revision}>
        <strong>{reviewStates[row.decision] || "Needs review"}</strong> · {row.note}</li>)}</ul></details>}
  </section>;
}

export function GraphInspectors({ version, projectId, revision, entityId, edgeId, closeEntity, closeEdge, inspect, onSaved }) {
  const edge = edgeId ? version + "/edges/" + edgeId : "";
  const evidence = useScienceQuery(edge, projectId, revision);
  const entity = useScienceQuery(entityId ? version + "/entities/" + entityId : "", projectId, revision);
  return <>
    {entity.data && <GraphEntity detail={entity.data} inspect={inspect} onClose={closeEntity} />}
    {evidence.data && <RelationshipEvidence key={edgeId} path={edge} receipt={evidence.data} projectId={projectId}
      close={closeEdge} inspect={inspect} onSaved={onSaved} />}
    {entity.error && <p className="science-error" role="alert">{entity.error}</p>}
    {evidence.error && <p className="science-error" role="alert">{evidence.error}</p>}
  </>;
}
