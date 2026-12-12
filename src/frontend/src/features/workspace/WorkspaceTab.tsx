import { useEffect } from "react";
import { WebFrame } from "./WebFrame";
import { useWorkspace } from "../../state/workspace";
import { FormMappingView } from "../fill/FormMappingView";
import { PdfFormViewer } from "./PdfFormViewer";
import { ProcedureBrowser } from "./ProcedureBrowser";
import { ProcedureView } from "./ProcedureView";

export function WorkspaceTab() {
  const procedureId = useWorkspace((s) => s.procedureId);
  const pdf = useWorkspace((s) => s.pdf);
  const web = useWorkspace((s) => s.web);
  const openPdf = useWorkspace((s) => s.openPdf);
  const mapping = useWorkspace((s) => s.mapping);
  const closeMapping = useWorkspace((s) => s.closeMapping);

  // ?pdf=/demo/form.pdf opens the viewer directly, ?procedure=10124 a procedure (demos and testing).
  useEffect(() => {
    const params = new URLSearchParams(location.search);
    const url = params.get("pdf");
    if (url) openPdf({ url, title: decodeURIComponent(url.split("/").pop() || "form.pdf") });
    const procedure = params.get("procedure");
    if (procedure) useWorkspace.getState().selectProcedure(procedure);
    // Once only: the workspace remounts per tràmit tab (#142), and a new tab must start empty.
    if (url || procedure) history.replaceState(null, "", location.pathname);
  }, [openPdf]);

  const viewer = web ? (
    <WebFrame {...web} />
  ) : pdf ? (
    <PdfFormViewer />
  ) : mapping ? (
    <FormMappingView {...mapping} onClose={closeMapping} />
  ) : null;

  // The procedure stays mounted, hidden, while a form is open over it: going back must find the
  // flow graph as it was (its fetched data, the React Flow canvas, the selected step), not a fresh
  // remount that reloads it and, when that reload fails, shows no graph at all.
  return (
    <>
      {viewer}
      <div hidden={viewer !== null}>
        {procedureId ? <ProcedureView procedureId={procedureId} /> : <ProcedureBrowser />}
      </div>
    </>
  );
}
