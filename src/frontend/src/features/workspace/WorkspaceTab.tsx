import { useWorkspace } from "../../state/workspace";
import { ProcedureBrowser } from "./ProcedureBrowser";
import { ProcedureView } from "./ProcedureView";

export function WorkspaceTab() {
  const procedureId = useWorkspace((s) => s.procedureId);
  return procedureId ? <ProcedureView procedureId={procedureId} /> : <ProcedureBrowser />;
}
