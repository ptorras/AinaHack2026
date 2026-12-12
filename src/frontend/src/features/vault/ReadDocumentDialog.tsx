// "Llegeix les dades del document" (#155): the data found in a stored PDF's form fields, to review
// and save to the vault. The vault is unlocked here (reading the document needs it), so each value
// is compared with what the vault already holds, and the rows say exactly what a save would do:
//   - new: a known key with no value yet. Ticked: reusable data is what the vault is for.
//   - changed: the key holds a different value. Shows both; unticked: updating is the user's call.
//   - same: the vault already has it. Nothing to do.
//   - other: no known key fits (often data for this procedure only). Unticked, folded away.
// "Known key": the mapping agent's key, or the key-naming agent's `reuse` of a catalogue key for an
// unmapped field. Both agents see the fields' wording only, never a value. Saves are recorded as
// read from this document.
import { useEffect, useMemo, useRef, useState } from "react";
import { ApiError, api } from "../../api/client";
import type { VaultDocumentMeta } from "../../api/types";
import { t } from "../../i18n/ca";
import { SaveChoice } from "../fill/SaveToVault";
import { createVaultSave, normalise, type SaveCandidate, type VaultSaveStore } from "../fill/vaultSave";
import { readDocumentData, type DocumentData } from "./documentRead";
import { UnlockScreen } from "./UnlockScreen";

type Load =
  | { state: "loading"; step: "reading" | "comparing" }
  | { state: "error"; message: string }
  | { state: "ready"; data: DocumentData; rows: Row[] };

type Kind = "new" | "changed" | "same" | "other";
interface Row {
  c: SaveCandidate;
  kind: Kind;
  /** The known key the value goes to, if any. */
  key: string | null;
  /** The vault's current value of that key (changed and same rows). */
  current?: string;
}

/** Sort the document's data against the vault: needs the store's catalogue and entries loaded. */
async function classify(store: VaultSaveStore, candidates: SaveCandidate[]): Promise<Row[]> {
  // Unmapped fields: does the wording match a key the vault already knows?
  await store.getState().suggest(candidates.filter((c) => !c.key).map((c) => c.field));
  const { naming, entries, catalog } = store.getState();
  return Promise.all(
    candidates.map(async (c): Promise<Row> => {
      const n = naming[c.field.field_id];
      const key = c.key ?? (n?.state === "ready" && n.suggestion.decision === "reuse" ? n.suggestion.key ?? null : null);
      if (!key) return { c, kind: "other", key: null };
      const entry = entries.get(key);
      if (!entry) return { c, kind: "new", key };
      const current = (await api.vault.reveal(entry.id)).value; // audited as a reveal
      const value = normalise(c.value, catalog?.get(key)?.value_type ?? "string");
      return { c, kind: value !== null && value === current.trim() ? "same" : "changed", key, current };
    }),
  );
}

export function ReadDocumentDialog({ doc, title, onClose, onLocked }: {
  doc: VaultDocumentMeta;
  title: string;
  onClose: () => void;
  onLocked: () => void;
}) {
  const [load, setLoad] = useState<Load>({ state: "loading", step: "reading" });
  const [saved, setSaved] = useState<Record<string, string>>({}); // field → key it was saved to
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ saved: number; review: number } | null>(null);
  // The store reads the current candidates through this ref: it is made once per dialog.
  const pending = useRef<SaveCandidate[]>([]);
  const store = useMemo(
    () =>
      createVaultSave({
        ref: () => `vault-document:${doc.id}`,
        candidates: () => pending.current,
        source: { source: "document", source_document_id: doc.id },
        onSaved: (id, key) => {
          pending.current = pending.current.filter((c) => c.field.field_id !== id);
          setSaved((s) => ({ ...s, [id]: key })); // the vault API announces the write itself
        },
      }),
    [doc.id],
  );
  const st = store();

  useEffect(() => {
    let cancelled = false;
    (async () => {
      const data = await readDocumentData(doc);
      if (cancelled) return;
      setLoad({ state: "loading", step: "comparing" });
      if (!(await store.getState().load())) throw new Error(store.getState().errors[""] ?? t.pdfError);
      const rows = await classify(store, data.candidates);
      if (cancelled) return;
      pending.current = rows.filter((r) => r.kind !== "same").map((r) => r.c);
      setLoad({ state: "ready", data, rows });
      for (const r of rows) if (r.kind === "new") store.getState().setChecked(r.c.field.field_id, true);
    })().catch((e) => {
      if (cancelled) return;
      if (e instanceof ApiError && e.locked) return onLocked();
      setLoad({ state: "error", message: e instanceof Error ? e.message : String(e) });
    });
    return () => {
      cancelled = true;
    };
  }, [doc.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const rows = load.state === "ready" ? load.rows : [];
  const of = (k: Kind) => rows.filter((r) => r.kind === k);
  const [fresh, changed, same, others] = [of("new"), of("changed"), of("same"), of("other")];
  const ticked = rows.filter((r) => !saved[r.c.field.field_id] && st.checked.includes(r.c.field.field_id));

  async function save() {
    setBusy(true);
    try {
      const r = await store.getState().saveChecked();
      setResult({ saved: r.saved, review: r.review.length });
      // The list marks the document as read once some of its data is in the vault.
      if (r.saved) await api.vault.documents.markDataRead(doc.id).catch(() => undefined);
    } finally {
      setBusy(false);
    }
  }

  const row = (r: Row) => (
    <ReadRow key={r.c.field.field_id} row={r} savedTo={saved[r.c.field.field_id]}>
      {r.kind === "changed" ? <UpdateChoice row={r} store={store} /> : <SaveChoice candidate={r.c} store={store} />}
    </ReadRow>
  );

  return (
    <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="modal card modal-read-document" onKeyDown={(e) => e.key === "Escape" && onClose()}>
        <h2>{t.readDocumentTitle}</h2>
        <p className="hint">
          <strong>{title}</strong>{doc.versions > 1 && ` (v${doc.version})`} · {t.readDocumentHint}
        </p>
        {load.state === "loading" && (
          <p className="hint">{load.step === "reading" ? t.readDocumentLoading : t.readDocumentComparing}</p>
        )}
        {load.state === "ready" && load.data.kind === "text" && rows.length > 0 && (
          <p className="hint small">{t.readDocumentFromText}</p>
        )}
        {load.state === "error" && <p className="error">{load.message}</p>}
        {load.state === "ready" && (
          <>
            {rows.length === 0 && (
              <p className="hint">{t.readDocumentEmpty}</p>
            )}
            {fresh.length > 0 && (
              <section className="read-document-rows">
                <h3>{t.readDocumentNew(fresh.length)}</h3>
                {fresh.map(row)}
              </section>
            )}
            {changed.length > 0 && (
              <section className="read-document-rows">
                <h3>{t.readDocumentChanged(changed.length)}</h3>
                <p className="hint small">{t.readDocumentChangedHint}</p>
                {changed.map(row)}
              </section>
            )}
            {others.length > 0 && (
              <details className="read-document-rows read-document-others">
                <summary>{t.readDocumentOthers(others.length)}</summary>
                <p className="hint small">{t.readDocumentOthersHint}</p>
                {others.map(row)}
              </details>
            )}
            {same.length > 0 && (
              <details className="read-document-rows read-document-others">
                <summary>✓ {t.readDocumentSame(same.length)}</summary>
                {same.map((r) => <ReadRow key={r.c.field.field_id} row={r} />)}
              </details>
            )}
            {rows.length > 0 && !fresh.length && !changed.length && !others.length && (
              <p className="fill-done">✓ {t.readDocumentNothingNew}</p>
            )}
            {load.data.skipped > 0 && <p className="hint small">{t.readDocumentSkipped(load.data.skipped)}</p>}
          </>
        )}
        {st.locked && (
          <>
            <small className="hint">{t.saveUnlock}</small>
            <UnlockScreen initialised={st.locked.initialised} onUnlocked={st.unlocked} />
          </>
        )}
        {st.errors[""] && <p className="error">{st.errors[""]}</p>}
        {!!result?.saved && <p className="fill-done">✓ {t.saveDone(result.saved)}</p>}
        {!!result?.review && <p className="hint">{t.readDocumentReview(result.review)}</p>}
        <div className="actions">
          <button onClick={onClose}>{t.close}</button>
          {ticked.length > 0 && (
            <button className="primary" disabled={busy} onClick={() => void save()}>
              ⤓ {busy ? t.saveBusy : t.readDocumentSave(ticked.length)}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}

/** A changed row's one decision: update the key with the document's value. */
function UpdateChoice({ row, store }: { row: Row; store: VaultSaveStore }) {
  const st = store();
  const id = row.c.field.field_id;
  const label = (row.key && st.catalog?.get(row.key)?.label) || row.key;
  return (
    <div className="save-field">
      <label className="check">
        <input type="checkbox" checked={st.checked.includes(id)} disabled={st.busy.includes(id)}
          onChange={(e) => {
            st.setReplace(id, e.target.checked);
            st.setChecked(id, e.target.checked);
          }} />
        {t.readDocumentUpdate} <strong>{label}</strong> <code>{row.key}</code>
      </label>
      {st.errors[id] && <small className="error">{st.errors[id]}</small>}
    </div>
  );
}

/** A field found in the document: its wording, its value, the vault's value when it differs. */
function ReadRow({ row: { c, kind, current }, savedTo, children }: {
  row: Row;
  savedTo?: string;
  children?: React.ReactNode;
}) {
  const label = c.field.label || c.field.context || c.field.field_id;
  return (
    <div className="read-document-row">
      <div className="read-document-field">
        <strong>{label}</strong>
        {c.field.context && c.field.context !== label && <small className="hint"> · {c.field.context}</small>}
        <span className="read-document-value">
          {kind === "changed" && (
            <>
              <small className="hint">{t.readDocumentNow}</small> <code className="read-document-old">{current}</code>
              <span aria-hidden> → </span>
            </>
          )}
          <code>{c.value}</code>
        </span>
      </div>
      {savedTo ? <small className="fill-done">✓ {t.readDocumentSaved} <code>{savedTo}</code></small> : children}
    </div>
  );
}
