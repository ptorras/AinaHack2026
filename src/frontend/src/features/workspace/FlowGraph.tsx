// Flow graph of a procedure (#133), top to bottom: each modality (way of doing the tràmit) is a
// column of numbered steps, with related tràmits above ("abans") and below ("després", #23).
// Every modality is always visible (accessibility first: nothing hidden behind a picker), four per
// row; more wrap onto new rows, so the graph stays at a readable size. Clicking a step opens what it
// needs: an online form inside the app (web view, #116), a PDF in the viewer with the
// fill panel, or the link. Steps with several options list them below the graph.
// Styled like the rest of the app: plain boxes, thin grey borders, the one blue accent.
import { useEffect, useMemo, useRef, useState } from "react";
import { Handle, MarkerType, Position, ReactFlow, type Edge, type Node, type NodeProps, type ReactFlowInstance } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { api } from "../../api/client";
import type { FlowNode, ProcedureDetail, ProcedureFlow, RelatedProcedure, Requirement } from "../../api/types";
import { t } from "../../i18n/ca";
import { useWorkspace } from "../../state/workspace";

const COL_W = 240; // column pitch
const ROW_H = 84; // step pitch
const PER_ROW = 4; // modalities per row; more wrap onto the next row
const FIT = { padding: { top: 12, bottom: 12, left: 12, right: 12 }, maxZoom: 1 };

type Action = { label: string; run: () => void };
interface Openers {
  web(url: string, title: string): void;
  pdf(url: string, title: string): void;
  tab(url: string): void;
}

type HeadData = { title: string; selected: boolean };
type StepData = { n: number; title: string; meta: string; selected: boolean; actionable: boolean };
type RelatedData = { title: string; label: string; inCatalogue: boolean };
type GraphNode = Node<HeadData, "head"> | Node<StepData, "step"> | Node<RelatedData, "related">;

/** What a requirement opens, or null when it is information only. */
function actionOf(req: Requirement, open: Openers): Action | null {
  const url = req.form_url || (req.submit_to?.startsWith("http") ? req.submit_to : null);
  if (!url) return null;
  if (req.kind === "form" && req.form_format === "web") return { label: t.flowOpenHere, run: () => open.web(url, req.title) };
  if (req.kind === "form" && req.form_format === "pdf") return { label: t.flowOpenPdf, run: () => open.pdf(url, req.title) };
  return { label: t.flowOpenTab, run: () => open.tab(url) };
}

/** Step titles are mostly generic; empty ones (about 1 in 20) borrow their first requirement's. */
function stepTitle(node: FlowNode, index: number): string {
  return node.title.trim() || node.requirements[0]?.title || t.flowStep(index + 1);
}

/** One muted line under the title: the form formats, or what kind of step it is. */
function stepMeta(node: FlowNode): string {
  const formats = [...new Set(node.requirements.filter((r) => r.kind === "form").map((r) => r.form_format))]
    .filter((f): f is "pdf" | "web" | "docx" | "xlsx" => !!f && f !== "unknown")
    .map((f) => (f === "web" ? "Web" : f.toUpperCase()));
  if (formats.length) return formats.join(" · ");
  if (/pagament|pagar|abonar|taxa/i.test(node.title)) return t.flowKind.payment;
  if (node.kind === "in_person") return t.flowKind.in_person;
  return "";
}

/** The flows worth a graph: modalities without steps are left out (25 tràmits have one), and a
 * tràmit gets a graph only when some modality has 2+ steps (else null: no graph, no box). */
export function graphable(flows: ProcedureFlow[]): ProcedureFlow[] | null {
  const withSteps = flows.filter((f) => f.nodes.length > 0);
  return withSteps.some((f) => f.nodes.length > 1) ? withSteps : null;
}

export function FlowGraph({ detail, flows }: { detail: ProcedureDetail; flows: ProcedureFlow[] }) {
  const selectProcedure = useWorkspace((s) => s.selectProcedure);
  const selectStep = useWorkspace((s) => s.selectStep);
  const stepId = useWorkspace((s) => s.stepId);
  const modalityId = useWorkspace((s) => s.modalityId);
  const openWeb = useWorkspace((s) => s.openWeb);
  const openPdf = useWorkspace((s) => s.openPdf);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null); // url of a PDF that could not be opened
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

  const open: Openers = useMemo(
    () => ({
      web: (url, title) => openWeb({ url, title }),
      tab: (url) => void window.open(url, "_blank", "noopener,noreferrer"),
      pdf: (url, title) => {
        // The backend downloads the PDF (gencat.cat only) and serves its copy to the viewer.
        setBusy(url);
        setError(null);
        api.forms
          .fetch(url)
          .then((ref) => openPdf({ url: `/api/forms/files/${ref.ref}`, title }))
          .catch(() => setError(url))
          .finally(() => setBusy(null));
      },
    }),
    [openWeb, openPdf],
  );
  // Out of term (#139): the steps can be read, but nothing opens (forms, online links).
  const act = (req: Requirement) => (detail.in_term ? actionOf(req, open) : null);

  const titles = useMemo(() => Object.fromEntries(detail.modalities.map((m) => [m.id, m.title])), [detail.modalities]);
  const current = flows.find((f) => f.modality_id === modalityId) ?? flows[0];
  const heads = flows.length > 1; // several ways of doing it: each column starts with its name
  const before = detail.related.filter((r) => r.kind === "before");
  const after = detail.related.filter((r) => r.kind === "after");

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
          const id = `step:${f.modality_id}:${n.step_id}`;
          nodes.push({
            id,
            type: "step",
            position: { x, y: at },
            data: {
              n: i + 1,
              title: stepTitle(n, i),
              meta: stepMeta(n),
              selected: stepId === n.step_id && f.modality_id === current.modality_id,
              actionable: n.requirements.some((req) => act(req) !== null),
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
  }, [flows, heads, before, after, titles, stepId, current, open]); // eslint-disable-line react-hooks/exhaustive-deps

  const selected = (() => {
    const i = current.nodes.findIndex((n) => n.step_id === stepId);
    return i >= 0 ? { node: current.nodes[i], index: i } : null;
  })();

  function onNodeClick(_: unknown, node: GraphNode) {
    if (node.type === "head") {
      selectProcedure(detail.id, node.id.slice(5));
    } else if (node.type === "step") {
      const [, mid, ...rest] = node.id.split(":");
      const sid = rest.join(":");
      if (mid !== current.modality_id) selectProcedure(detail.id, mid);
      selectStep(sid);
      // One thing to open: open it. Several: the list below the graph shows them.
      const actions = (flows.find((f) => f.modality_id === mid)?.nodes.find((n) => n.step_id === sid)?.requirements ?? [])
        .map(act)
        .filter((a): a is Action => a !== null);
      if (actions.length === 1) actions[0].run();
    } else if (node.type === "related") {
      const r = detail.related.find((x) => `rel:${x.id}` === node.id);
      if (r?.in_catalogue) selectProcedure(r.id);
      else if (r?.url) open.tab(r.url);
    }
  }

  return (
    <section className="proc-section flow">
      <h3>{t.flowTitle}</h3>
      {/* As tall as the graph and at full size: the page scrolls as usual, no zoom or panning needed. */}
      <div className="flow-canvas" ref={canvas} style={{ height }}>
        <ReactFlow<GraphNode>
          nodes={nodes}
          edges={edges}
          nodeTypes={NODE_TYPES}
          onNodeClick={onNodeClick}
          // The app has one light palette; without this the canvas follows the OS theme (#153).
          forceColorMode="light"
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
      <p className="hint small">{t.flowHint}</p>
      {selected && <StepDetail node={selected.node} index={selected.index} act={act} busy={busy} error={error} />}
    </section>
  );
}

function related(r: RelatedProcedure, x: number, y: number, label: string): GraphNode {
  return { id: `rel:${r.id}`, type: "related", position: { x, y }, data: { title: r.title, label, inCatalogue: r.in_catalogue } };
}

function StepDetail(props: {
  node: FlowNode;
  index: number;
  act: (req: Requirement) => Action | null;
  busy: string | null;
  error: string | null;
}) {
  const { node, index, act, busy, error } = props;
  return (
    <div className="flow-detail">
      <h4>
        {index + 1}. {stepTitle(node, index)}
      </h4>
      {node.requirements.length === 0 && <p className="hint small">{t.flowStepEmpty}</p>}
      <ul className="proc-list">
        {node.requirements.map((r) => {
          const action = act(r);
          return (
            <li key={r.id}>
              <span>
                {r.title}
                {r.form_format && r.form_format !== "unknown" && <small className="muted"> ({r.form_format.toUpperCase()})</small>}
                {r.description && <small className="muted block">{r.description}</small>}
                {error && error === r.form_url && (
                  <small className="error block">
                    {t.procFormUnavailable}{" "}
                    <a href={error} target="_blank" rel="noopener noreferrer">{t.procOriginalLink}</a>
                  </small>
                )}
              </span>
              {action && (
                <button disabled={busy !== null} onClick={action.run}>
                  {busy && busy === r.form_url ? t.procOpening : action.label}
                </button>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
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
    <div className={`flow-node${data.selected ? " selected" : ""}${data.actionable ? " actionable" : ""}`} title={data.title}>
      {top}
      <span className="flow-text">
        <span className="flow-n">{data.n}.</span> {data.title}
      </span>
      {data.meta && <small>{data.meta}</small>}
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
