// Procedure detail: modality picker, flow diagram, and the selected step's requirements panel
// (issue: procedure flow view). Selecting a node calls selectStep so the chat follows along.
import { useEffect, useMemo, useState } from "react";
import { ReactFlow, Background, type Edge, type Node } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { api } from "../../api/client";
import type { ProcedureFlow } from "../../api/types";
import { useWorkspace } from "../../state/workspace";

export function ProcedureView({ procedureId }: { procedureId: string }) {
  const { modalityId, stepId, selectStep, selectProcedure } = useWorkspace();
  const [flow, setFlow] = useState<ProcedureFlow | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.procedures.flow(procedureId, modalityId ?? undefined).then(setFlow, (e) => setError(String(e)));
  }, [procedureId, modalityId]);

  const { nodes, edges } = useMemo(() => {
    const nodes: Node[] = (flow?.nodes ?? []).map((n, i) => ({
      id: n.step_id,
      position: { x: 0, y: i * 110 },
      data: { label: n.title },
      selected: n.step_id === stepId,
    }));
    const edges: Edge[] = (flow?.nodes ?? []).flatMap((n) =>
      n.next.map((to) => ({ id: `${n.step_id}-${to}`, source: n.step_id, target: to })),
    );
    return { nodes, edges };
  }, [flow, stepId]);

  const selected = flow?.nodes.find((n) => n.step_id === stepId);

  return (
    <div className="procedure">
      <button onClick={() => selectProcedure(null)}>←</button>
      {error && <p className="error">{error}</p>}
      <div className="procedure-body">
        <div className="flow">
          <ReactFlow nodes={nodes} edges={edges} onNodeClick={(_, n) => selectStep(n.id)} fitView>
            <Background />
          </ReactFlow>
        </div>
        <div className="requirements">
          {selected?.requirements.map((r) => (
            <div key={r.id} className={`req req-${r.kind}`}>
              <strong>{r.title}</strong>
              <p>{r.description}</p>
              {/* TODO(fill UI issue): "Emplena" button for kind === "form" → FillDialog. */}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
