import React, { useId } from "react";
import { statisticNumber } from "./statistics-options.js";

const LEFT = 82, RIGHT = 650, TOP = 27;

function scale(values, low, high, transform = value => value) {
  const mapped = values.map(transform);
  const start = Math.min(...mapped), end = Math.max(...mapped);
  if (start === end) return () => (low + high) / 2;
  const margin = (end - start) * .07;
  return value => low + (transform(value) - start + margin) / (end - start + 2 * margin) * (high - low);
}

function Point({ x, y, item, forest, onEvidence }) {
  const label = (item.label || "Observation") + ", " + statisticNumber(forest ? item.x : item.y);
  function activate() { onEvidence(item.row); }
  return <g role="button" tabIndex={0} aria-label={label + ", view evidence"} onClick={activate} onKeyDown={event => {
    if (["Enter", " "].includes(event.key)) { event.preventDefault(); activate(); }
  }} className="stats-point">
    <title>{label}</title>
    {forest && <line x1={x(item.lower)} x2={x(item.upper)} y1={y(item.y)} y2={y(item.y)} className="stats-interval" />}
    <circle cx={x(item.x)} cy={y(item.y)} r="12" className="stats-point-hit" />
    {forest && item.row === undefined
      ? <rect x={x(item.x) - 5} y={y(item.y) - 5} width="10" height="10" transform={"rotate(45 " + x(item.x) + " " + y(item.y) + ")"} />
      : <circle cx={x(item.x)} cy={y(item.y)} r="4.6" />}
  </g>;
}

export function StatisticsGraph({ chart, onEvidence }) {
  const heading = useId();
  const forest = chart.type === "forest";
  const lines = chart.lines || [];
  const points = chart.points || [];
  if (!points.length) return null;
  const height = forest ? Math.max(255, points.length * 24 + 66) : 300;
  const bottom = height - 57;
  const xvalues = [...points.map(point => point.x), ...lines.flatMap(line => line.points.map(point => point.x)),
    ...(forest ? points.flatMap(point => [point.lower, point.upper]).concat(chart.reference) : [])];
  const yvalues = [...points.map(point => point.y), ...lines.flatMap(line => line.points.flatMap(point =>
    point.lower === undefined ? [point.y] : [point.y, point.lower, point.upper]))];
  const x = scale(xvalues, LEFT, RIGHT, chart.logX ? Math.log : undefined);
  const y = forest ? scale(yvalues, TOP, bottom) : scale(yvalues, bottom, TOP);
  const dataPath = (rows, yField = "y") => rows.map(row => x(row.x) + "," + y(row[yField])).join(" ");
  function ticks(values, logarithmic = false) {
    const min = Math.min(...values), max = Math.max(...values);
    const midpoint = logarithmic ? Math.exp((Math.log(min) + Math.log(max)) / 2) : (min + max) / 2;
    return [...new Set([min, midpoint, max])];
  }
  const xTicks = chart.categories?.length
    ? chart.categories.map((name, index) => [index, name])
    : ticks(xvalues, chart.logX).map(value => [value, statisticNumber(value)]);
  return <figure className="stats-graph" aria-labelledby={heading}>
    <figcaption id={heading}>{forest ? "Effect estimates and intervals" : "Observed data and fitted results"}</figcaption>
    <p className="science-hint">Select a point to open its source. {forest ? "The dashed line marks the null effect." : "Solid points are observations."}
      {chart.totalPoints > points.length && ` Showing ${points.length} of ${chart.totalPoints} observations.`}</p>
    <div className={forest ? "stats-graph-frame stats-forest" : "stats-graph-frame"}>
      <svg viewBox={`0 0 680 ${height}`} aria-label={`${chart.yLabel} by ${chart.xLabel}`} role="group">
        <path className="stats-axis" d={`M${LEFT},${TOP} V${bottom} H${RIGHT}`} />
        {forest ? <line className="stats-reference" x1={x(chart.reference)} x2={x(chart.reference)} y1={TOP} y2={bottom} /> :
          ticks(yvalues).map(value => <g key={value}><line className="stats-gridline" x1={LEFT} x2={RIGHT} y1={y(value)} y2={y(value)} />
            <text x={LEFT - 8} y={y(value) + 4} textAnchor="end">{statisticNumber(value)}</text></g>)}
        {xTicks.filter((_, index) => xTicks.length <= 6 || index % 2 === 0).map(([value, label]) =>
          <text key={value} x={x(value)} y={bottom + 18} textAnchor="middle">{String(label).slice(0, 15)}</text>)}
        {forest && points.map(item => <text key={item.y} x={LEFT - 8} y={y(item.y) + 4} textAnchor="end">{item.label.slice(0, 13)}</text>)}
        <text className="stats-axis-label" x={(LEFT + RIGHT) / 2} y={height - 9} textAnchor="middle">{chart.xLabel}{chart.logX ? " (log scale)" : ""}</text>
        {!forest && <text className="stats-axis-label" x="21" y={height / 2} textAnchor="middle" transform={`rotate(-90 21 ${height / 2})`}>{chart.yLabel}</text>}
        {chart.connect && <polyline className="stats-observed-line" points={dataPath(points)} />}
        {lines.map((line, index) => <g key={line.label} className={`stats-model stats-model-${index % 4}`}>
          {line.points[0]?.lower !== undefined && <polygon className="stats-band" points={dataPath(line.points, "lower") + " " + dataPath([...line.points].reverse(), "upper")} />}
          <polyline className="stats-fit" points={dataPath(line.points)} />
        </g>)}
        {points.map((item, i) => <Point key={i} item={item} x={x} y={y} forest={forest} onEvidence={onEvidence} />)}
      </svg>
    </div>
    {lines.length > 0 && <ul className="stats-legend" aria-label="Fitted lines">{lines.map((line, i) =>
      <li className={`stats-model stats-model-${i % 4}`} key={line.label}><span aria-hidden="true" />{line.label}{line.points[0]?.lower !== undefined ? " with 95% mean interval" : ""}</li>)}</ul>}
    <details className="science-collapse">
      <summary>Plotted values</summary>
      <div className="science-table-wrap"><table className="science-table"><thead><tr><th>Observation</th><th>{chart.xLabel}</th><th>{forest ? "95% interval" : chart.yLabel}</th><th>Evidence</th></tr></thead>
        <tbody>{points.map((item, i) => <tr key={i}><td>{item.label}</td><td>{chart.categories ? chart.categories[item.x] : statisticNumber(item.x)}</td>
          <td>{forest ? statisticNumber(item.lower) + " to " + statisticNumber(item.upper) : statisticNumber(item.y)}</td>
          <td><button className="btn" onClick={() => onEvidence(item.row)}>View evidence</button></td></tr>)}</tbody>
      </table></div>
    </details>
  </figure>;
}
