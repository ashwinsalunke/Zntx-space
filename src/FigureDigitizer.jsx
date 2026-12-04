import React, { useState } from "react";
import { digitizationCsv, digitizeFigure } from "../shared/scientific-vision.js";
import { api, download } from "./lib.js";
import { jobPath } from "./scientific-client.js";

const palette = ["#285e53", "#3f55a0", "#a04b38", "#754992", "#7a5527", "#33476c"];
const startAxes = { x: { scale: "linear", unit: "", anchors: [] }, y: { scale: "linear", unit: "", anchors: [] } };
const percent = n => Number((n * 100).toFixed(4));
const number = new Intl.NumberFormat(undefined, { maximumSignificantDigits: 8 });

export function sourceClick(event) {
  const box = event.currentTarget.getBoundingClientRect();
  return { x: (event.clientX - box.left) / box.width, y: (event.clientY - box.top) / box.height };
}

function OutputChart({ output, highlight }) {
  const points = output.series.flatMap(series => series.points);
  const mapper = (key, size, origin, reverse = false) => {
    const scale = output.axes[key].scale;
    const transform = value => scale === "log" ? Math.log(value) : value;
    const values = points.map(item => transform(item[key]));
    const low = Math.min(...values), high = Math.max(...values);
    return value => origin + size * (high === low ? .5 : reverse ? (high - transform(value)) / (high - low) : (transform(value) - low) / (high - low));
  };
  const sx = mapper("x", 488, 69), sy = mapper("y", 148, 12, true);
  return <div className="vision-chart">
    <svg viewBox="0 0 575 194" role="group" aria-label="Interactive reconstructed plot of estimated points">
      <path d="M 60 10 V 166 H 565" fill="none" stroke="currentColor" opacity=".5" />
      {output.series.map((series, index) => <g key={index}>
        <title>{series.name}</title>
        {series.points.map((point, i) => <circle key={i} r="5" role="button" tabIndex={0}
          cx={sx(point.x)} cy={sy(point.y)} fill={palette[index]}
          aria-label={series.name + " " + number.format(point.x) + ", " + number.format(point.y)}
          onClick={() => highlight(point)} onKeyDown={event => {
            if (event.key === "Enter" || event.key === " ") { event.preventDefault(); highlight(point); }
          }} />)}
      </g>)}
      <text x="307" y="186" textAnchor="middle" fill="currentColor">X {output.axes.x.unit}</text>
      <text x="10" y="24" fill="currentColor">Y {output.axes.y.unit}</text>
    </svg>
    <div className="science-actions">{output.series.map((series, i) => <span key={i}><i style={{ background: palette[i] }} /> {series.name}</span>)}</div>
  </div>;
}

export default function FigureDigitizer({ job, image, onSaved }) {
  const recent = job.result.digitizations.at(-1);
  const [axes, setAxes] = useState(recent?.axes || startAxes);
  const [series, setSeries] = useState(recent ? recent.series.map(item => ({
    name: item.name, points: item.points.map(point => ({ x: point.source.x, y: point.source.y })),
  })) : [{ name: "Series 1", points: [] }]);
  const [target, setTarget] = useState({ kind: "axis", axis: "x", index: 0 });
  const [activeSeries, selectSeries] = useState(0);
  const [tick, setTick] = useState("");
  const [coord, setCoord] = useState({ x: "", y: "" });
  const [error, setError] = useState("");
  const [preview, setPreview] = useState(recent || null);
  const [marked, setMarked] = useState(null);
  const [busy, setBusy] = useState(false);
  const changed = callback => {
    callback();
    setPreview(null);
    setMarked(null);
    setError("");
  };
  function place(point) {
    if (target.kind === "axis" && (!tick.trim() || !Number.isFinite(Number(tick)))) {
      setError("Enter the value printed at this tick before placing it.");
      return;
    }
    if (target.kind === "data" && series.reduce((sum, item) => sum + item.points.length, 0) >= 600) {
      setError("This digitization has reached its 600-point limit.");
      return;
    }
    changed(() => {
      if (target.kind === "axis") {
        const entry = { ...point, value: Number(tick) };
        const key = target.axis;
        const next = target.index;
        setAxes(prev => {
          const anchors = [...prev[key].anchors];
          anchors[next] = entry;
          return { ...prev, [key]: { ...prev[key], anchors } };
        });
        if (!next) setTarget({ kind: "axis", axis: key, index: 1 });
        else if (key === "x") setTarget({ kind: "axis", axis: "y", index: 0 });
        else setTarget({ kind: "data" });
        setTick("");
      } else {
        setSeries(rows => rows.map((item, i) => {
          if (i !== activeSeries) return item;
          return { ...item, points: target.kind === "correct"
            ? item.points.map((old, n) => n === target.index ? point : old)
            : [...item.points, point] };
        }));
        if (target.kind === "correct") setTarget({ kind: "data" });
      }
    });
  }
  function calculate() {
    return digitizeFigure({ axes, series }, job.result.source);
  }
  async function save() {
    setBusy(true);
    setError("");
    try {
      calculate();
      const next = await api(jobPath(job.id) + "/digitizations", {
        method: "PATCH", projectId: job.projectId, body: JSON.stringify({ revision: job.revision, axes, series }),
      });
      setPreview(next.result.digitizations.at(-1));
      onSaved(next);
    } catch (failure) { setError(failure.message); }
    finally { setBusy(false); }
  }
  const guides = Object.entries(axes).flatMap(([axis, data]) => data.anchors.flatMap((point, index) => point ? [{ ...point, id: axis + (index + 1) }] : []));
  const currentPoints = series[activeSeries].points;
  return <section className="science-card vision-stack">
    <h2>Graph digitization</h2>
    {!!job.result.supplements.length && <div className="vision-supplement">
      <strong>Original supplementary data is available</strong>
      <ul>{job.result.supplements.map(item => <li key={item.label}>{item.label}</li>)}</ul>
      <p className="science-hint">Check the source dataset first. Values mapped from this image remain estimates.</p>
      <a className="science-original" href={"/scientific-report?" + new URLSearchParams({ job: job.result.source.documentId, tab: "literature" })}>Inspect source tables</a>
    </div>}
    <p className="science-hint">Enter the printed value for each tick, then select its position on the image. Add points by series after calibrating both axes.</p>
    <div className="vision-fields">
      {["x", "y"].map(key => <fieldset key={key} className="vision-fieldset">
        <legend>{key.toUpperCase()} axis</legend>
        <label className="field-label">Scale<select value={axes[key].scale} onChange={event => changed(() =>
          setAxes(prev => ({ ...prev, [key]: { ...prev[key], scale: event.target.value } })))}><option value="linear">Linear</option><option value="log">Logarithmic</option></select></label>
        <label className="field-label">Original unit<input value={axes[key].unit} maxLength={48} onChange={event => changed(() =>
          setAxes(prev => ({ ...prev, [key]: { ...prev[key], unit: event.target.value } })))} /></label>
        <div className="science-actions">{[0, 1].map(i => <button className="btn" key={i} type="button" disabled={i === 1 && !axes[key].anchors[0]}
          aria-pressed={target.kind === "axis" && target.axis === key && target.index === i}
          onClick={() => { setTarget({ kind: "axis", axis: key, index: i }); setTick(axes[key].anchors[i]?.value?.toString() || ""); }}>
          Tick {i + 1}{axes[key].anchors[i] ? " · " + number.format(axes[key].anchors[i].value) : ""}
        </button>)}</div>
      </fieldset>)}
    </div>
    <div className="science-actions">
      {target.kind === "axis" ? <label className="field-label">{target.axis.toUpperCase()} tick {target.index + 1} value<input type="number" step="any" value={tick} onChange={event => setTick(event.target.value)} /></label>
        : <span role="status">{target.kind === "correct" ? "Choose the replacement point" : "Click the figure to add a point"}</span>}
      <button className="btn" type="button" onClick={() => setTarget({ kind: "data" })}>Add data points</button>
    </div>
    {image && <div className="vision-map">
      <img src={image} alt="Original figure for axis calibration" />
      <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true" onClick={event => place(sourceClick(event))}>
        {guides.map(point => <circle key={point.id} cx={percent(point.x)} cy={percent(point.y)} r="1.4" className="vision-anchor" />)}
        {series.flatMap((item, index) => item.points.map((point, i) => <circle key={index + "-" + i}
          cx={percent(point.x)} cy={percent(point.y)} r=".85" fill={palette[index]} />))}
        {marked && <circle cx={percent(marked.source.x)} cy={percent(marked.source.y)} r="2.1" className="vision-marked" />}
      </svg>
    </div>}
    <form className="vision-coordinates" onSubmit={event => {
      event.preventDefault();
      place({ x: Number(coord.x) / 100, y: Number(coord.y) / 100 });
    }}>
      {["x", "y"].map(key => <label className="field-label" key={key}>Image {key.toUpperCase()} position (%)<input required type="number"
        step="any" min="0" max="100" value={coord[key]} onChange={event => setCoord(old => ({ ...old, [key]: event.target.value }))} /></label>)}
      <button className="btn">Place at coordinates</button>
    </form>
    <div className="vision-fields">
      <label className="field-label">Series<select value={activeSeries} onChange={event => { selectSeries(Number(event.target.value)); setTarget({ kind: "data" }); }}>
        {series.map((item, i) => <option key={i} value={i}>{item.name || "Series " + (i + 1)}</option>)}</select></label>
      <label className="field-label">Series name<input maxLength={100} value={series[activeSeries].name} onChange={event => changed(() =>
        setSeries(items => items.map((item, i) => i === activeSeries ? { ...item, name: event.target.value } : item)))} /></label>
    </div>
    <div className="science-actions">
      <button className="btn" disabled={series.length >= 6} onClick={() => changed(() => { setSeries([...series, { name: "Series " + (series.length + 1), points: [] }]); selectSeries(series.length); setTarget({ kind: "data" }); })}>Add series</button>
      {series.length > 1 && <button className="btn" onClick={() => changed(() => { setSeries(series.filter((_, i) => i !== activeSeries)); selectSeries(0); setTarget({ kind: "data" }); })}>Remove series</button>}
      {!!currentPoints.length && <button className="btn" onClick={() => changed(() => setSeries(items =>
        items.map((item, i) => i === activeSeries ? { ...item, points: item.points.slice(0, -1) } : item)))}>Remove last point</button>}
    </div>
    {currentPoints.length > 0 && <details><summary>Correct a source point ({currentPoints.length})</summary>
      <ol className="vision-point-list">{currentPoints.map((point, i) => <li key={i}>{percent(point.x)}%, {percent(point.y)}%
        <button type="button" className="btn" onClick={() => { setCoord({ x: String(percent(point.x)), y: String(percent(point.y)) }); setTarget({ kind: "correct", index: i }); }}>Correct point {i + 1}</button>
      </li>)}</ol>
    </details>}
    {error && <p className="science-error" role="alert">{error}</p>}
    <div className="science-actions">
      <button className="btn" disabled={busy} onClick={() => { try { setPreview(calculate()); setError(""); } catch (failure) { setError(failure.message); } }}>Preview estimates</button>
      <button className="btn primary" disabled={busy} onClick={save}>{busy ? "Saving…" : "Save estimated data"}</button>
    </div>
    {preview && <div className="vision-stack">
      <h3>Digitized estimates</h3>
      <OutputChart output={preview} highlight={setMarked} />
      {marked && <p className="science-hint" role="status">X {number.format(marked.x)} · Y {number.format(marked.y)} · source pixel {number.format(marked.source.pixelX)}, {number.format(marked.source.pixelY)}</p>}
      {preview.series.some(item => item.points.some(point => point.outsideCalibration)) && <p className="science-hint">Some points extend outside the selected calibration ticks. Exports mark them as extrapolated.</p>}
      <div className="science-actions"><button className="btn" onClick={() => download("graph-estimates.csv", digitizationCsv(preview), "text/csv;charset=utf-8")}>Export CSV</button>
        <button className="btn" onClick={() => download("graph-estimates.json", JSON.stringify(preview, null, 2), "application/json")}>Export JSON</button></div>
    </div>}
  </section>;
}
