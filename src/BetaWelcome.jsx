import React, { useEffect, useRef, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { ArrowRight, Atom, Beaker, BookOpen, Compass, Download, FlaskConical, FolderOpen, Microscope, Trash2 } from "lucide-react";
import { useApp } from "./app-context.js";
import { buildDemo, demoLinks, demoReceipt, demos } from "./beta-demos.js";
import {
  feedbackCategories, exportBetaFeedback, MAX_MESSAGE, readBetaFeedback, removeBetaFeedback, saveBetaFeedback,
} from "./beta-feedback.js";
import { download } from "./lib.js";
import { betaAccount, openPractice, practiceCopies, practiceRun, startPractice } from "./workspace-scope.js";

const icons = { literature: BookOpen, formulation: FlaskConical, chemistry: Atom };

function feedbackStorage() {
  const account = betaAccount();
  if (!account) return localStorage;
  const prefix = "beta-" + account.id + ":";
  return { getItem: key => sessionStorage.getItem(prefix + key),
    setItem: (key, value) => sessionStorage.setItem(prefix + key, value) };
}

function Feedback() {
  const [entries, setEntries] = useState([]);
  const [category, setCategory] = useState("");
  const [rating, setRating] = useState("");
  const [message, setMessage] = useState("");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  useEffect(() => {
    try { setEntries(readBetaFeedback(feedbackStorage())); }
    catch { setError("This browser could not read saved feedback."); }
  }, []);
  function save(event) {
    event.preventDefault();
    setError("");
    setNotice("");
    try {
      setEntries(saveBetaFeedback(feedbackStorage(), { category, rating: rating ? Number(rating) : null, message }));
      setCategory(""); setRating(""); setMessage("");
      setNotice("Feedback saved in this browser.");
    } catch (failure) { setError(failure.message); }
  }
  function remove(id) {
    setError("");
    setNotice("");
    try {
      setEntries(removeBetaFeedback(feedbackStorage(), id));
      setNotice("Feedback removed from this browser.");
    } catch { setError("This browser could not remove the feedback."); }
  }
  return <section className="beta-card beta-feedback" id="beta-feedback" aria-labelledby="beta-feedback-heading">
    <h2 id="beta-feedback-heading">Beta feedback</h2>
    <p>Describe what you tried and what you expected. Use a demo name or public source link. Leave out private data and credentials.</p>
    <form onSubmit={save}>
      <div className="beta-feedback-fields">
        <label className="field-label">Category<select required value={category} onChange={event => setCategory(event.target.value)}>
          <option value="">Choose a category</option>
          {Object.entries(feedbackCategories).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </select></label>
        <label className="field-label">Satisfaction (optional)<select value={rating} onChange={event => setRating(event.target.value)}>
          <option value="">Choose a rating</option>
          {["Very dissatisfied", "Dissatisfied", "Neutral", "Satisfied", "Very satisfied"].map((label, index) =>
            <option key={label} value={index + 1}>{index + 1} · {label}</option>)}
        </select></label>
      </div>
      <label className="field-label">What happened?<textarea rows={3} maxLength={MAX_MESSAGE}
        required={category !== "satisfaction" || !rating} value={message} onChange={event => setMessage(event.target.value)}
        placeholder="What should we know about your experience?" /></label>
      <p className="beta-hint">Feedback stays in this browser. Download a copy if you choose to share it with your beta coordinator.</p>
      <div className="beta-actions"><button type="submit" className="btn primary">Save feedback locally</button>
        {!!entries.length && <button type="button" className="btn" onClick={() => download("scrapetx-beta-feedback.json", exportBetaFeedback(entries), "application/json")}>
          <Download size={16} aria-hidden="true" /> Download feedback
        </button>}
      </div>
    </form>
    {notice && <p role="status">{notice}</p>}
    {error && <p className="beta-error" role="alert">{error}</p>}
    {!!entries.length && <details className="beta-feedback-history"><summary>Saved feedback ({entries.length})</summary>
      <ul>{entries.map((entry, index) => <li key={entry.id}>
        <div><strong>{feedbackCategories[entry.category]}</strong>{entry.rating && <small> · {entry.rating}/5</small>}
          {entry.message && <p>{entry.message}</p>}</div>
        <button className="btn" type="button" onClick={() => remove(entry.id)} aria-label={"Remove feedback " + (index + 1)}>
          <Trash2 size={16} aria-hidden="true" /> Remove
        </button>
      </li>)}</ul>
    </details>}
  </section>;
}

export default function BetaWelcome() {
  const { selectProject, refreshProjects } = useApp();
  const location = useLocation();
  const [run] = useState(practiceRun);
  const [receipt, setReceipt] = useState(() => run && demoReceipt(run));
  const [progress, setProgress] = useState("");
  const [error, setError] = useState("");
  const pending = useRef(null);
  useEffect(() => () => pending.current?.abort(), []);
  useEffect(() => {
    if (location.hash === "#beta-feedback") document.getElementById("beta-feedback")?.scrollIntoView();
  }, [location.hash]);
  function changeCopy(action) {
    setError("");
    try {
      action();
      window.location.assign("/getting-started");
    } catch { setError("This browser could not switch practice copies. Check that browser storage is available."); }
  }
  async function build() {
    if (pending.current) return;
    const controller = new AbortController();
    pending.current = controller;
    setError("");
    try {
      const result = await buildDemo(run, setProgress, controller.signal);
      if (controller.signal.aborted) return;
      await refreshProjects();
      if (controller.signal.aborted) return;
      selectProject(run.project, true);
      setReceipt(result);
    } catch (failure) {
      if (!controller.signal.aborted) setError(failure.name === "TimeoutError"
        ? "Setup reached its time limit. Retry to resume the existing jobs." : failure.message);
    } finally {
      pending.current = null;
      if (!controller.signal.aborted) setProgress("");
    }
  }
  const active = run && demos[run.demo];
  const previous = practiceCopies().filter(copy => copy.project !== run?.project);
  return <div className="page beta-welcome">
    <header className="beta-heading">
      <h1>Get started with ScrapeTx</h1>
      <p>Bring papers, datasets, and chemical structures into one project. Follow claims and calculations back to their original evidence.</p>
      <div className="beta-actions">
        {!run && <Link className="btn primary" to="/projects?new=1"><FolderOpen size={16} aria-hidden="true" /> Start a project</Link>}
        <Link className="btn" to="#beta-feedback">Give beta feedback</Link>
      </div>
      <p className="beta-research-use"><strong>Research use only.</strong> Use public or synthetic data in the beta. Review scientific outputs before relying on them.</p>
    </header>
    <section aria-labelledby="beta-demo-heading">
      <h2 id="beta-demo-heading">Practice projects</h2>
      <p className="beta-section-note">Build a practice copy with supplied data. These exercises run locally without an external AI provider.</p>
      {active && <article className="beta-card beta-active-demo">
        <div><span className="beta-data-label">{active.label}</span><h3>{active.title}</h3><p>{active.description}</p></div>
        {receipt ? <div className="beta-actions">
          {demoLinks(run, receipt).map(([label, path], i) => <Link className={"btn" + (i === 0 ? " primary" : "")} key={path} to={path}>
            {label} <ArrowRight size={15} aria-hidden="true" />
          </Link>)}
          <button type="button" className="btn" onClick={() => changeCopy(() => startPractice(run.demo))}>Reset demo</button>
        </div> : <button type="button" className="btn primary" disabled={!!progress} onClick={build}>
          {progress ? "Building practice project…" : error ? "Retry setup" : "Build practice project"}
        </button>}
        {progress && <p role="status">{progress}</p>}
        <ol>{active.tasks.map(task => <li key={task}>{task}</li>)}</ol>
        {!!active.sources.length && <div className="beta-source-links">
          {active.sources.map(([label, href]) => <a key={href} href={href} target="_blank" rel="noreferrer">{label}</a>)}
        </div>}
        {receipt && <p className="beta-hint">Reset demo opens a fresh copy. You can reopen earlier copies in this tab.</p>}
      </article>}
      {error && <p className="beta-error" role="alert">{error}</p>}
      <div className="beta-demo-grid">
        {Object.entries(demos).filter(([id]) => id !== run?.demo).map(([id, demo]) => {
          const Icon = icons[id];
          return <article className="beta-card beta-demo" key={id}>
            <div className="beta-demo-icon"><Icon size={20} aria-hidden="true" /></div>
            <span className="beta-data-label">{demo.label}</span><h3>{demo.title}</h3><p>{demo.description}</p>
            <button type="button" className="btn" disabled={!!progress} onClick={() => changeCopy(() => startPractice(id))}>
              Try {id === "literature" ? "literature" : id} demo <ArrowRight size={15} aria-hidden="true" />
            </button>
          </article>;
        })}
      </div>
      {!!previous.length && <details className="beta-practice-history">
        <summary>Earlier practice copies ({previous.length})</summary>
        <ul>{previous.map(copy => <li key={copy.project}>
          <button type="button" className="btn" disabled={!!progress} onClick={() => changeCopy(() => openPractice(copy.project))}>
            {demos[copy.demo].title}<small>{new Date(copy.createdAt).toLocaleString()}</small>
          </button>
        </li>)}</ul>
      </details>}
    </section>
    <section className="beta-card beta-steps" aria-labelledby="beta-start-heading">
      <h2 id="beta-start-heading">Start your own research</h2>
      <ol>
        <li><FolderOpen size={18} aria-hidden="true" /><div><strong>Choose a project</strong><p>Open Research Projects, name your project, then select it before saving sources or results.</p></div></li>
        <li><Microscope size={18} aria-hidden="true" /><div><strong>Build a scientific report</strong><p>Add open article XML, a PDF you have permission to use, or a CSV. Select the processed sources and build a report.</p></div></li>
        <li><BookOpen size={18} aria-hidden="true" /><div><strong>Inspect the original evidence</strong><p>Open Evidence beside a statement, value, or graph edge. Check the passage or row and open the original source before recording a review decision.</p></div></li>
        <li><Beaker size={18} aria-hidden="true" /><div><strong>Run a statistical or chemical analysis</strong><p>In Statistics, select your columns and units. Use Chemistry to check molecular identity, then open Knowledge Graph to review its evidence.</p></div></li>
      </ol>
      <details className="beta-research-details"><summary><Compass size={17} aria-hidden="true" /> When is external AI used?</summary>
        <p>Searching a public database sends the query to that provider. Optional writing, AI answers, embeddings, and AI-assisted document or figure analysis use an external AI provider when configured. Read the sharing prompt before sending source content. Local extraction, statistics, and RDKit calculations run without a model. Review AI claims, uncertain values, and graph relationships against their cited sources.</p>
      </details>
    </section>
    <Feedback />
  </div>;
}
