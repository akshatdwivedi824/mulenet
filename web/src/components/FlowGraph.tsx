import dagre from "@dagrejs/dagre";
import {
  Background, BackgroundVariant, BaseEdge, useNodesInitialized, useNodesState, EdgeLabelRenderer, EdgeProps, getBezierPath, Handle, NodeProps,
  Position, ReactFlow, ReactFlowProvider, useReactFlow,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { Component, ReactNode, useCallback, useEffect, useMemo, useState } from "react";
import { Graph } from "../api";
import { ctype, inr, kindLabel, risk, score100 } from "../format";
import { IconBuilding, IconCash, IconCoin, IconFit, IconFlow, IconPause, IconPhone, IconPlay, IconShop } from "./icons";

const START = Date.UTC(2026, 10, 1);
const REDUCED = typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
const AMOUNTS = [0, 10_000, 50_000, 100_000];
const SIZE = { account: [156, 48], center: [176, 56], infra: [140, 38], device: [132, 38] } as const;
const clock = (t: number) => new Date(START + t * 1000).toLocaleString("en-IN", { timeZone: "UTC", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hour12: false });

// ---------------------------------------------------------------- nodes
type NodeFlags = { dim?: boolean; ghost?: boolean; sel?: boolean };
function AccountNode({ data }: NodeProps) {
  const d = data as any;
  const lvl = risk(d.score);
  return (
    <div className={`fg-card ${d.center ? "center" : ""} ${d.sel ? "sel" : ""} ${d.dim ? "dim" : ""} ${d.ghost ? "ghost" : ""}`}>
      <Handle type="target" position={Position.Left} className="fg-handle" />
      <div className="fg-row">
        <span className={`fg-dot ${lvl}`} />
        <span className="fg-id">{d.id}</span>
        {d.score != null && <span className={`fg-score ${lvl}`}>{score100(d.score)}</span>}
      </div>
      <div className="fg-sub">{d.sub}{d.reported && <span className="fg-flag">complaint</span>}</div>
      <Handle type="source" position={Position.Right} className="fg-handle" />
    </div>
  );
}
function InfraNode({ data }: NodeProps) {
  const d = data as any;
  const Icon = d.kind === "atm_cash" ? IconCash : d.kind === "exchange" ? IconCoin : d.kind === "merchant" ? IconShop : IconBuilding;
  return (
    <div className={`fg-infra ${d.cash ? "cash" : ""} ${d.dim ? "dim" : ""} ${d.ghost ? "ghost" : ""}`}>
      <Handle type="target" position={Position.Left} className="fg-handle" />
      <Icon size={14} /><span>{d.label}</span>
      <Handle type="source" position={Position.Right} className="fg-handle" />
    </div>
  );
}
function DeviceNode({ data }: NodeProps) {
  const d = data as any;
  return (
    <div className={`fg-infra device ${d.herder ? "cash" : ""} ${d.dim ? "dim" : ""}`}>
      <Handle type="target" position={Position.Left} className="fg-handle" />
      <IconPhone size={14} /><span>{d.herder ? "Controller phone" : "Shared phone"}</span>
      <Handle type="source" position={Position.Right} className="fg-handle" />
    </div>
  );
}

// ---------------------------------------------------------------- edges
function MoneyEdge(p: EdgeProps) {
  const d = p.data as any;
  const [path, lx, ly] = getBezierPath({ sourceX: p.sourceX, sourceY: p.sourceY, targetX: p.targetX, targetY: p.targetY, sourcePosition: p.sourcePosition, targetPosition: p.targetPosition, curvature: 0.35 });
  const device = d.type === "device";
  const color = device ? "var(--muted)" : d.cash || d.flash ? "var(--cash)" : "var(--edge)";
  const opacity = d.hidden ? 0.05 : d.dim ? 0.08 : device ? 0.35 : d.cash ? 0.75 : 0.5;
  const dur = 3.4 - 1.6 * d.ratio;                 // bigger flows move faster
  const n = d.w > 5 ? 3 : 2;
  return (
    <>
      <BaseEdge id={p.id} path={path} style={{ stroke: color, strokeWidth: d.w, strokeOpacity: opacity, strokeDasharray: device ? "4 5" : undefined, transition: "stroke-opacity 250ms, stroke 250ms" }} />
      {!device && d.motion && !d.hidden && !d.dim && Array.from({ length: n }, (_, i) => (
        <circle key={i} r={Math.min(4.2, 1.6 + d.w * 0.32)} fill={d.cash || d.flash ? "var(--cash)" : "var(--text)"} opacity={0.9}>
          <animateMotion dur={`${dur}s`} repeatCount="indefinite" path={path} begin={`${-(i * dur) / n}s`} />
        </circle>
      ))}
      {d.show && !device && (
        <EdgeLabelRenderer>
          <div className="fg-label" style={{ transform: `translate(-50%, -50%) translate(${lx}px, ${ly}px)` }}>
            {inr(d.amount)}{d.count > 1 ? <span> in {d.count} payments</span> : null}
          </div>
        </EdgeLabelRenderer>
      )}
    </>
  );
}

const nodeTypes = { account: AccountNode, infra: InfraNode, device: DeviceNode };
const edgeTypes = { money: MoneyEdge };

// ---------------------------------------------------------------- layout
function layout(graph: Graph) {
  const g = new dagre.graphlib.Graph();
  g.setGraph({ rankdir: "LR", nodesep: 18, ranksep: 120, marginx: 20, marginy: 20 });
  g.setDefaultEdgeLabel(() => ({}));
  const sizeOf = (n: Graph["nodes"][number]) =>
    n.kind === "customer" ? (n.center ? SIZE.center : SIZE.account) : n.kind === "device" ? SIZE.device : SIZE.infra;
  graph.nodes.forEach(n => { const [w, h] = sizeOf(n); g.setNode(n.id, { width: w, height: h }); });
  graph.edges.forEach(e => { if (e.type !== "device") g.setEdge(e.source, e.target); });
  dagre.layout(g);
  const pos = new Map<string, { x: number; y: number }>();
  graph.nodes.forEach(n => { const p = g.node(n.id); const [w, h] = sizeOf(n); pos.set(n.id, { x: (p?.x ?? 0) - w / 2, y: (p?.y ?? 0) - h / 2 }); });
  return pos;
}

// ---------------------------------------------------------------- component
function Inner({ graph, onSelect, selected, tools }:
  { graph: Graph; onSelect?: (id: string) => void; selected?: string; tools?: React.ReactNode }) {
  const rf = useReactFlow();
  const [motion, setMotion] = useState(!REDUCED);
  const [minAmt, setMinAmt] = useState(0);
  const [hoverNode, setHoverNode] = useState<string | null>(null);
  const [hoverEdge, setHoverEdge] = useState<string | null>(null);
  const [playing, setPlaying] = useState(false);
  const [step, setStep] = useState<number | null>(null);
  const [speed, setSpeed] = useState(1);

  const pos = useMemo(() => layout(graph), [graph]);
  const kinds = useMemo(() => new Map(graph.nodes.map(n => [n.id, n.kind])), [graph]);
  const timeline = useMemo(() => Array.from(new Set(graph.edges.filter(e => e.first_t != null && e.type !== "device").map(e => e.first_t!))).sort((a, b) => a - b), [graph]);
  const now = step == null ? null : timeline[Math.min(step, timeline.length - 1)];
  const maxA = useMemo(() => Math.max(1, ...graph.edges.map(e => e.amount ?? 0)), [graph]);

  useEffect(() => { setStep(null); setPlaying(false); }, [graph]);
  useEffect(() => {
    if (!playing) return;
    const id = window.setInterval(() => setStep(s => Math.min((s ?? -1) + 1, timeline.length - 1)), 900 / speed);
    return () => window.clearInterval(id);
  }, [playing, speed, timeline.length]);
  useEffect(() => { if (playing && step === timeline.length - 1) setPlaying(false); }, [playing, step, timeline.length]);

  const { nodes, edges } = useMemo(() => {
    const visibleEdges = graph.edges.filter(e => e.type === "device" || (e.amount ?? 0) >= minAmt);
    const touched = new Set<string>();
    const revealed = new Set<string>();
    visibleEdges.forEach(e => {
      touched.add(e.source); touched.add(e.target);
      if (now == null || e.type === "device" || (e.first_t ?? 0) <= now) { revealed.add(e.source); revealed.add(e.target); }
    });
    const nbr = new Set<string>();
    if (hoverNode) { nbr.add(hoverNode); visibleEdges.forEach(e => { if (e.source === hoverNode) nbr.add(e.target); if (e.target === hoverNode) nbr.add(e.source); }); }
    const nodes = graph.nodes.filter(n => n.center || touched.has(n.id)).map(n => {
      const flags: NodeFlags = { dim: !!hoverNode && !nbr.has(n.id), ghost: now != null && !revealed.has(n.id) && !n.center, sel: n.id === selected };
      const type = n.kind === "customer" ? "account" : n.kind === "device" ? "device" : "infra";
      const sub = n.center ? "This account" : n.hub ? "Hub of the ring" : n.customer_type ? ctype(n.customer_type) : "";
      return {
        id: n.id, type, position: pos.get(n.id) ?? { x: 0, y: 0 }, draggable: true, selectable: false,
        data: { ...n, ...flags, sub, label: kindLabel(n.kind), cash: n.kind === "atm_cash" || n.kind === "exchange" },
      };
    });
    const edges = visibleEdges.map(e => {
      const hidden = now != null && e.type !== "device" && (e.first_t ?? 0) > now;
      return {
        id: e.id, source: e.source, target: e.target, type: "money",
        data: {
          type: e.type ?? "money", amount: e.amount ?? 0, count: e.count ?? 1,
          w: e.amount ? 1.4 + 6.5 * Math.sqrt(e.amount / maxA) : 1.2, ratio: e.amount ? Math.sqrt(e.amount / maxA) : 0,
          cash: ["atm_cash", "exchange"].includes(kinds.get(e.target) ?? ""),
          hidden, flash: now != null && e.first_t === now,
          dim: !!hoverNode && e.source !== hoverNode && e.target !== hoverNode,
          show: hoverEdge === e.id || (!!hoverNode && (e.source === hoverNode || e.target === hoverNode)),
          motion,
        },
      };
    });
    return { nodes, edges };
  }, [graph, pos, kinds, maxA, minAmt, now, hoverNode, hoverEdge, selected, motion]);

  // React Flow measures each node after it first renders. If we hand it brand-new node objects on every
  // change (selection, hover, replay), those measurements are lost and the nodes stay hidden. So we keep
  // the nodes in state and only merge the changed data into them.
  const [rfNodes, setRfNodes, onNodesChange] = useNodesState<any>([]);
  const layoutKey = useMemo(() => ({}), [graph, minAmt]);
  const [lastKey, setLastKey] = useState<object | null>(null);
  useEffect(() => {
    setRfNodes(prev => {
      if (lastKey !== layoutKey) return nodes;                 // new graph or filter: take fresh layout
      const old = new Map(prev.map(n => [n.id, n]));
      return nodes.map(n => { const o = old.get(n.id); return o ? { ...o, type: n.type, data: n.data } : n; });
    });
    setLastKey(layoutKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [nodes]);

  // leave room for the toolbar (top) and replay bar + legend (bottom)
  const fit = useCallback(() => rf.fitView({ padding: { top: "70px", bottom: "110px", left: "24px", right: "24px" } as any, maxZoom: 1.15, duration: 350 }), [rf]);
  const ready = useNodesInitialized();
  useEffect(() => { if (ready) { const t = window.setTimeout(fit, 20); return () => window.clearTimeout(t); } }, [ready, layoutKey, fit]);

  return (
    <div className="canvas" style={{ height: "100%" }}>
      <div className="graph-tools no-print">
        {tools}
        <button className="btn icon" onClick={fit} title="Fit to view"><IconFit size={14} />Fit</button>
        <label className="filters amount-filter" title="Hide payments below this amount">
          <span>Min</span>
          <select value={minAmt} onChange={e => setMinAmt(Number(e.target.value))} aria-label="Minimum amount">
            {AMOUNTS.map(a => <option key={a} value={a}>{a ? inr(a) : "Any"}</option>)}
          </select>
        </label>
        <button className="btn icon" aria-pressed={motion} onClick={() => setMotion(m => !m)} title="Animate money moving along the lines"><IconFlow size={14} />Flow</button>
      </div>

      <ReactFlow
        nodes={rfNodes} edges={edges as any} nodeTypes={nodeTypes} edgeTypes={edgeTypes} onNodesChange={onNodesChange}
        minZoom={0.25} maxZoom={2}
        nodesConnectable={false} elementsSelectable={false} proOptions={{ hideAttribution: false }}
        onNodeClick={(_, n) => { if (n.type === "account") onSelect?.(n.id); }}
        onNodeMouseEnter={(_, n) => setHoverNode(n.id)} onNodeMouseLeave={() => setHoverNode(null)}
        onEdgeMouseEnter={(_, e) => setHoverEdge(e.id)} onEdgeMouseLeave={() => setHoverEdge(null)}
      >
        <Background variant={BackgroundVariant.Dots} gap={22} size={1.2} color="var(--grid)" />
      </ReactFlow>

      {timeline.length > 1 && (
        <div className="replay no-print">
          <button className="btn play" onClick={() => {
            if (playing) { setPlaying(false); return; }
            if (step == null || step >= timeline.length - 1) setStep(0);
            setPlaying(true);
          }} aria-label={playing ? "Pause replay" : "Replay payments in order"}>
            {playing ? <IconPause size={12} /> : <IconPlay size={12} />}
            {playing ? "Pause" : step != null && step < timeline.length - 1 ? "Resume" : "Replay"}
          </button>
          <input type="range" min={0} max={timeline.length - 1} value={step ?? timeline.length - 1}
                 onChange={e => { setPlaying(false); setStep(Number(e.target.value)); }} aria-label="Replay position" />
          <span className="replay-clock mono">{now != null ? clock(now) : `${timeline.length} moments`}</span>
          <div className="filters" role="group" aria-label="Replay speed">
            {[1, 3].map(s => <button key={s} aria-pressed={speed === s} onClick={() => setSpeed(s)}>{s}×</button>)}
          </div>
          {step != null && <button className="btn" onClick={() => { setPlaying(false); setStep(null); }}>Show all</button>}
        </div>
      )}

      <div className="graph-legend">
        <span className="lg"><i className="hi" />Risk 80+</span>
        <span className="lg"><i className="md" />Risk 50–79</span>
        <span className="lg"><i className="lo" />Low risk</span>
        <span className="lg"><i className="infra" />Merchant, ATM, exchange</span>
        <span className="lg cash">Gold line: cash leaving the bank</span>
        <span className="lg">Width = amount</span>
      </div>
    </div>
  );
}

/** Shows what went wrong instead of a blank canvas if the graph fails to draw. */
class GraphBoundary extends Component<{ children: ReactNode; resetKey: unknown }, { error: string | null }> {
  state = { error: null as string | null };
  static getDerivedStateFromError(e: Error) { return { error: e.message || String(e) }; }
  componentDidCatch(e: Error) { console.error("MuleNet graph failed:", e); }
  componentDidUpdate(prev: { resetKey: unknown }) { if (prev.resetKey !== this.props.resetKey && this.state.error) this.setState({ error: null }); }
  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div className="error" role="alert">
        <strong>The graph couldn't be drawn.</strong> <span className="muted">{this.state.error}</span>
        <button className="btn" style={{ marginLeft: 10 }} onClick={() => this.setState({ error: null })}>Try again</button>
      </div>
    );
  }
}

export default function FlowGraph(props: { graph: Graph; onSelect?: (id: string) => void; selected?: string; tools?: React.ReactNode }) {
  // Drop edges whose ends are missing so one bad record can't blank the whole canvas.
  const graph = useMemo(() => {
    const ids = new Set(props.graph.nodes.map(n => n.id));
    const seen = new Set<string>();
    return { nodes: props.graph.nodes, edges: props.graph.edges.filter(e => ids.has(e.source) && ids.has(e.target) && !seen.has(e.id) && (seen.add(e.id), true)) };
  }, [props.graph]);
  if (!graph.nodes.length) return <div className="empty"><h3>Nothing to draw</h3><p>This account has no payments to other accounts in the window.</p></div>;
  return <GraphBoundary resetKey={graph}><ReactFlowProvider><Inner {...props} graph={graph} /></ReactFlowProvider></GraphBoundary>;
}
