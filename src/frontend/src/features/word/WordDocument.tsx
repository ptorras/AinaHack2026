// The open Word document, in the add-in's task pane (#106): what the PDF viewer's toolbar is in the
// app. It connects to Word, opens the tràmit the document was downloaded for, collects the fields
// and keeps them in step with the fill session exactly as the PDF viewer does (useFillSync,
// useFillSession): as soon as the fields are read, the mapping to the vault starts, the chat
// posts its guide and the vault prompt (#166) offers the fill, as over a PDF or a web form.
import { useEffect, useMemo, useRef, useState } from "react";
import type { FormRef } from "../../api/types";
import { t } from "../../i18n/ca";
import { useWorkspace } from "../../state/workspace";
import type { PdfFormField } from "../../../../shared/pdf-fill/pdf-fill";
import { useFillSession } from "../fill/useFillSession";
import { VaultPrompt } from "../fill/VaultPrompt";
import { useFillSync } from "../workspace/useFillSync";
import { autoShowWithDocument, loadWord, type OfficeApi } from "./office";
import { useSaveToVault } from "./useSaveToVault";
import { documentName, openWordForm, prepareBlanks, readTramit, type WordForm } from "./wordForm";

type Phase = "connecting" | "not-word" | "reading" | "ready";

export function WordDocument() {
  const word = useWorkspace((s) => s.word);
  const procedureId = useWorkspace((s) => s.procedureId);
  const [phase, setPhase] = useState<Phase>("connecting");
  const [form, setForm] = useState<WordForm | null>(null);
  const [fields, setFields] = useState<PdfFormField[]>([]);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const api = useRef<{ Office: OfficeApi; Word: OfficeApi } | null>(null);
  const current = useRef<WordForm | null>(null);
  const vault = useSaveToVault(setNote);

  useFillSync(form);
  const formRef = useMemo<FormRef | null>(() => (word && form ? { kind: "docx", ref: word.ref } : null), [word, form]);
  useFillSession(word?.title ?? "", formRef, fields);

  async function detect(message: string | null = null) {
    if (!api.current) return;
    setBusy(true);
    setError(null);
    setNote(message);
    try {
      const opened = await openWordForm(api.current.Word, api.current.Office);
      await current.current?.destroy();
      current.current = opened.form;
      setForm(opened.form);
      setFields(opened.fields);
      useWorkspace.getState().setPdfForm(opened.form);
      setPhase("ready");
    } catch (e) {
      setError(String((e as Error).message ?? e));
      setPhase("ready");
    } finally {
      setBusy(false);
    }
  }

  // Connect once: the pane lives as long as the document is open.
  useEffect(() => {
    let cancelled = false;
    loadWord()
      .then(async (office) => {
        if (cancelled) return;
        api.current = office;
        setPhase("reading");
        const tramit = await readTramit(office.Word);
        const title = tramit.title || documentName(office.Office) || t.wordUntitled;
        const ref = `word:${office.Office.context.document.url || title}`;
        useWorkspace.getState().setWord({ title, ref, procedureId: tramit.procedureId });
        if (tramit.procedureId) useWorkspace.getState().selectProcedure(tramit.procedureId);
        autoShowWithDocument(office.Office);
        await detect();
      })
      .catch((e) => {
        if (cancelled) return;
        if (String(e?.message) === "not-word") setPhase("not-word");
        else setError(String(e?.message ?? e));
      });
    return () => {
      cancelled = true;
      void current.current?.destroy();
      useWorkspace.getState().setPdfForm(null);
    };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  async function prepare() {
    if (!api.current) return;
    setBusy(true);
    try {
      const n = await prepareBlanks(api.current.Word);
      await detect(t.wordPrepared(n));
    } catch (e) {
      setError(String((e as Error).message ?? e));
      setBusy(false);
    }
  }

  async function undo() {
    if (!form) return;
    const { restored } = await form.undoAsync();
    setNote(restored ? t.pdfUndone(restored) : t.pdfNothingToUndo);
    const { fill, setFilled } = useWorkspace.getState();
    if (restored && fill?.filled.length) setFilled(Object.keys(form.readValues(fill.filled)), true);
  }

  function saveToVault() {
    if (!form || !word) return;
    const make = async () =>
      new Blob([(await form.save()) as BlobPart], {
        type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
      });
    // The catalogue title only (public); a document from elsewhere is named by the user's file.
    const title = word.procedureId ? word.title : "";
    void vault.save(make, title, procedureId, {
      saved: t.wordSavedToVault,
      already: t.wordAlreadyInVault,
      unlock: t.wordSaveToVaultUnlock,
      error: t.wordSaveError,
    });
  }

  if (phase === "not-word") return <p className="word-doc hint">{t.wordNotWord}</p>;

  return (
    <div className="word-doc">
      <div className="pdf-toolbar">
        <strong className="pdf-title" title={word?.title}>{word?.title ?? t.wordConnecting}</strong>
        {form && <span className="pdf-kind">Word · {t.wordFields(fields.length)}</span>}
        {(phase === "connecting" || phase === "reading" || busy) && (
          <span className="hint">{phase === "connecting" ? t.wordConnecting : t.wordReading}</span>
        )}
      </div>
      {phase === "ready" && (
        <div className="pdf-toolbar word-actions">
          <button disabled={busy} onClick={() => void detect()}>{t.wordRedetect}</button>
          <button disabled={busy} onClick={() => void prepare()} title={t.wordPrepareHint}
            className={form && !fields.length ? "primary" : undefined}>
            {t.wordPrepare}
          </button>
          <button disabled={!form || busy} onClick={() => void undo()}>{t.pdfUndo}</button>
          <button disabled={!form || vault.saving} onClick={saveToVault} title={t.wordSaveToVaultHint}>
            {vault.saving ? t.loading : t.pdfSaveToVault}
          </button>
        </div>
      )}
      {form && fields.length > 0 && <VaultPrompt onUndo={() => void undo()} />}
      {form && !fields.length && !busy && <p className="hint">{t.wordNoFields} {t.wordPrepareHint}</p>}
      {note && <p className="hint">{note}</p>}
      {error && <p className="error">{error}</p>}
      {vault.modal}
    </div>
  );
}
