// "Llegeix les dades del document" (#155): the data found in a stored PDF's form fields, one row
// per field, to review and save to the vault. Each row says where its value goes (the mapping
// agent's key, or the key-naming agent's answer for an unmapped field), and asks before replacing
// a value the vault already holds. Saves are recorded as read from this document.
import { useEffect, useMemo, useRef, useState } from "react";
import { ApiError, api } from "../../api/client";
import type { VaultDocumentMeta } from "../../api/types";
import { t } from "../../i18n/ca";
import { SaveChoice } from "../fill/SaveToVault";
import { createVaultSave, type SaveCandidate } from "../fill/vaultSave";
import { readDocumentData, type DocumentData } from "./documentRead";
import { UnlockScreen } from "./UnlockScreen";

type Load = { state: "loading" } | { state: "error"; message: string } | { state: "ready"; data: DocumentData };

export function ReadDocumentDialog({ doc, title, onClose, onLocked }: {
  doc: VaultDocumentMeta;
  title: string;
  onClose: () => void;
  onLocked: () => void;
}) {
  const [load, setLoad] = useState<Load>({ state: "loading" });
  const [saved, setSaved] = useState<Record<string, string>>({}); // field → key it was saved to
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ saved: number; review: number } | null>(null);
  // The store reads the current rows through this ref: it is made once per dialog.
  const rows = useRef<SaveCandidate[]>([]);
  const store = useMemo(
    () =>
      createVaultSave({
        ref: () => `vault-document:${doc.id}`,
        candidates: () => rows.current,
        source: { source: "document", source_document_id: doc.id },
        onSaved: (id, key) => {
          rows.current = rows.current.filter((c) => c.field.field_id !== id);
          setSaved((s) => ({ ...s, [id]: key })); // the vault API announces the write itself
        },
      }),
    [doc.id],
  );
  const st = store();

  useEffect(() => {
    let cancelled = false;
    readDocumentData(doc.id).then(
      async (data) => {
        if (cancelled) return;
        rows.current = data.candidates;
        setLoad({ state: "ready", data });
        // Conservative: only reusable data starts ticked, i.e. fields the mapping agent matched to
        // a catalogue key that holds no value yet. A key with a value is offered unticked
        // (replacing it is the user's call), and so is every unmapped field: most of a form's data
        // only matters for its own procedure, so keeping it is opt-in.
        if (!(await store.getState().load())) return;
        const { entries } = store.getState();
        for (const c of data.candidates)
          if (c.key && !entries.has(c.key)) store.getState().setChecked(c.field.field_id, true);
      },
      (e) => {
        if (cancelled) return;
        if (e instanceof ApiError && e.locked) return onLocked();
        setLoad({ state: "error", message: e instanceof Error ? e.message : String(e) });
      },
    );
    return () => {
      cancelled = true;
    };
  }, [doc.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const candidates = load.state === "ready" ? load.data.candidates : [];
  // Data the vault already has a key for (reusable), and the rest (often only for this procedure).
  const known = candidates.filter((c) => c.key);
  const others = candidates.filter((c) => !c.key);
  const row = (c: SaveCandidate) => (
    <ReadRow key={c.field.field_id} candidate={c} savedTo={saved[c.field.field_id]}>
      <SaveChoice candidate={c} store={store} />
    </ReadRow>
  );
  const ticked = candidates.filter((c) => !saved[c.field.field_id] && st.checked.includes(c.field.field_id));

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

  return (
    <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="modal card modal-read-document" onKeyDown={(e) => e.key === "Escape" && onClose()}>
        <h2>{t.readDocumentTitle}</h2>
        <p className="hint">
          <strong>{title}</strong>{doc.versions > 1 && ` (v${doc.version})`} · {t.readDocumentHint}
        </p>
        {load.state === "loading" && <p className="hint">{t.readDocumentLoading}</p>}
        {load.state === "error" && <p className="error">{load.message}</p>}
        {load.state === "ready" && (
          <>
            {candidates.length === 0 ? (
              <p className="hint">{load.data.kind === "flat" ? t.readDocumentFlat : t.readDocumentEmpty}</p>
            ) : (
              <>
                {known.length > 0 ? (
                  <section className="read-document-rows">
                    <h3>{t.readDocumentKnown}</h3>
                    {known.map(row)}
                  </section>
                ) : (
                  <p className="hint">{t.readDocumentNoKnown}</p>
                )}
                {others.length > 0 && (
                  <details className="read-document-rows read-document-others">
                    <summary>{t.readDocumentOthers(others.length)}</summary>
                    <p className="hint small">{t.readDocumentOthersHint}</p>
                    {others.map(row)}
                  </details>
                )}
              </>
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
              ⤓ {busy ? t.saveBusy : t.saveCheckedButton(ticked.length)}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}

/** A field found in the document: its wording, its value (hidden until asked), and what to do. */
function ReadRow({ candidate: c, savedTo, children }: {
  candidate: SaveCandidate;
  savedTo?: string;
  children: React.ReactNode;
}) {
  const [shown, setShown] = useState(false);
  const label = c.field.label || c.field.context || c.field.field_id;
  return (
    <div className="read-document-row">
      <div className="read-document-field">
        <strong>{label}</strong>
        {c.field.context && c.field.context !== label && <small className="hint"> · {c.field.context}</small>}
        <span className="read-document-value">
          <code>{shown ? c.value : "••••••"}</code>
          <button className="link" onClick={() => setShown(!shown)}>{shown ? t.hide : t.reveal}</button>
        </span>
      </div>
      {savedTo ? <small className="fill-done">✓ {t.readDocumentSaved} <code>{savedTo}</code></small> : children}
    </div>
  );
}
