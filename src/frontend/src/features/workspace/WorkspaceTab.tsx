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

  // ?pdf=/demo/form.pdf opens the viewer directly, ?procedure=10124 a procedure, ?web=<url> a site in
  // the web view (demos and testing).
  useEffect(() => {
    const params = new URLSearchParams(location.search);
    const url = params.get("pdf");
    if (url) openPdf({ url, title: decodeURIComponent(url.split("/").pop() || "form.pdf") });
    const procedure = params.get("procedure");
    if (procedure) useWorkspace.getState().selectProcedure(procedure);
    const webUrl = params.get("web");
    if (webUrl && /^https?:\/\//.test(webUrl)) useWorkspace.getState().openWeb({ url: webUrl, title: new URL(webUrl).host });
    // Once only: the workspace remounts per tràmit tab (#142), and a new tab must start empty.
    if (url || procedure || webUrl) history.replaceState(null, "", location.pathname);
  }, [openPdf]);

  if (web) return <WebFrame {...web} />;
  if (pdf) return <PdfFormViewer />;
  if (mapping) return <FormMappingView {...mapping} onClose={closeMapping} />;
  return procedureId ? <ProcedureView procedureId={procedureId} /> : <ProcedureBrowser />;
}
