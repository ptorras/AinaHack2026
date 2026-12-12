// Flow graph of a procedure (#133): the tràmit, one branch per modality (alternative ways to do
// it), each modality's steps left to right, and the related tràmits to do before / after it (#23).
// Clicking a step opens what it needs: an online form inside the app (web view, #116), a PDF in
// the viewer with the fill panel, or the link. #23 dropped a diagram because the raw flow is mostly
// a line of generic steps; what makes this one worth showing is the branching and the actions.
import { useMemo, useState } from "react";
import {
  Background,
  Controls,
  Handle,
  MarkerType,
  Position,
  ReactFlow,
  type Edge,
  type Node,
  type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { api } from "../../api/client";
import type { FlowNode, ProcedureDetail, ProcedureFlow, RelatedProcedure, Requirement, RequirementKind } from "../../api/types";
import { t } from "../../i18n/ca";
import { useWorkspace } from "../../state/workspace";

const COL_W = 230;
const ROW_H = 96;
const COLLAPSED_ROW_H = 58;
const EXPAND_ALL_UP_TO = 4; // more modalities than this: only the selected one starts expanded

type Kind = RequirementKind;
type Action = { label: string; run: () => void };

type StartData = { title: string; subtitle: string };
type ModalityData = { title: string; steps: number; expanded: boolean; selected: boolean };
type StepData = { title: string; kind: Kind; formats: string[]; selected: boolean; actionable: boolean };
type RelatedData = { title: string; side: "before" | "after"; inCatalogue: boolean };
type GraphNode =
  | Node<StartData, "start">
  | Node<ModalityData, "modality">
  | Node<StepData, "step">
  | Node<RelatedData, "related">;

/** What a requirement opens, or null when it is information only. */
function actionOf(req: Requirement, open: Openers): Action | null {
  const url = req.form_url || (req.submit_to?.startsWith("http") ? req.submit_to : null);
  if (!url) return null;
  if (req.kind === "form" && req.form_format === "web") return { label: t.flowOpenHere, run: () => open.web(url, req.title) };
  if (req.kind === "form" && req.form_format === "pdf") return { label: t.flowOpenPdf, run: () => open.pdf(url, req.title) };
  return { label: t.flowOpenTab, run: () => open.tab(url) };
}

interface Openers {
  web(url: string, title: string): void;
  pdf(url: string, title: string): void;
  tab(url: string): void;
}

/** Generic step titles are fine; empty ones (about 1 in 20) borrow their first requirement's. */
function stepTitle(node: FlowNode, index: number): string {
  return node.title.trim() || node.requirements[0]?.title || t.flowStep(index + 1);
}

/** The raw flow has no payment kind: "Fer el pagament" steps are recognised by their title. */
function stepKind(node: FlowNode): Kind {
  if (/pagament|pagar|abonar|taxa/i.test(node.title)) return "payment";
  return node.kind;
}

export function hasGraph(flows: ProcedureFlow[]): boolean {
  return flows.length > 1 || flows.some((f) => f.nodes.length > 1);
}

export function FlowGraph({ detail, flows }: { detail: ProcedureDetail; flows: ProcedureFlow[] }) {
  const selectProcedure = useWorkspace((s) => s.selectProcedure);
  const selectStep = useWorkspace((s) => s.selectStep);
  const stepId = useWorkspace((s) => s.stepId);
  const modalityId = useWorkspace((s) => s.modalityId);
  const openWeb = useWorkspace((s) => s.openWeb);
  const openPdf = useWorkspace((s) => s.openPdf);
  const [expanded, setExpanded] = useState<Set<string>>(() =>
    flows.length <= EXPAND_ALL_UP_TO
      ? new Set(flows.map((f) => f.modality_id))
      : new Set([modalityId ?? flows[0]?.modality_id].filter(Boolean) as string[]),
  );
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<{ url: string; message: string } | null>(null);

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
          .catch((e) => setError({ url, message: String((e as Error).message ?? e) }))
          .finally(() => setBusy(null));
      },
    }),
    [openWeb, openPdf],
  );

  const titles = useMemo(
    () => Object.fromEntries(detail.modalities.map((m) => [m.id, m.title])),
    [detail.modalities],
  );
  const single = flows.length === 1;
  const before = detail.related.filter((r) => r.kind === "before");
  const after = detail.related.filter((r) => r.kind === "after");
  const selectedModality = modalityId ?? flows[0]?.modality_id;

  const { nodes, edges } = useMemo(() => {
    const nodes: GraphNode[] = [];
    const edges: Edge[] = [];
    const edge = (source: string, target: string, dashed = false): Edge => ({
      id: `${source}->${target}`,
      source,
      target,
      type: "smoothstep",
      markerEnd: { type: MarkerType.ArrowClosed },
      style: dashed ? { strokeDasharray: "5 4" } : undefined,
    });

    // Rows: one per modality; collapsed ones are shorter.
    const rowY: number[] = [];
    let y = 0;
    for (const f of flows) {
      rowY.push(y);
      y += expanded.has(f.modality_id) || single ? ROW_H : COLLAPSED_ROW_H;
    }
    const middle = (y - ROW_H) / 2;
    const startCol = before.length ? 1 : 0;
    const stepCol0 = startCol + (single ? 1 : 2);

    before.forEach((r, i) => {
      nodes.push(relatedNode(r, 0, middle + (i - (before.length - 1) / 2) * ROW_H, "before"));
      edges.push(edge(`rel:${r.id}`, "start", true));
    });
    nodes.push({
      id: "start",
      type: "start",
      position: { x: startCol * COL_W, y: middle },
      data: {
        title: detail.title,
        subtitle: single ? titles[flows[0].modality_id] ?? "" : t.flowModalities(flows.length),
      },
    });

    let lastCol = stepCol0;
    const ends: string[] = [];
    flows.forEach((f, row) => {
      const isOpen = single || expanded.has(f.modality_id);
      let prev = "start";
      if (!single) {
        const id = `mod:${f.modality_id}`;
        nodes.push({
          id,
          type: "modality",
          position: { x: (startCol + 1) * COL_W, y: rowY[row] },
          data: {
            title: titles[f.modality_id] || f.modality_id,
            steps: f.nodes.length,
            expanded: isOpen,
            selected: f.modality_id === selectedModality,
          },
        });
        edges.push(edge("start", id));
        prev = id;
      }
      if (!isOpen) return;
      f.nodes.forEach((n, i) => {
        const id = `step:${f.modality_id}:${n.step_id}`;
        const formats = [...new Set(n.requirements.filter((r) => r.kind === "form").map((r) => r.form_format ?? ""))];
        nodes.push({
          id,
          type: "step",
          position: { x: (stepCol0 + i) * COL_W, y: rowY[row] },
          data: {
            title: stepTitle(n, i),
            kind: stepKind(n),
            formats: formats.filter((x) => x && x !== "unknown"),
            selected: stepId === n.step_id && f.modality_id === selectedModality,
            actionable: n.requirements.some((r) => actionOf(r, open) !== null),
          },
        });
        edges.push(edge(prev, id));
        prev = id;
        lastCol = Math.max(lastCol, stepCol0 + i);
      });
      if (prev !== "start") ends.push(prev);
    });

    after.forEach((r, i) => {
      const id = `rel:${r.id}`;
      nodes.push(relatedNode(r, (lastCol + 1) * COL_W, middle + (i - (after.length - 1) / 2) * ROW_H, "after"));
      // From the end of the selected (or only expanded) modality; from the tràmit when none is open.
      const from = ends.find((e) => e.startsWith(`step:${selectedModality}:`)) ?? ends[0] ?? "start";
      edges.push(edge(from, id, true));
    });
    return { nodes, edges };
  }, [flows, expanded, single, before, after, detail.title, titles, stepId, selectedModality, open]); // eslint-disable-line react-hooks/exhaustive-deps

  const flowOf = (mid: string) => flows.find((f) => f.modality_id === mid);
  const selected = (() => {
    const f = flowOf(selectedModality ?? "");
    const i = f?.nodes.findIndex((n) => n.step_id === stepId) ?? -1;
    return f && i >= 0 ? { node: f.nodes[i], index: i } : null;
  })();

  function onNodeClick(_: unknown, node: GraphNode) {
    if (node.type === "modality") {
      const mid = node.id.slice(4);
      selectProcedure(detail.id, mid);
      setExpanded((s) => {
        // Few modalities: each toggles on its own. Many: one open at a time, so the graph stays small.
        const next = new Set(flows.length > EXPAND_ALL_UP_TO ? [] : s);
        if (s.has(mid) && mid === selectedModality) next.delete(mid);
        else next.add(mid);
        return next;
      });
    } else if (node.type === "step") {
      const [, mid, ...rest] = node.id.split(":");
      const sid = rest.join(":");
      if (mid !== selectedModality) selectProcedure(detail.id, mid);
      selectStep(sid);
      // One thing to open: open it. Several: the panel below lists them.
      const actions = (flowOf(mid)?.nodes.find((n) => n.step_id === sid)?.requirements ?? [])
        .map((r) => actionOf(r, open))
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
      <p className="muted small">{t.flowHint}</p>
      {/* Remounted when branches open or close, so the view fits the new graph. */}
      <div className="flow-canvas" style={{ height: flows.length > EXPAND_ALL_UP_TO ? 540 : 380 }}>
        <ReactFlow<GraphNode>
          key={[...expanded].sort().join("|")}
          nodes={nodes}
          edges={edges}
          nodeTypes={NODE_TYPES}
          onNodeClick={onNodeClick}
          nodesDraggable={false}
          nodesConnectable={false}
          fitView
          fitViewOptions={{ padding: 0.15, maxZoom: 1 }}
          minZoom={0.2}
        >
          <Background gap={20} />
          <Controls showInteractive={false} />
        </ReactFlow>
      </div>
      {selected && (
        <StepDetail node={selected.node} index={selected.index} open={open} busy={busy} error={error} />
      )}
    </section>
  );
}

function relatedNode(r: RelatedProcedure, x: number, y: number, side: "before" | "after"): GraphNode {
  return { id: `rel:${r.id}`, type: "related", position: { x, y }, data: { title: r.title, side, inCatalogue: r.in_catalogue } };
}

function StepDetail({
  node,
  index,
  open,
  busy,
  error,
}: {
  node: FlowNode;
  index: number;
  open: Openers;
  busy: string | null;
  error: { url: string; message: string } | null;
}) {
  const rows = node.requirements.map((r) => ({ r, action: actionOf(r, open) }));
  return (
    <div className="flow-detail">
      <small className="muted">{t.flowSelected}</small>
      <strong>{stepTitle(node, index)}</strong>
      {rows.length === 0 && <p className="muted small">{t.flowStepEmpty}</p>}
      <ul className="proc-list">
        {rows.map(({ r, action }) => (
          <li key={r.id}>
            <span>
              {r.title}
              {r.form_format && r.form_format !== "unknown" && (
                <small className="muted"> ({r.form_format.toUpperCase()})</small>
              )}
              {r.description && <small className="muted block">{r.description}</small>}
              {error && error.url === r.form_url && (
                <small className="error block">
                  {t.procFormUnavailable}{" "}
                  <a href={error.url} target="_blank" rel="noopener noreferrer">{t.procOriginalLink}</a>
                </small>
              )}
            </span>
            {action && (
              <button disabled={busy !== null} onClick={action.run}>
                {busy && busy === r.form_url ? t.procOpening : action.label}
              </button>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

// ------------------------------------------------------------------------------------- nodes

const left = <Handle type="target" position={Position.Left} isConnectable={false} />;
const right = <Handle type="source" position={Position.Right} isConnectable={false} />;

function StartNode({ data }: NodeProps<Node<StartData, "start">>) {
  return (
    <div className="flow-node flow-start" title={data.title}>
      {left}
      <strong>{data.title}</strong>
      {data.subtitle && <small>{data.subtitle}</small>}
      {right}
    </div>
  );
}

function ModalityNode({ data }: NodeProps<Node<ModalityData, "modality">>) {
  return (
    <div className={`flow-node flow-modality${data.selected ? " selected" : ""}`} title={data.title}>
      {left}
      <span className="flow-toggle">{data.expanded ? "▾" : "▸"}</span>
      <span className="flow-text">{data.title}</span>
      <small>{data.steps}</small>
      {right}
    </div>
  );
}

function StepNode({ data }: NodeProps<Node<StepData, "step">>) {
  return (
    <div
      className={`flow-node flow-step flow-${data.kind}${data.selected ? " selected" : ""}${data.actionable ? " actionable" : ""}`}
      title={data.title}
    >
      {left}
      <small className="flow-kind">{t.flowKind[data.kind]}</small>
      <span className="flow-text">{data.title}</span>
      {data.formats.length > 0 && (
        <span className="flow-badges">
          {data.formats.map((f) => (
            <span key={f} className={`flow-badge flow-badge-${f}`}>{f === "web" ? "Web" : f.toUpperCase()}</span>
          ))}
        </span>
      )}
      {right}
    </div>
  );
}

function RelatedNode({ data }: NodeProps<Node<RelatedData, "related">>) {
  return (
    <div className={`flow-node flow-related${data.inCatalogue ? " actionable" : ""}`} title={data.title}>
      {left}
      <small className="flow-kind">{data.side === "before" ? t.flowBefore : t.flowAfter}</small>
      <span className="flow-text">{data.title}</span>
      {right}
    </div>
  );
}

const NODE_TYPES = { start: StartNode, modality: ModalityNode, step: StepNode, related: RelatedNode };
