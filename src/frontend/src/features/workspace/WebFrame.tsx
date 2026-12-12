// Official tràmit pages inside the app (#116). In a plain browser GenCat and VÀLid refuse to be
// framed (CSP frame-ancestors, X-Frame-Options); the desktop app (src/desktop, Electron) lifts that
// for those hosts, and also lets the Workspace read and fill the page's form like the PDF viewer:
// "Emplena amb les meves dades" collects the fields and shows them in the side panel (#126).
// The frame's content is cross-origin: the app only reaches it through window.ainaDesktop.
import { useEffect, useMemo, useRef, useState } from "react";
import { t } from "../../i18n/ca";
import { useWorkspace } from "../../state/workspace";
import type { WebSource } from "../../state/workspace";
import type { PdfFormField } from "../../../../shared/pdf-fill/pdf-fill";
import { useFillSession } from "../fill/useFillSession";
import { useFillSync } from "./useFillSync";
import { desktop, openWebFrameForm, stepRef, type WebFrameForm } from "./webFrameForm";
import { VaultPrompt } from "../fill/VaultPrompt";

const TEXT = {
  browserOnly:
    "En un navegador normal el web oficial no es deixa incrustar i surt un error. Obre l'app d'escriptori (make desktop) per veure'l i emplenar-lo aquí.",
  detecting: "Buscant el formulari…",
  noFields: "No hi ha cap camp per emplenar en aquesta pàgina. Quan arribis al formulari, torna-ho a provar.",
  pageChanged: "La pàgina ha canviat: camps actualitzats.",
};

export function WebFrame({ url, title }: WebSource) {
  const closeWeb = useWorkspace((s) => s.closeWeb);
  const setPdfForm = useWorkspace((s) => s.setPdfForm);
  const setSideView = useWorkspace((s) => s.setSideView);
  const [form, setForm] = useState<WebFrameForm | null>(null);
  const [fields, setFields] = useState<PdfFormField[]>([]);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [ref, setRef] = useState<string | null>(null);
  const current = useRef<WebFrameForm | null>(null);
  const steps = useRef(new Map<string, Set<string>>());

  useFillSync(form);
  // The session is keyed by the page's address and step, so each step of the site is its own form.
  const formRef = useMemo(() => (ref ? { kind: "web" as const, ref } : null), [ref]);
  useFillSession(title, formRef, fields);

  async function detect(openPanel: boolean, message: string | null = null) {
    setBusy(true);
    setError(null);
    setNote(message);
    try {
      const opened = await openWebFrameForm();
      await current.current?.destroy();
      current.current = opened.form;
      setForm(opened.form);
      if (opened.fields.length) setRef(stepRef(steps.current, opened.form.url || url, opened.fields));
      setFields(opened.fields);
      setPdfForm(opened.form);
      if (!opened.fields.length) setNote(TEXT.noFields);
      if (openPanel && opened.fields.length) setSideView("fields");
    } catch (e) {
      setError(String((e as Error).message ?? e));
    } finally {
      setBusy(false);
    }
  }

  // The site went to its next step (login done, next page of the form, a step swapped in place):
  // collect again.
  useEffect(() => form?.onPageChange(() => void detect(false, TEXT.pageChanged)), [form]); // eslint-disable-line react-hooks/exhaustive-deps

  // Leaving the web view stops polling the frame and clears the form handle.
  useEffect(
    () => () => {
      void current.current?.destroy();
      steps.current = new Map();
      useWorkspace.getState().setPdfForm(null);
    },
    [url],
  );

  async function undo() {
    if (!form) return;
    const { restored } = await form.undoAsync();
    setNote(restored ? t.pdfUndone(restored) : t.pdfNothingToUndo);
  }

  // Always collect again: the page may be on another step than the one last collected (#194).
  function analyse() {
    void detect(true);
  }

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
            <button className="primary" disabled={busy} onClick={analyse}>
              {t.mapAnalyse}
            </button>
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
      {form && fields.length > 0 && <VaultPrompt onUndo={() => void undo()} />}
      <div className="pdf-body">
        <iframe className="web-frame-view" src={url} title={title} />
      </div>
    </div>
  );
}
