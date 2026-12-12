import { useEffect } from "react";
import { WebFrame } from "../demo/WebFrame";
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

  // ?pdf=/demo/form.pdf opens the viewer directly (demos and manual testing).
  useEffect(() => {
    const url = new URLSearchParams(location.search).get("pdf");
    if (url) openPdf({ url, title: decodeURIComponent(url.split("/").pop() || "form.pdf") });
  }, [openPdf]);

  if (web) return <WebFrame {...web} />;
  if (pdf) return <PdfFormViewer />;
  if (mapping) return <FormMappingView {...mapping} onClose={closeMapping} />;
  return procedureId ? <ProcedureView procedureId={procedureId} /> : <ProcedureBrowser />;
}
