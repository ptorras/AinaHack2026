// Flow graph of a procedure (#133), top to bottom: each modality (way of doing the tràmit) is a
// column of numbered steps, with related tràmits above ("abans") and below ("després", #23).
// Every modality is always visible (accessibility first: nothing hidden behind a picker), four per
// row; more wrap onto new rows, so the graph stays at a readable size. It is the map of the step
// cards below (#188): drawn like them (number circle, the same border), each step with a coloured
// dot per thing it opens (the cards' button colours); a click opens its card, and the card under
// the pointer lights up its node. Shown only when there are branches: a single modality is a
// straight line, and the numbered cards already show it.
import { useEffect, useMemo, useRef } from "react";
import { Handle, MarkerType, Position, ReactFlow, useNodesState, type Edge, type Node, type NodeProps, type ReactFlowInstance } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import type { ProcedureDetail, ProcedureFlow, RelatedProcedure } from "../../api/types";
import { t } from "../../i18n/ca";
import { useWorkspace } from "../../state/workspace";
import { cardId, requirementKind, stepTitle, type ActionKind } from "./StepCards";

const COL_W = 300; // column pitch
const ROW_H = 84; // step pitch
const FIT = { padding: { top: 12, bottom: 12, left: 12, right: 12 }, maxZoom: 1 };
const PER_ROW = 3; // modalities per row (3 fit the main pane at full size); more wrap onto the next row

type HeadData = { title: string; selected: boolean };
type StepData = { n: number; title: string; kinds: ActionKind[]; selected: boolean; hovered: boolean };
type RelatedData = { title: string; label: string; inCatalogue: boolean };
type GraphNode = Node<HeadData, "head"> | Node<StepData, "step"> | Node<RelatedData, "related">;

/** The flows worth a graph: modalities without steps are left out (25 tràmits have one), and a
 * tràmit gets a graph only when it branches, with 2+ modalities (else null: the cards suffice). */
export function graphable(flows: ProcedureFlow[]): ProcedureFlow[] | null {
  const withSteps = flows.filter((f) => f.nodes.length > 0);
  return withSteps.length > 1 ? withSteps : null;
}

/** `hovered`: the cardId of the step card under the pointer or focus, lit up here. */
export function FlowGraph({ detail, flows, hovered }: { detail: ProcedureDetail; flows: ProcedureFlow[]; hovered?: string | null }) {
  const selectProcedure = useWorkspace((s) => s.selectProcedure);
  const selectStep = useWorkspace((s) => s.selectStep);
  const stepId = useWorkspace((s) => s.stepId);
  const modalityId = useWorkspace((s) => s.modalityId);
  const canvas = useRef<HTMLDivElement>(null);
  const flow = useRef<ReactFlowInstance<GraphNode> | null>(null);

  // fitView fits once, for the size the canvas had then. The graph stays mounted, hidden, under an
  // open form (WorkspaceTab), so it can be laid out at zero size or the column can change width
  // meanwhile: fit again whenever the canvas is resized, so it never comes back empty or off-centre.
  useEffect(() => {
    const el = canvas.current;
    if (!el) return;
    const ro = new ResizeObserver(([entry]) => {
      if (entry.contentRect.width > 0 && entry.contentRect.height > 0) void flow.current?.fitView(FIT);
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const titles = useMemo(() => Object.fromEntries(detail.modalities.map((m) => [m.id, m.title])), [detail.modalities]);
  const current = flows.find((f) => f.modality_id === modalityId) ?? flows[0];
  const heads = flows.length > 1; // several ways of doing it: each column starts with its name
  const before = useMemo(() => detail.related.filter((r) => r.kind === "before"), [detail.related]);
  const after = useMemo(() => detail.related.filter((r) => r.kind === "after"), [detail.related]);

  const { nodes, edges, height } = useMemo(() => {
    const nodes: GraphNode[] = [];
    const edges: Edge[] = [];
    const edge = (source: string, target: string, dashed = false): Edge => ({
      id: `${source}->${target}`,
      source,
      target,
      type: "smoothstep",
      markerEnd: { type: MarkerType.ArrowClosed, width: 14, height: 14, color: "#bbb" },
      style: { stroke: "#bbb", ...(dashed ? { strokeDasharray: "4 4" } : {}) },
    });
    const rows: ProcedureFlow[][] = [];
    for (let i = 0; i < flows.length; i += PER_ROW) rows.push(flows.slice(i, i + PER_ROW));
    const width = Math.min(flows.length, PER_ROW) * COL_W;
    const centre = (count: number, i: number) => (width - count * COL_W) / 2 + i * COL_W;

    let y = 0;
    if (before.length) {
      before.forEach((r, i) => nodes.push(related(r, centre(before.length, i), 0, t.flowBefore)));
      y += ROW_H;
    }
    let lasts: string[] = []; // ends of the last row, for the "després" tràmits
    rows.forEach((row, r) => {
      const firsts: string[] = [];
      lasts = [];
      let rowBottom = y;
      row.forEach((f, col) => {
        const x = centre(row.length, col);
        let at = y;
        let prev: string | null = null;
        if (heads) {
          const id = `head:${f.modality_id}`;
          nodes.push({ id, type: "head", position: { x, y: at }, data: { title: titles[f.modality_id] || f.modality_id, selected: f.modality_id === current.modality_id } });
          prev = id;
          firsts.push(id);
          at += ROW_H;
        }
        f.nodes.forEach((n, i) => {
          // The position is part of the id: a modality can list two steps with the same step_id.
          const id = `step:${f.modality_id}:${i}:${n.step_id}`;
          nodes.push({
            id,
            type: "step",
            position: { x, y: at },
            data: {
              n: i + 1,
              title: stepTitle(n, i),
              kinds: [...new Set(n.requirements.map(requirementKind).filter((k): k is ActionKind => k !== null))],
              selected: stepId === n.step_id && f.modality_id === current.modality_id,
              hovered: hovered === cardId(f.modality_id, i),
            },
          });
          if (prev) edges.push(edge(prev, id));
          else firsts.push(id);
          prev = id;
          at += ROW_H;
        });
        if (prev) lasts.push(prev);
        rowBottom = Math.max(rowBottom, at);
      });
      if (r === 0) before.forEach((rel) => firsts.forEach((f) => edges.push(edge(`rel:${rel.id}`, f, true))));
      y = rowBottom + (r < rows.length - 1 ? ROW_H / 2 : 0); // a gap between rows
    });
    if (after.length) {
      after.forEach((r, i) => nodes.push(related(r, centre(after.length, i), y, t.flowAfter)));
      after.forEach((r) => lasts.forEach((l) => edges.push(edge(l, `rel:${r.id}`, true))));
      y += ROW_H;
    }
    return { nodes, edges, height: y + 24 };
  }, [flows, heads, before, after, titles, stepId, current, hovered]); // eslint-disable-line react-hooks/exhaustive-deps

  // React Flow measures each node once and shows it only when measured. New node objects (a
  // selection, a hovered card) would drop the measures and leave the graph blank, so the measures
  // live here and carry over to the rebuilt nodes.
  const [shown, setShown, onNodesChange] = useNodesState<GraphNode>(nodes);
  useEffect(() => {
    setShown((prev) => {
      const measured = new Map(prev.map((n) => [n.id, n.measured]));
      return nodes.map((n) => ({ ...n, measured: measured.get(n.id) }) as GraphNode);
    });
  }, [nodes]);

  function onNodeClick(_: unknown, node: GraphNode) {
    if (node.type === "head") {
      selectProcedure(detail.id, node.id.slice(5));
    } else if (node.type === "step") {
      const [, mid, , ...rest] = node.id.split(":");
      const sid = rest.join(":");
      if (mid !== current.modality_id) selectProcedure(detail.id, mid);
      selectStep(sid); // its card below opens and comes into view
    } else if (node.type === "related") {
      const r = detail.related.find((x) => `rel:${x.id}` === node.id);
      if (r?.in_catalogue) selectProcedure(r.id);
      else if (r?.url) window.open(r.url, "_blank", "noopener,noreferrer");
    }
  }

  return (
    <section className="proc-section flow">
      <h3>{t.flowTitle}</h3>
      {/* As tall as the graph and at full size: the page scrolls as usual, no zoom or panning needed. */}
      <div className="flow-canvas" ref={canvas} style={{ height }}>
        <ReactFlow<GraphNode>
          nodes={shown}
          onNodesChange={onNodesChange}
          edges={edges}
          nodeTypes={NODE_TYPES}
          onNodeClick={onNodeClick}
          // The app has one light palette; without this the canvas follows the OS theme (#153).
          forceColorMode="light"
          // The library's MIT licence allows hiding its credit; the app's footer-free look needs it.
          proOptions={{ hideAttribution: true }}
          nodesDraggable={false}
          nodesConnectable={false}
          onInit={(instance) => (flow.current = instance)}
          fitView
          fitViewOptions={FIT}
          minZoom={0.5}
          zoomOnScroll={false}
          panOnScroll={false}
          panOnDrag={false}
          preventScrolling={false}
          zoomOnDoubleClick={false}
        />
      </div>
      <p className="hint small">{t.flowHintCards}</p>
    </section>
  );
}

function related(r: RelatedProcedure, x: number, y: number, label: string): GraphNode {
  return { id: `rel:${r.id}`, type: "related", position: { x, y }, data: { title: r.title, label, inCatalogue: r.in_catalogue } };
}

// ------------------------------------------------------------------------------------- nodes

const top = <Handle type="target" position={Position.Top} isConnectable={false} />;
const bottom = <Handle type="source" position={Position.Bottom} isConnectable={false} />;

function HeadNode({ data }: NodeProps<Node<HeadData, "head">>) {
  return (
    <div className={`flow-node flow-head${data.selected ? " selected" : ""}`} title={data.title}>
      {top}
      <span className="flow-text">{data.title}</span>
      {bottom}
    </div>
  );
}

function StepNode({ data }: NodeProps<Node<StepData, "step">>) {
  return (
    <div className={`flow-node flow-step actionable${data.selected ? " selected" : ""}${data.hovered ? " hovered" : ""}`} title={data.title}>
      {top}
      <span className="flow-n">{data.n}</span>
      <span className="flow-text">{data.title}</span>
      {data.kinds.length > 0 && (
        <span className="flow-dots" aria-hidden="true">
          {data.kinds.map((k) => <span key={k} className={`flow-dot icon-${k}`} />)}
        </span>
      )}
      {bottom}
    </div>
  );
}

function RelatedNode({ data }: NodeProps<Node<RelatedData, "related">>) {
  return (
    <div className={`flow-node flow-related${data.inCatalogue ? " actionable" : ""}`} title={data.title}>
      {top}
      <small>{data.label}</small>
      <span className="flow-text">{data.title}</span>
      {bottom}
    </div>
  );
}

const NODE_TYPES = { head: HeadNode, step: StepNode, related: RelatedNode };
