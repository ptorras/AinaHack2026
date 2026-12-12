// Workspace PDF viewer (#47): shows the real form with pdf.js and keeps its live handle in the store,
// so the fill dialog (#26) can collectFields() → plan → consent → applyValues(). AcroForm and XFA
// (most GenCat PDFs) both work. This component never decides values: it only shows, undoes and saves.
import { useEffect, useMemo, useRef, useState } from "react";
import { openPdfForm, type PdfForm } from "../../../../shared/pdf-fill/pdf-fill";
import { t } from "../../i18n/ca";
import { useWorkspace } from "../../state/workspace";
import type { DuplicateDocument, FormRef, VaultDocumentMeta } from "../../api/types";
import { readStoredValues } from "../vault/documentRead";
import { useFillSync } from "./useFillSync";
import { useFillSession } from "../fill/useFillSession";
import { ApiError, api } from "../../api/client";
import { UnlockScreen } from "../vault/UnlockScreen";
import { canPickFolder, savePdfAs } from "./saveFile";
import { PDFJS_ASSETS, loadPdfjs } from "./pdfjs";

const KIND_LABEL: Record<PdfForm["kind"], string> = {
  acroform: t.pdfKindAcroform,
  xfa: t.pdfKindXfa,
  flat: t.pdfKindFlat,
};

export function PdfFormViewer() {
  const { pdf, pdfForm, openPdf, closePdf, setPdfForm } = useWorkspace();
  const plan = useWorkspace((s) => s.fill?.plan ?? null);
  const host = useRef<HTMLDivElement>(null);
  const picker = useRef<HTMLInputElement>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const procedureId = useWorkspace((s) => s.procedureId);
  const [savingToVault, setSavingToVault] = useState(false);
  const [canPick, setCanPick] = useState(canPickFolder);
  // A save to the vault waiting for the user to unlock it (the retry), and the unlock form's mode.
  const [unlockFor, setUnlockFor] = useState<(() => void) | null>(null);
  const [unlockInitialised, setUnlockInitialised] = useState(true);
  const [unlockReason, setUnlockReason] = useState("");
  const [previous, setPrevious] = useState<VaultDocumentMeta | null>(null);
  const [copying, setCopying] = useState(false);
  const vaultVersion = useWorkspace((s) => s.vaultVersion);

  // #158: the newest copy of this catalogue form the user saved to the vault (#138), if any. Only
  // its metadata (works while locked); a PDF opened from disk has no public title to match on.
  const formTitle = pdf && "url" in pdf ? pdf.title.replace(/\.pdf$/i, "") : "";
  useEffect(() => {
    setPrevious(null);
    if (!formTitle) return;
    let cancelled = false;
    api.vault.documents.list().then(
      (docs) => {
        const same = docs.filter((d) => d.kind === "filled_form" && d.title === formTitle &&
          (!procedureId || !d.procedure_id || d.procedure_id === procedureId));
        if (!cancelled) setPrevious(same[0] ?? null); // newest first
      },
      () => undefined,
    );
    return () => {
      cancelled = true;
    };
  }, [formTitle, procedureId, vaultVersion]);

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
      form = await openPdfForm({ ...libs, container, source, assetsBase: PDFJS_ASSETS });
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
  // The fill session starts as soon as the form's fields are known: the side panel shows them (#126).
  useFillSession(pdf?.title ?? "", formRef, fields);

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

  /** #137: to a folder the user picks (or the downloads, where the browser cannot ask). */
  async function saveAs() {
    if (!pdfForm || !pdf) return;
    const result = await savePdfAs(`${pdf.title.replace(/\.pdf$/i, "")}_emplenat.pdf`, () => pdfForm.save());
    if (result.how === "cancelled") return;
    setNote(result.how === "saved" ? t.pdfSaved(result.name)
      : result.blocked ? t.pdfSaveBlocked(result.name) : t.pdfDownloaded(result.name));
    setCanPick(canPickFolder());
  }

  /** #138: an encrypted copy in the vault, as a filled form of this procedure. The title is the
   * catalogue form's (public); a PDF opened from the user's disk gets none, since its title is
   * their file name. A locked vault asks for the password, then saves. */
  async function saveToVault() {
    if (!pdfForm || !pdf) return;
    setSavingToVault(true);
    try {
      const blob = new Blob([(await pdfForm.save()) as BlobPart], { type: "application/pdf" });
      const title = "url" in pdf ? pdf.title.replace(/\.pdf$/i, "") : "";
      const upload = (title: string) =>
        api.vault.documents.upload(blob, { kind: "filled_form", title, procedure_id: procedureId });
      try {
        await upload(title);
      } catch (e) {
        // The vault refuses a title that looks like data (e.g. a file named after a number):
        // keep the document, drop the title.
        if (!(e instanceof ApiError && e.status === 422 && title)) throw e;
        await upload("");
      }
      setNote(t.pdfSavedToVault);
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        const existing = (e.body as DuplicateDocument | null)?.document;
        setNote(existing ? t.pdfAlreadyInVault(new Date(existing.created_at).toLocaleDateString("ca")) : e.message);
      } else if (e instanceof ApiError && e.locked) {
        const status = await api.vault.status();
        setUnlockFor(() => () => void saveToVault());
        setUnlockReason(t.pdfSaveToVaultUnlock);
        setUnlockInitialised(status.initialised);
      } else setNote(`${t.pdfSaveError}: ${e instanceof Error ? e.message : e}`);
    } finally {
      setSavingToVault(false);
    }
  }

  /** #158: the answers of the last saved copy of this form, written into the empty fields by
   * field id and recorded as the user's own (they can still change or undo them). The values go
   * from the vault to the PDF in the browser: no model sees them, and the vault is unchanged. */
  async function copyPrevious() {
    if (!pdfForm || !previous) return;
    setCopying(true);
    try {
      const old = await readStoredValues(previous.id);
      const now = pdfForm.readValues();
      const known = new Set(fields.map((f) => f.field_id));
      const values = Object.fromEntries(Object.entries(old).filter(([id]) => known.has(id) && !now[id]));
      const { applied } = pdfForm.applyValues(values, { merge: true });
      const { fill, setTyped } = useWorkspace.getState();
      const own = applied.filter((id) => fill?.base[id]);
      if (own.length) setTyped(pdfForm.readValues(own), own);
      setNote(applied.length ? t.pdfCopied(applied.length) : t.pdfNothingToCopy);
    } catch (e) {
      if (e instanceof ApiError && e.locked) {
        const status = await api.vault.status();
        setUnlockFor(() => () => void copyPrevious());
        setUnlockReason(t.pdfCopyUnlock);
        setUnlockInitialised(status.initialised);
      } else setNote(`${t.pdfCopyError}: ${e instanceof Error ? e.message : e}`);
    } finally {
      setCopying(false);
    }
  }

  function undo() {
    const { restored } = pdfForm!.undo();
    setNote(restored ? t.pdfUndone(restored) : t.pdfNothingToUndo);
    // If that undid the vault fill (#26), its rows are no longer "omplert": keep only fields that
    // still have a value (checked here, on the trusted side; nothing is stored).
    const { fill, setFilled, setTyped } = useWorkspace.getState();
    if (restored && fill?.filled.length) setFilled(Object.keys(pdfForm!.readValues(fill.filled)), true);
    // Copied answers (#158) that the undo emptied are no longer the user's.
    const typed = Object.keys(fill?.typed ?? {});
    if (restored && typed.length) {
      const still = pdfForm!.readValues(typed);
      const gone = typed.filter((id) => !still[id]);
      if (gone.length) setTyped({}, gone);
    }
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
        {plan && plan.items.length > 0 && <button onClick={preview}>{t.mapPreview}</button>}
        {previous && pdfForm && pdfForm.kind !== "flat" && (
          <button disabled={copying} onClick={() => void copyPrevious()}
            title={t.pdfCopyPreviousHint(new Date(previous.created_at).toLocaleDateString("ca"))}>
            {copying ? t.loading : t.pdfCopyPrevious}
          </button>
        )}
        <button disabled={!pdfForm || pdfForm.kind === "flat"} onClick={undo}>{t.pdfUndo}</button>
        <button disabled={!pdfForm} onClick={() => saveAs().catch((e) => setNote(`${t.pdfSaveError}: ${e instanceof Error ? e.message : e}`))}
          title={canPick ? t.pdfSaveAsHint : undefined}>
          {canPick ? t.pdfSaveAs : t.pdfDownload}
        </button>
        <button disabled={!pdfForm || savingToVault} onClick={() => void saveToVault()} title={t.pdfSaveToVaultHint}>
          {savingToVault ? t.loading : t.pdfSaveToVault}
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
      {unlockFor && (
        <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && setUnlockFor(null)}>
          <div className="modal card modal-unlock">
            <p className="hint">{unlockReason}</p>
            <UnlockScreen initialised={unlockInitialised} onUnlocked={() => { const retry = unlockFor; setUnlockFor(null); retry(); }} />
            <div className="actions"><button onClick={() => setUnlockFor(null)}>{t.cancel}</button></div>
          </div>
        </div>
      )}
      {pdfForm?.kind === "flat" && <p className="hint">{t.pdfFlatHint}</p>}
      <div className="pdf-body">
        <div ref={host} className="pdf-host" />
      </div>
    </div>
  );
}
