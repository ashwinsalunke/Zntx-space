import React, { useId, useMemo } from "react";
import dagre from "@dagrejs/dagre";
import { ArrowRight, ChevronLeft, ChevronRight, Circle, Network, Search } from "lucide-react";
import { entityTypes, relations, reviewStates } from "./knowledge-graph-options.js";

const NODE_WIDTH = 146;
const NODE_HEIGHT = 49;

function layout(nodes, edges) {
  const graph = new dagre.graphlib.Graph({ multigraph: true });
  graph.setGraph({ rankdir: "LR", ranksep: 76, nodesep: 25, marginx: 22, marginy: 22 });
  graph.setDefaultEdgeLabel(() => ({}));
  nodes.forEach(node => graph.setNode(node.id, { width: NODE_WIDTH, height: NODE_HEIGHT }));
  edges.forEach(edge => graph.setEdge(edge.subject, edge.object, {}, edge.id));
  dagre.layout(graph);
  return { graph, width: Math.max(330, graph.graph().width), height: Math.max(105, graph.graph().height) };
}

export function NeighborGraph({ data, onEntity, labels = entityTypes }) {
  const arrow = useId();
  const { graph, width, height } = useMemo(() => layout(data.nodes, data.edges), [data.nodes, data.edges]);
  if (!data.nodes.length) return <p className="science-hint">No entities match these filters.</p>;
  return <figure className="kg-figure">
    <figcaption><Network size={16} aria-hidden="true" /> Connections</figcaption>
    <p className="science-hint">Arrows show relationship direction. Dashed lines mark pending, rejected or conflicting evidence.</p>
    <div className="kg-canvas" role="region" aria-label="Scrollable relationship graph" tabIndex={0}>
      <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} role="group" aria-label="Scientific entities and their connections">
        <defs><marker id={arrow} markerWidth="7" markerHeight="7" refX="6" refY="3.5" orient="auto">
          <path d="M0 0L7 3.5 0 7z" fill="currentColor" />
        </marker></defs>
        {data.edges.map(edge => {
          const route = graph.edge(edge.subject, edge.object, edge.id)?.points || [];
          const state = edge.contradicts ? "opposed" : edge.review;
          return <polyline key={edge.id} className={"kg-line " + state} markerEnd={`url(#${arrow})`}
            points={route.map(point => `${point.x},${point.y}`).join(" ")} aria-hidden="true" />;
        })}
        {data.nodes.map(node => {
          const { x, y } = graph.node(node.id);
          return <g key={node.id} className={"kg-graph-node" + (node.id === data.root ? " is-root" : "")} tabIndex={0}
            role="button" aria-label={node.label + " · " + labels[node.kind]} onClick={() => onEntity(node.id)}
            onKeyDown={event => {
              if (event.key === "Enter" || event.key === " ") {
                event.preventDefault();
                onEntity(node.id);
              }
            }} transform={`translate(${x - NODE_WIDTH / 2},${y - NODE_HEIGHT / 2})`}>
            <title>{node.label}</title>
            <rect width={NODE_WIDTH} height={NODE_HEIGHT} rx="9" />
            <circle cx="13" cy="15" r="3" />
            <text className="kg-graph-kind" x="22" y="18">{labels[node.kind]}</text>
            <text x="11" y="36">{node.label.length > 20 ? node.label.slice(0, 19) + "…" : node.label}</text>
          </g>;
        })}
      </svg>
    </div>
    {data.truncated && <p className="science-hint">This view reached the expansion limit. Select a neighbor to explore a different branch.</p>}
  </figure>;
}

function Filter({ label, value, onChange, options, placeholder }) {
  return <label className="field-label">{label}<select value={value} onChange={event => onChange(event.target.value)}>
    <option value="">{placeholder}</option>
    {Object.entries(options).map(([key, text]) => <option value={key} key={key}>{text}</option>)}
  </select></label>;
}

export function ExplorerFilters({ filters, update, draft, setDraft }) {
  return <div className="kg-filters">
    <form className="kg-search" onSubmit={event => { event.preventDefault(); update({ q: draft, root: "", page: 0 }); }}>
      <label className="field-label">Find an entity<input value={draft} maxLength={220}
        onChange={event => setDraft(event.target.value)} placeholder="Search names, aliases or identifiers" /></label>
      <button className="btn" type="submit"><Search size={16} aria-hidden="true" />Search</button>
    </form>
    <div className="kg-fields">
      <Filter label="Entity type" value={filters.kind} placeholder="All entities" options={entityTypes}
        onChange={kind => update({ kind, root: "", page: 0 })} />
      <Filter label="Relationship" value={filters.predicate} placeholder="All relationships" options={relations}
        onChange={predicate => update({ predicate })} />
      <Filter label="Evidence status" value={filters.review} placeholder="All statuses" options={reviewStates}
        onChange={review => update({ review })} />
      <label className="field-label">Expansion depth<select value={filters.depth} onChange={event => update({ depth: Number(event.target.value) })}>
        <option value={1}>One hop</option><option value={2}>Two hops</option><option value={3}>Three hops</option>
      </select></label>
    </div>
  </div>;
}

export function EntityResults({ data, root, onSelect, onPage, labels = entityTypes }) {
  return <section className="kg-matches" aria-label="Entity search results">
    <div className="science-card-title"><h2>Entities</h2><span className="science-hint">{data.total} found</span></div>
    {!data.matches.length && <p className="science-hint">Try an exact identifier or a shorter name.</p>}
    <ul className="kg-items">{data.matches.map(node => <li key={node.id}>
      <button className="kg-result" type="button" aria-pressed={root === node.id} onClick={() => onSelect(node.id)}>
        <Circle size={10} aria-hidden="true" /><span><strong>{node.label}</strong>
          <small>{labels[node.kind]}{node.qualifier ? " · " + node.qualifier : ""}</small></span>
      </button>
    </li>)}</ul>
    <div className="science-actions">
      {data.page > 0 && <button className="btn" onClick={() => onPage(data.page - 1)}><ChevronLeft size={15} aria-hidden="true" />Previous</button>}
      {(data.page + 1) * data.pageSize < data.total &&
        <button className="btn" onClick={() => onPage(data.page + 1)}>Next<ChevronRight size={15} aria-hidden="true" /></button>}
    </div>
  </section>;
}

export function RelationshipList({ data, onEdge, labels = relations }) {
  const nodeLabels = new Map(data.nodes.map(node => [node.id, node.label]));
  return <section aria-label="Visible relationships" className="kg-relationships">
    <h2>Relationships</h2>
    {!data.edges.length && <p className="science-hint">No relationships match this selection.</p>}
    <ul className="kg-items">
      {data.edges.map(edge => <li key={edge.id}>
        <button className="kg-result kg-edge-button" onClick={() => onEdge(edge.id)}>
          <span><strong>{nodeLabels.get(edge.subject)} <ArrowRight size={13} aria-hidden="true" /> {nodeLabels.get(edge.object)}</strong>
            <small>{labels[edge.predicate]} · {reviewStates[edge.review]}{edge.contradicts ? " · Contradicting evidence" : ""}</small></span>
          <span className="kg-evidence-count">{edge.supports + edge.contradicts}</span>
        </button>
      </li>)}
    </ul>
  </section>;
}
