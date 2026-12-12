// Workspace PDF viewer (#47): shows the real form with pdf.js and keeps its live handle in the store,
// so the fill dialog (#26) can collectFields() → plan → consent → applyValues(). AcroForm and XFA
// (most GenCat PDFs) both work. This component never decides values: it only shows, undoes and saves.
import { useEffect, useMemo, useRef, useState } from "react";
import { openPdfForm, type PdfForm } from "../../../../shared/pdf-fill/pdf-fill";
import { t } from "../../i18n/ca";
import { useWorkspace } from "../../state/workspace";
import type { FormRef } from "../../api/types";
import { useFillSync } from "./useFillSync";
import { FillPanel } from "../fill/FillPanel";

type PdfjsLibs = { pdfjsLib: unknown; viewerLib: unknown };
let pdfjs: Promise<PdfjsLibs> | null = null;

/** Load pdf.js on first use, so it stays out of the main bundle. */
function loadPdfjs(): Promise<PdfjsLibs> {
  pdfjs ??= (async () => {
    const [pdfjsLib, worker] = await Promise.all([
      import("pdfjs-dist"),
      import("pdfjs-dist/build/pdf.worker.min.mjs?url"),
      import("pdfjs-dist/web/pdf_viewer.css"),
    ]);
    pdfjsLib.GlobalWorkerOptions.workerSrc = worker.default;
    (globalThis as { pdfjsLib?: unknown }).pdfjsLib = pdfjsLib; // pdf_viewer.mjs reads it from here
    const viewerLib = await import("pdfjs-dist/web/pdf_viewer.mjs");
    return { pdfjsLib, viewerLib };
  })();
  return pdfjs;
}

const KIND_LABEL: Record<PdfForm["kind"], string> = {
  acroform: t.pdfKindAcroform,
  xfa: t.pdfKindXfa,
  flat: t.pdfKindFlat,
};

export function PdfFormViewer() {
  const { pdf, pdfForm, openPdf, closePdf, setPdfForm, panelOpen, setPanelOpen } = useWorkspace();
  const plan = useWorkspace((s) => s.fill?.plan ?? null);
  const host = useRef<HTMLDivElement>(null);
  const picker = useRef<HTMLInputElement>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);

  useEffect(() => {
    if (!pdf || !host.current) return;
    setError(null);
    setNote(null);
    // A fresh container per load: StrictMode or a quick reopen can overlap two loads.
    const container = document.createElement("div");
    container.className = "pdf-container";
    container.innerHTML = '<div class="pdfViewer"></div>';
    host.current.append(container);
    let form: PdfForm | null = null;
    let cancelled = false;
    (async () => {
      const libs = await loadPdfjs();
      const source = "url" in pdf ? { url: pdf.url } : { data: new Uint8Array(await pdf.file.arrayBuffer()) };
      // StrictMode mounts twice: don't start a load that was already cancelled (pdf.js would
      // otherwise reject its pending renders with "Transport destroyed" when it is torn down).
      if (cancelled) return;
      form = await openPdfForm({ ...libs, container, source, assetsBase: "/pdfjs/" });
      if (cancelled) return void form.destroy();
      setPdfForm(form);
      if (import.meta.env.DEV) (window as { __pdfForm?: PdfForm }).__pdfForm = form; // debugging / #26 dev
    })().catch((e) => !cancelled && setError(String(e)));
    return () => {
      cancelled = true;
      form?.destroy();
      container.remove();
      setPdfForm(null);
    };
  }, [pdf, setPdfForm]);

  const fields = useMemo(() => pdfForm?.collectFields() ?? [], [pdfForm]);
  useFillSync(pdfForm);
  const fieldCount = fields.length;
  const formRef = useMemo<FormRef | null>(
    () => (pdf ? { kind: "pdf", ref: "url" in pdf ? pdf.url : pdf.title } : null),
    [pdf],
  );

  /** Writes each mapped key's name or template (not a value) into the text fields, to check the plan by eye. */
  function preview() {
    if (!pdfForm || !plan) return;
    const text = new Set(fields.filter((f) => f.field_type === "text").map((f) => f.field_id));
    const values = Object.fromEntries(
      plan.items.filter((i) => text.has(i.field_id)).map((i) => [i.field_id, i.template ?? i.vault_key ?? ""]),
    );
    const n = pdfForm.applyValues(values).applied.length;
    // That apply replaced the previous one: put the user's answers back on top (#71).
    const fill = useWorkspace.getState().fill;
    if (fill) pdfForm.applyValues({ ...fill.answers, ...fill.typed }, { merge: true });
    setNote(t.mapPreviewed(n));
  }

  async function download() {
    if (!pdfForm || !pdf) return;
    const bytes = await pdfForm.save();
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([bytes as BlobPart], { type: "application/pdf" }));
    a.download = `${pdf.title.replace(/\.pdf$/i, "")}_emplenat.pdf`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 10_000);
  }

  function undo() {
    const { restored } = pdfForm!.undo();
    setNote(restored ? t.pdfUndone(restored) : t.pdfNothingToUndo);
    // If that undid the vault fill (#26), its rows are no longer "omplert": keep only fields that
    // still have a value (checked here, on the trusted side; nothing is stored).
    const { fill, setFilled } = useWorkspace.getState();
    if (restored && fill?.filled.length) setFilled(Object.keys(pdfForm!.readValues(fill.filled)), true);
  }

  if (!pdf) return null;
  return (
    <div className="pdf-viewer">
      <div className="pdf-toolbar">
        <strong className="pdf-title">{pdf.title}</strong>
        {pdfForm ? (
          <span className={`pdf-kind pdf-kind-${pdfForm.kind}`}>
            {KIND_LABEL[pdfForm.kind]}
            {pdfForm.kind !== "flat" && ` · ${t.pdfFields(fieldCount)}`}
          </span>
        ) : (
          !error && <span className="hint">{t.pdfLoading}</span>
        )}
        {note && <span className="hint">{note}</span>}
        <span className="spacer" />
        <button className={panelOpen ? "" : "primary"} disabled={!fieldCount} onClick={() => setPanelOpen(!panelOpen)}>
          {panelOpen ? t.mapHide : t.mapAnalyse}
        </button>
        {panelOpen && (
          <button disabled={!plan?.items.length} onClick={preview}>{t.mapPreview}</button>
        )}
        <button disabled={!pdfForm || pdfForm.kind === "flat"} onClick={undo}>{t.pdfUndo}</button>
        <button disabled={!pdfForm} onClick={() => download().catch((e) => setError(String(e)))}>
          {t.pdfDownload}
        </button>
        <button onClick={() => picker.current?.click()}>{t.pdfOpenLocal}</button>
        <input
          ref={picker}
          type="file"
          accept="application/pdf,.pdf"
          hidden
          onChange={(e) => {
            const file = e.target.files?.[0];
            if (file) openPdf({ title: file.name, file });
            e.target.value = "";
          }}
        />
        <button onClick={closePdf} aria-label={t.pdfClose}>✕</button>
      </div>
      {error && <p className="error">{t.pdfError}: {error}</p>}
      {pdfForm?.kind === "flat" && <p className="hint">{t.pdfFlatHint}</p>}
      <div className="pdf-body">
        <div ref={host} className="pdf-host" />
        {panelOpen && formRef && (
          <aside className="fill-side">
            <FillPanel title={pdf.title} form={formRef} fields={fields} pdfForm={pdfForm} />
          </aside>
        )}
      </div>
    </div>
  );
}
