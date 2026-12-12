// Official tràmit pages inside the app (#116). In a plain browser GenCat and VÀLid refuse to be
// framed (CSP frame-ancestors, X-Frame-Options); the desktop app (src/desktop, Electron) lifts that
// for those hosts, and also lets the Workspace read and fill the page's form like the PDF viewer:
// "Emplena amb les meves dades" collects the fields and opens the fill panel beside the page.
// The frame's content is cross-origin: the app only reaches it through window.ainaDesktop.
import { useEffect, useRef, useState } from "react";
import { t } from "../../i18n/ca";
import { useWorkspace } from "../../state/workspace";
import type { WebSource } from "../../state/workspace";
import type { PdfFormField } from "../../../../shared/pdf-fill/pdf-fill";
import { FillPanel } from "../fill/FillPanel";
import { useFillSync } from "../workspace/useFillSync";
import { desktop, openWebFrameForm, type WebFrameForm } from "./webFrameForm";

const TEXT = {
  browserOnly:
    "En un navegador normal el web oficial no es deixa incrustar i surt un error. Obre l'app d'escriptori (make desktop) per veure'l i emplenar-lo aquí.",
  detecting: "Buscant el formulari…",
  noFields: "No hi ha cap camp per emplenar en aquesta pàgina. Quan arribis al formulari, torna-ho a provar.",
  pageChanged: "La pàgina ha canviat: camps actualitzats.",
  redetect: "Torna a detectar",
};

export function WebFrame({ url, title }: WebSource) {
  const closeWeb = useWorkspace((s) => s.closeWeb);
  const setPdfForm = useWorkspace((s) => s.setPdfForm);
  const panelOpen = useWorkspace((s) => s.panelOpen);
  const setPanelOpen = useWorkspace((s) => s.setPanelOpen);
  const [form, setForm] = useState<WebFrameForm | null>(null);
  const [fields, setFields] = useState<PdfFormField[]>([]);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const current = useRef<WebFrameForm | null>(null);

  useFillSync(form);

  async function detect(openPanel: boolean, message: string | null = null) {
    setBusy(true);
    setError(null);
    setNote(message);
    try {
      const opened = await openWebFrameForm();
      await current.current?.destroy();
      current.current = opened.form;
      setForm(opened.form);
      setFields(opened.fields);
      setPdfForm(opened.form);
      if (!opened.fields.length) setNote(TEXT.noFields);
      if (openPanel && opened.fields.length) setPanelOpen(true);
    } catch (e) {
      setError(String((e as Error).message ?? e));
    } finally {
      setBusy(false);
    }
  }

  // The site went to its next step (login done, next page of the form): collect again.
  useEffect(() => form?.onPageChange(() => void detect(false, TEXT.pageChanged)), [form]); // eslint-disable-line react-hooks/exhaustive-deps

  // Leaving the web view stops polling the frame and clears the form handle.
  useEffect(
    () => () => {
      void current.current?.destroy();
      useWorkspace.getState().setPdfForm(null);
    },
    [url],
  );

  async function undo() {
    if (!form) return;
    const { restored } = await form.undoAsync();
    setNote(restored ? t.pdfUndone(restored) : t.pdfNothingToUndo);
  }

  function analyse() {
    if (panelOpen) return setPanelOpen(false);
    if (form && fields.length) return setPanelOpen(true);
    void detect(true);
  }

  // The panel's session is keyed by the page's address, so each step of the site is its own form.
  const formRef = { kind: "web" as const, ref: form?.url || url };

  return (
    <div className="web-frame">
      <div className="pdf-toolbar">
        <strong className="pdf-title">{title}</strong>
        <code className="hint" title={url}>{new URL(url).host}</code>
        {form && <span className="pdf-kind">Web · {t.pdfFields(fields.length)}</span>}
        {busy && <span className="hint">{TEXT.detecting}</span>}
        {note && !busy && <span className="hint">{note}</span>}
        <span className="spacer" />
        {desktop && (
          <>
            <button className={panelOpen ? "" : "primary"} disabled={busy} onClick={analyse}>
              {panelOpen ? t.mapHide : t.mapAnalyse}
            </button>
            {form && (
              <button disabled={busy} onClick={() => void detect(false)}>
                {TEXT.redetect}
              </button>
            )}
            <button disabled={!form} onClick={() => void undo()}>
              {t.pdfUndo}
            </button>
          </>
        )}
        <a className="demo-button" href={url} target="_blank" rel="noreferrer">
          Obre en una pestanya nova ↗
        </a>
        <button onClick={closeWeb} aria-label="Tanca">
          ✕
        </button>
      </div>
      {!desktop && <small className="web-frame-note">{TEXT.browserOnly}</small>}
      {error && <p className="error">{error}</p>}
      <div className="pdf-body">
        <iframe className="web-frame-view" src={url} title={title} />
        {panelOpen && form && fields.length > 0 && (
          <aside className="fill-side">
            <FillPanel title={title} form={formRef} fields={fields} pdfForm={form} />
          </aside>
        )}
      </div>
    </div>
  );
}
