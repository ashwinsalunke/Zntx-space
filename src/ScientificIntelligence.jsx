import React, { useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { ArrowRight, Download, ExternalLink, Search } from "lucide-react";
import { api, download } from "./lib.js";
import { jobPath, pendingJobs, scientificPath, useScienceQuery } from "./scientific-client.js";
import { ScienceTabs } from "./ScienceTabs.jsx";
import { SCIENCE_CHECK_LABELS, SCIENCE_DATA_LABELS, SCIENCE_STUDY_DESIGNS, scientificMeasurementCsv } from "../shared/scientific-data.js";

const decisionLabel = { include: "Include", exclude: "Exclude", review: "Needs review" };
const claimLabel = { ...SCIENCE_CHECK_LABELS, "passage-matched": "Passage matched" };
const stateLabel = { queued: "Queued", running: "Processing", completed: "Complete", failed: "Needs attention", cancelled: "Cancelled" };
const money = new Intl.NumberFormat(undefined, { style: "currency", currency: "USD", maximumFractionDigits: 8 });
const number = new Intl.NumberFormat(undefined, { maximumSignificantDigits: 10 });
const date = time => time ? new Date(time).toLocaleString() : "Unavailable";
const counts = value => value === null ? "Unreported" : number.format(value);
const submit = (path, projectId, body, method = "POST") => api(path, { projectId, method, body: JSON.stringify(body) });
const tabs = [
  ["strategy", "Search strategy"], ["studies", "Study comparison"], ["methods", "Methodology"],
  ["contradictions", "Contradictions"], ["gaps", "Gaps & limitations"], ["roadmap", "Hypotheses & roadmap"],
  ["verification", "Verification"],
];

function Evidence({ evidence, inspect, children }) {
  if (!evidence?.quote) return null;
  return <button type="button" className="btn science-evidence-button" onClick={() => inspect({ evidence })}>
    <Search size={14} aria-hidden="true" /> {children || "Evidence"}
  </button>;
}

export function IntelligenceLauncher({ report }) {
  const navigate = useNavigate();
  const endpoint = jobPath(report.id) + "/intelligence";
  const runs = useScienceQuery(endpoint, report.projectId, 0, pendingJobs);
  const { data: status } = useScienceQuery("/api/scientific/status", report.projectId, 0);
  const [question, setQuestion] = useState("");
  const [outcome, setOutcome] = useState("");
  const [population, setPopulation] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [designs, setDesigns] = useState([]);
  const [requireAbstract, setAbstract] = useState(false);
  const [searchPublic, setSearchPublic] = useState(true);
  const [external, setExternal] = useState(false);
  const [fresh, setFresh] = useState(false);
  const freshId = useRef("");
  const [plan, setPlan] = useState(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  function change(setter, value) { setter(value); setPlan(null); setError(""); freshId.current = ""; }
  const input = {
    question, outcome, population, searchPublic, criteria: {
      fromYear: from ? Number(from) : null, toYear: to ? Number(to) : null, designs, requireAbstract,
    },
  };
  async function create(action) {
    setBusy(action);
    setError("");
    try {
      if (action === "preview") {
        const response = await submit("/api/scientific/intelligence/plan", report.projectId, input);
        setPlan(response.plan);
      } else {
        // A UUID identifies this intentional refresh. The normal run remains idempotent.
        const useExternal = searchPublic && external && status?.intelligence?.embeddings;
        const job = await submit(endpoint, report.projectId, {
          ...input, semanticMode: useExternal ? "public-metadata" : "local", shareWithAi: !!useExternal,
          ...(fresh ? { fresh: freshId.current ||= crypto.randomUUID() } : {}),
        });
        navigate(scientificPath(job.id));
      }
    } catch (failure) { setError(failure.message); }
    finally { setBusy(""); }
  }
  return <>
    <form className="science-card science-form intelligence-form" onSubmit={event => { event.preventDefault(); void create("preview"); }}>
      <h2><Search size={19} aria-hidden="true" /> Research intelligence</h2>
      <label className="field-label">Research question
        <input required maxLength={320} disabled={!!busy} value={question} onChange={event => change(setQuestion, event.target.value)}
          placeholder="How do reported outcomes differ between rehabilitation studies?" />
      </label>
      <details className="intelligence-options">
        <summary>Population, outcome and screening criteria</summary>
        <div className="intelligence-fields">
          <label className="field-label">Population or sample <input value={population} maxLength={100} disabled={!!busy} onChange={event => change(setPopulation, event.target.value)} /></label>
          <label className="field-label">Outcome <input value={outcome} maxLength={100} disabled={!!busy} onChange={event => change(setOutcome, event.target.value)} /></label>
          <label className="field-label">From publication year <input type="number" min="1800" max={new Date().getFullYear() + 1} value={from} disabled={!!busy} onChange={event => change(setFrom, event.target.value)} /></label>
          <label className="field-label">To publication year <input type="number" min="1800" max={new Date().getFullYear() + 1} value={to} disabled={!!busy} onChange={event => change(setTo, event.target.value)} /></label>
        </div>
        <fieldset className="science-picks intelligence-designs">
          <legend>Study designs</legend>
          {Object.entries(SCIENCE_STUDY_DESIGNS).filter(([id]) => id !== "unclear").map(([id, label]) => <label className="science-check" key={id}>
            <input type="checkbox" disabled={!!busy} checked={designs.includes(id)} onChange={event => change(setDesigns, event.target.checked ? [...designs, id] : designs.filter(item => item !== id))} /> {label}
          </label>)}
        </fieldset>
        <label className="science-check"><input type="checkbox" checked={requireAbstract} disabled={!!busy} onChange={event => change(setAbstract, event.target.checked)} /> Require a retrieved abstract</label>
      </details>
      <div>
        <label className="science-check"><input type="checkbox" checked={searchPublic} disabled={!!busy} onChange={event => change(setSearchPublic, event.target.checked)} /> Search Crossref and Europe PMC using the research question and supplied context</label>
        {searchPublic && status?.intelligence?.embeddings && <label className="science-check">
          <input type="checkbox" checked={external} disabled={!!busy} onChange={event => setExternal(event.target.checked)} />
          Allow ScrapeTx AI to send the query and public titles and abstracts to Google for semantic ranking.
        </label>}
        {runs.data?.jobs.length > 0 && <label className="science-check"><input type="checkbox" checked={fresh} disabled={!!busy} onChange={event => setFresh(event.target.checked)} /> Save a new run for this question</label>}
      </div>
      {plan && <div className="intelligence-preview" aria-live="polite">
        <strong>{plan.searchPublic ? "Queries to run" : "Report-only analysis"}</strong>
        {plan.searchPublic && <ol>{plan.queries.map(entry => <li key={entry.query}>{entry.query} <small>{entry.purpose}</small></li>)}</ol>}
      </div>}
      {error && <p className="science-error" role="alert">{error}</p>}
      <div className="science-actions">
        <button className="btn" type="submit" disabled={!question.trim() || !!busy}>{busy === "preview" ? "Planning…" : "Preview strategy"}</button>
        <button className="btn primary" type="button" disabled={!plan || !!busy} onClick={() => create("run")}>{busy === "run" ? "Starting…" : "Run analysis"} <ArrowRight size={16} aria-hidden="true" /></button>
      </div>
    </form>
    <section className="science-card science-jobs">
      <h2>Research runs</h2>
      {runs.error && <p className="science-error" role="alert">{runs.error}</p>}
      {!runs.error && !runs.data && <p role="status" className="science-hint">Loading runs…</p>}
      {runs.data?.jobs.length === 0 && <p className="science-hint">Runs for this report will appear here.</p>}
      <ul>{runs.data?.jobs.map(job => <li key={job.id}><Link to={scientificPath(job.id)} className="science-job-row">
        <span><strong>{job.title}</strong><small>{stateLabel[job.status]} · {date(job.createdAt)}</small></span><ArrowRight size={16} aria-hidden="true" />
      </Link></li>)}</ul>
    </section>
  </>;
}

function Strategy({ result }) {
  const { plan, search, retrieval } = result;
  return <section className="science-card intelligence-block">
    <h2>Search strategy</h2>
    <p>{plan.question}</p>
    <dl className="science-evidence-meta">
      <div><dt>Population</dt><dd>{plan.population || "Open"}</dd></div>
      <div><dt>Outcome</dt><dd>{plan.outcome || "Open"}</dd></div>
      <div><dt>Publication years</dt><dd>{plan.criteria.fromYear || "Any"} – {plan.criteria.toYear || "Any"}</dd></div>
      <div><dt>Study designs</dt><dd>{plan.criteria.designs.map(id => SCIENCE_STUDY_DESIGNS[id]).join(", ") || "Any"}</dd></div>
      <div><dt>Abstract required</dt><dd>{plan.criteria.requireAbstract ? "Yes" : "No"}</dd></div>
    </dl>
    {plan.expansions.length > 0 && <div className="science-actions" aria-label="Term expansions">
      {plan.expansions.map(item => <span className="intelligence-tag" key={item.term}>{item.term} → {item.synonym}</span>)}
    </div>}
    {search.partial && <p className="science-error" role="status">Public source coverage was incomplete for this run.</p>}
    {!plan.searchPublic && <p className="science-hint">This run used the evidence already attached to the report.</p>}
    {search.activity.map(entry => <details className="intelligence-item" key={entry.id} open={entry.id === 1 || undefined}>
      <summary><strong>Query {entry.id}</strong> {entry.query} <span className="intelligence-tag">{entry.status}</span></summary>
      <p className="science-hint">{entry.purpose} · {entry.candidateRecords} candidates read · {date(entry.retrievedAt)}</p>
      {entry.error && <p className="science-hint">{entry.error}</p>}
      <ul>{entry.sources.map(source => <li key={source.name}>
        {source.url ? <a href={source.url} target="_blank" rel="noopener noreferrer">{source.name} <ExternalLink size={12} aria-hidden="true" /></a> : source.name}
        {" · "}{source.status === "ok" ? source.returned + " returned" : source.error || "Unavailable"}
        {!!source.attempts.length && <small> · {source.attempts.length} attempts</small>}
      </li>)}</ul>
    </details>)}
    <p className="science-hint">Screened {search.considered} candidates from public metadata and supplied documents. Keyword and concept ranks{retrieval.external === "used" ? " and semantic ranks" : ""} contribute to relevance.</p>
    <p className="science-hint">{retrieval.conceptCacheHits} local vector cache hits · {retrieval.semanticCacheHits} semantic vector cache hits{retrieval.semanticStorage && " · " + retrieval.semanticStorage}</p>
    {retrieval.warnings.map(warning => <p key={warning} className="science-hint">{warning}</p>)}
  </section>;
}

function ScreeningForm({ study, previous, job, onSaved }) {
  const [decision, setDecision] = useState(previous?.decision || study.automated.decision);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function save(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await submit(jobPath(job.id) + "/screening/" + study.id, job.projectId, { decision, reason }, "PATCH");
      setReason("");
      onSaved();
    } catch (failure) { setError(failure.message); }
    finally { setBusy(false); }
  }
  return <form onSubmit={save} className="intelligence-screen-form">
    <label className="field-label">Decision <select value={decision} onChange={event => setDecision(event.target.value)}>{Object.entries(decisionLabel).map(([id, label]) => <option key={id} value={id}>{label}</option>)}</select></label>
    <label className="field-label">Reason <input required maxLength={400} value={reason} onChange={event => setReason(event.target.value)} /></label>
    <button className="btn" disabled={busy || !reason.trim()}>Save decision</button>
    {error && <p className="science-error" role="alert">{error}</p>}
  </form>;
}

function StudyMatrix({ job, inspect, onSaved }) {
  const { studies, screeningHistory } = job.result;
  const history = new Map(screeningHistory.map(item => [item.studyId, item]));
  const byId = new Map(studies.map(study => [study.id, study.source.title]));
  const [chosen, select] = useState("");
  const study = studies.find(item => item.id === chosen);
  return <>
    <section className="science-card intelligence-block">
      <h2>Literature comparison</h2>
      <p className="science-hint">Compare relevance, reported design and provisional screening. A relevance rank measures similarity to the query.</p>
      <div className="science-table-wrap" tabIndex={0} role="region" aria-label="Literature comparison table">
        <table className="science-table intelligence-matrix">
          <thead><tr><th>Study</th><th>Relevance</th><th>Design</th><th>Screening</th></tr></thead>
          <tbody>{studies.map(item => {
            const review = history.get(item.id);
            return <tr key={item.id}>
              <td><strong>{item.source.title}</strong><small>{[item.source.year, item.source.journal, item.coverage].filter(Boolean).join(" · ")}</small>
                {!!item.matchedQueries.length && <small>Queries {item.matchedQueries.join(", ")}</small>}
                <Evidence evidence={item.abstractEvidence || item.evidence} inspect={inspect} />
              </td>
              <td><small>Keyword {item.ranks.keywordRank ?? "—"}</small><small>Concept {item.ranks.conceptRank ?? "—"}</small><small>Semantic {item.ranks.semanticRank ?? "—"}</small></td>
              <td>{item.design.label}<Evidence evidence={item.design.evidence} inspect={inspect} /></td>
              <td><strong>{decisionLabel[review?.decision || item.automated.decision]}</strong>
                <small>{review ? "Manual · " + review.reason : item.automated.reason}</small>
                <button className="btn" type="button" aria-expanded={chosen === item.id} onClick={() => select(chosen === item.id ? "" : item.id)}>Review</button>
              </td>
            </tr>;
          })}</tbody>
        </table>
      </div>
      {study && <div className="intelligence-preview"><strong>Review {study.source.title}</strong>
        <p className="science-hint">Automated decision · {decisionLabel[study.automated.decision]} · {study.automated.reason}</p>
        <ScreeningForm key={study.id} study={study} previous={history.get(study.id)} job={job} onSaved={onSaved} />
      </div>}
    </section>
    <section className="science-card intelligence-block">
      <h2>Screening history</h2>
      {!screeningHistory.length && <p className="science-hint">Manual decisions will appear here alongside the recorded automated screening.</p>}
      {[...screeningHistory].reverse().map((item, i) => <div className="intelligence-item" key={i}>
        <strong>{decisionLabel[item.decision]} · {byId.get(item.studyId)}</strong>
        <p>{item.reason}</p><small>{date(item.at)}</small>
      </div>)}
    </section>
  </>;
}

function Methods({ studies, inspect }) {
  const [selection, choose] = useState(studies[0]?.id || "");
  const study = studies.find(item => item.id === selection);
  return <section className="science-card intelligence-block"><h2>Methodology comparison</h2>
    <p className="science-hint">These markers report which topics the available text mentions. Review the passage for the actual method or a stated limitation.</p>
    <div className="science-table-wrap" tabIndex={0} role="region" aria-label="Methodology comparison table"><table className="science-table intelligence-matrix">
      <thead><tr><th>Study</th>{studies[0]?.methodology.map(item => <th key={item.id}>{item.label}</th>)}</tr></thead>
      <tbody>{studies.map(item => <tr key={item.id}>
        <th scope="row"><button className="btn" type="button" onClick={() => choose(item.id)} aria-pressed={selection === item.id}>{item.source.title}</button></th>
        {item.methodology.map(method => <td key={method.id}>{method.evidence ? <Evidence evidence={method.evidence} inspect={inspect}>Mention</Evidence> : <span className="science-hint">Not seen</span>}</td>)}
      </tr>)}</tbody>
    </table></div>
    {study && <div className="intelligence-preview"><h3>{study.source.title}</h3>
      <p className="science-hint">{study.coverage} · {study.design.label}</p>
      {study.evidenceAssessment && <p className="science-hint">
        {study.evidenceAssessment.markersFound} of {study.evidenceAssessment.markersConsidered} method markers mentioned · {study.evidenceAssessment.status === "insufficient-material" ? "Full text needed" : "Check reporting in the original study"}
      </p>}
      {study.methodology.filter(item => item.evidence).map(item => <div className="intelligence-item science-actions" key={item.id}>{item.label}<Evidence evidence={item.evidence} inspect={inspect} /></div>)}
    </div>}
  </section>;
}

function Contradictions({ result, inspect }) {
  const { contradictions, comparability } = result;
  return <section className="science-card intelligence-block">
    <h2>Contradictory findings</h2>
    <p className="science-hint">A flag marks non-overlapping reported intervals under explicitly matched conditions. Review both readings and their study designs.</p>
    <dl className="science-evidence-meta">
      <div><dt>Comparable pairs</dt><dd>{comparability.comparablePairs}</dd></div>
      <div><dt>Uncertain or incomplete readings</dt><dd>{comparability.reviewOrIncomplete}</dd></div>
      <div><dt>Missing design or pending screening</dt><dd>{comparability.noDesign}</dd></div>
      <div><dt>Incomplete matching conditions</dt><dd>{comparability.missingConditions}</dd></div>
    </dl>
    {!contradictions.length && <p className="science-hint">This run found no eligible pair with non-overlapping confidence intervals.</p>}
    {contradictions.map((item, i) => <article className="intelligence-item" key={i}>
      <h3>{item.metric} · {item.status === "superseded" ? "Superseded by review" : "Check both readings"}</h3>
      <p>{item.confidenceLevel} CI · {item.condition.map(condition => condition.name + " " + condition.value).join(" · ")}</p>
      {item.evidence.map((source, index) => <div key={item.readingIds[index]} className="science-actions">
        <span>{item.intervals[index].map(value => number.format(value)).join(" to ")} {item.unit}</span>
        <Evidence evidence={source} inspect={inspect}>{source.title}</Evidence>
      </div>)}
    </article>)}
  </section>;
}

function Proposals({ result, tab, inspect }) {
  return tab === "gaps" ? <section className="science-card intelligence-block">
    <h2>Research gaps and limitations</h2>
    <ul>{result.limitations.map(text => <li key={text}>{text}</li>)}</ul>
    {!result.gaps.length && <p className="science-hint">No reporting gap was identified in the assessed excerpts.</p>}
    {result.gaps.map(gap => <article className="intelligence-item" key={gap.title}>
      <h3>{gap.title}</h3><p>{gap.description}</p><p className="science-hint">{gap.uncertainty}</p>
      <div className="science-actions">{gap.evidence.map((evidence, i) => <Evidence key={i} evidence={evidence} inspect={inspect}>{evidence.title}</Evidence>)}</div>
    </article>)}
  </section> : <section className="science-card intelligence-block">
    <h2>Proposed hypotheses and roadmap</h2>
    {!result.hypotheses.length && <p className="science-hint">A hypothesis proposal needs relevant, screened material.</p>}
    {result.hypotheses.map(item => <article className="intelligence-item" key={item.test}>
      <h3>Proposed hypothesis test</h3><p>{item.test}</p><p>{item.nullHypothesis}</p>
      <strong>Evaluation criteria</strong><ul>{item.evaluation.map(text => <li key={text}>{text}</li>)}</ul>
      <div className="science-actions">{item.evidence.map((evidence, i) => <Evidence key={i} evidence={evidence} inspect={inspect}>{evidence.title}</Evidence>)}</div>
    </article>)}
    <article className="intelligence-item"><h3>{result.roadmap.scope}</h3><ol>{result.roadmap.steps.map(step => <li key={step}>{step}</li>)}</ol>
      <div className="science-actions">{result.roadmap.evidence.map((evidence, i) => <Evidence key={i} evidence={evidence} inspect={inspect}>{evidence.title}</Evidence>)}</div>
    </article>
  </section>;
}

export function ScientificUsage({ usage }) {
  if (!usage.length) return <p className="science-hint">This job recorded no external AI requests.</p>;
  return <div className="science-table-wrap" tabIndex={0} role="region" aria-label="AI usage table"><table className="science-table">
    <thead><tr><th>Attempt</th><th>Reported input</th><th>Reported output</th><th>Reported total</th><th>Estimated input</th><th>Estimated cost</th></tr></thead>
    <tbody>{usage.map((item, i) => <tr key={i}>
      <td>{item.kind} · {item.attempt}<small>{item.outcome}</small></td><td>{counts(item.inputTokens)}</td>
      <td>{counts(item.outputTokens)}{item.reasoningTokens != null && <small>{number.format(item.reasoningTokens)} reasoning</small>}</td>
      <td>{counts(item.totalTokens)}</td>
      <td>{counts(item.inputTokenEstimate)}</td><td>{item.estimatedUsd === null ? "Unavailable" : money.format(item.estimatedUsd)}</td>
    </tr>)}</tbody>
  </table></div>;
}

function Verification({ job, inspect }) {
  const { claims, measurements } = job.result;
  const [visible, setVisible] = useState(12);
  const [readingCount, setReadingCount] = useState(12);
  return <>
    <section className="science-card intelligence-block">
      <h2>Claim verification</h2>
      <p className="science-hint">Each claim shows text present in its linked passage. Open the source to check the context and record a decision.</p>
      {!claims.length && <p className="science-hint">The assessed material yielded no candidate claims with matching passages.</p>}
      {claims.slice(0, visible).map(claim => <div className="intelligence-item" key={claim.id}>
        <span className="intelligence-tag">{claimLabel[claim.status]}</span>
        <p>{claim.statement}</p>
        <button type="button" className="btn science-evidence-button" onClick={() => inspect({ evidence: claim.evidence, claim })}><Search size={14} aria-hidden="true" /> Check passage</button>
      </div>)}
      {claims.length > visible && <button className="btn" onClick={() => setVisible(visible + 12)}>Show more claims</button>}
    </section>
    <section className="science-card intelligence-block">
      <h2>Measurement verification</h2>
      {!measurements.length && <p className="science-hint">This run has no extracted readings.</p>}
      <div className="science-table-wrap" tabIndex={0} role="region" aria-label="Measurement verification table"><table className="science-table intelligence-matrix">
        <thead><tr><th>Measurement</th><th>Original</th><th>Normalized</th><th>Review</th></tr></thead>
        <tbody>{measurements.slice(0, readingCount).map(row => <tr key={row.id}>
          <td><strong>{row.metric}</strong><small>{SCIENCE_DATA_LABELS[row.dataKind]}</small></td>
          <td>{row.originalValue} {row.unit || ""}</td>
          <td>{row.normalized ? <>{row.normalized.comparator !== "=" ? row.normalized.comparator + " " : ""}{number.format(row.normalized.value)} {row.normalized.unit}</> : "Unavailable"}</td>
          <td>{SCIENCE_CHECK_LABELS[row.verificationStatus]}<button className="btn science-evidence-button" type="button"
            onClick={() => inspect({ evidence: row.evidence, reading: row, jobId: job.id })}><Search size={14} aria-hidden="true" /> Check source</button></td>
        </tr>)}</tbody>
      </table></div>
      {measurements.length > readingCount && <button className="btn" onClick={() => setReadingCount(readingCount + 12)}>Show more readings</button>}
    </section>
    <section className="science-card intelligence-block"><h2>AI usage</h2>
      <ScientificUsage usage={job.usage || []} />
      {job.usage?.length > 0 && <p className="science-hint">Costs use configured rates and available token counts. Provider billing is tracked separately.</p>}
    </section>
  </>;
}

export function IntelligenceOutput({ job, inspect, onSaved }) {
  const [params, setParams] = useSearchParams();
  const tab = tabs.some(([id]) => id === params.get("tab")) ? params.get("tab") : "strategy";
  const { result } = job;
  const sections = {
    strategy: <Strategy result={result} />, studies: <StudyMatrix job={job} inspect={inspect} onSaved={onSaved} />,
    methods: <Methods studies={result.studies} inspect={inspect} />, contradictions: <Contradictions result={result} inspect={inspect} />,
    gaps: <Proposals result={result} tab="gaps" inspect={inspect} />, roadmap: <Proposals result={result} tab="roadmap" inspect={inspect} />,
    verification: <Verification job={job} inspect={inspect} />,
  };
  return <>
    <div className="science-actions intelligence-results-bar">
      <Link className="science-back" to={scientificPath(job.reportId, "intelligence")}>Back to report</Link>
      <span className="science-hint">{result.studies.length} studies · {result.measurements.length} readings</span>
      <div className="science-actions">
        {!!result.measurements.length && <button className="btn" onClick={() => download("scientific-measurements.csv", scientificMeasurementCsv(result.measurements, { normalized: true }), "text/csv;charset=utf-8")}><Download size={16} aria-hidden="true" /> Measurements CSV</button>}
        <button className="btn" onClick={() => download("research-intelligence.json", JSON.stringify(job, null, 2), "application/json")}><Download size={16} aria-hidden="true" /> Export analysis</button>
      </div>
    </div>
    <ScienceTabs tabs={tabs} active={tab} onChange={key => setParams({ job: job.id, tab: key })} label="Research intelligence sections">
      {sections[tab]}
    </ScienceTabs>
  </>;
}
