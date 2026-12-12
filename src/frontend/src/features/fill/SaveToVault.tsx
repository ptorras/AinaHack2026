// Saving form answers to the vault (#72), UI side; the pipeline is in vaultSave.ts.
// - SaveBar: one button pinned to the bottom of the fields view, "Desa les dades noves al dipòsit
//   (N)", so it doesn't push the fields down. Saves every answer that needs no decision; the rest
//   open in their rows.
// - SaveFieldButton: a row's own "Desa al dipòsit". A field with a known key saves in one click;
//   otherwise the row opens SaveFieldPanel with the agent's suggestion to confirm.
// Values come from the fill store and are shown only on request, locally.
import { useEffect, useMemo, useState } from "react";
import type { VaultKeyDef, VaultKeyMeta } from "../../api/types";
import { t } from "../../i18n/ca";
import { useWorkspace } from "../../state/workspace";
import { RevealCell } from "../vault/EntryTable";
import { UnlockScreen } from "../vault/UnlockScreen";
import { NEW, candidateFor, saveCandidates, useVaultSave, type Naming } from "./vaultSave";

export function SaveBar() {
  const session = useWorkspace((s) => s.fill)!;
  const showFields = useWorkspace((s) => s.showFields);
  const candidates = useMemo(() => saveCandidates(session), [session]);
  const { saveAll, locked, unlocked, open, errors } = useVaultSave();
  const [busy, setBusy] = useState(false);
  const [dismissed, setDismissed] = useState(false);
  const [result, setResult] = useState<{ saved: number; review: string[] } | null>(null);

  // The "saved" line fades after a while; the rows keep their "desat al dipòsit" badge.
  useEffect(() => {
    if (!result?.saved) return;
    const timer = setTimeout(() => setResult((r) => r && { ...r, saved: 0 }), 6000);
    return () => clearTimeout(timer);
  }, [result]);

  // Rows still waiting for the user, among those the last "save all" left.
  const review = (result?.review ?? []).filter((id) => candidates.some((c) => c.field.field_id === id));
  const unlock = !!locked && !open.length;
  if (dismissed || (!candidates.length && !result?.saved && !unlock)) return null;

  async function all() {
    setBusy(true);
    try {
      setResult(await saveAll());
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="save-bar">
      {unlock && (
        <>
          <small className="hint">{t.saveUnlock}</small>
          <UnlockScreen initialised={locked!.initialised} onUnlocked={unlocked} />
        </>
      )}
      {!!result?.saved && <small className="fill-done">✓ {t.saveDone(result.saved)}</small>}
      {review.length > 0 && (
        <small className="hint">
          {t.saveReviewLeft(review.length)}{" "}
          <button className="link" onClick={() => showFields(review)}>{t.saveShowThem}</button>
        </small>
      )}
      {errors[""] && <small className="error">{errors[""]}</small>}
      {candidates.length > 0 && (
        <div className="save-bar-row">
          <button className="primary" disabled={busy} title={t.saveIntro(candidates.length)} onClick={() => void all()}>
            ⤓ {busy ? t.saveBusy : t.saveAllButton(candidates.length)}
          </button>
          <button className="icon" title={t.saveLater} aria-label={t.saveLater} onClick={() => setDismissed(true)}>
            ✕
          </button>
        </div>
      )}
    </div>
  );
}

/** A row's "Desa al dipòsit" action, for an answer the vault didn't provide. */
export function SaveFieldButton({ id }: { id: string }) {
  const session = useWorkspace((s) => s.fill)!;
  const busy = useVaultSave((s) => s.busy.includes(id));
  const isOpen = useVaultSave((s) => s.open.includes(id));
  const { saveOrOpen, setOpen } = useVaultSave();
  if (!candidateFor(session, id)) return null;
  return (
    <button
      className={`icon${isOpen ? " on" : ""}`}
      title={t.saveField}
      aria-label={t.saveField}
      disabled={busy}
      onClick={(e) => {
        e.stopPropagation();
        if (isOpen) setOpen(id, false);
        else void saveOrOpen(id);
      }}
    >
      {busy ? "…" : "⤓"}
    </button>
  );
}

/** Under a row whose save needs the user: where it goes, the agent's question, replace. */
export function SaveFieldPanel({ id }: { id: string }) {
  const session = useWorkspace((s) => s.fill)!;
  const st = useVaultSave();
  const c = candidateFor(session, id);
  const isOpen = st.open.includes(id);
  // Open with no suggestion yet (e.g. right after an unlock): ask for it.
  const needsName = isOpen && !!c && !c.key && !st.naming[id] && !!st.catalog && !st.locked;
  useEffect(() => {
    if (needsName) void st.suggest([c!.field]);
  }, [needsName]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (isOpen && !st.catalog && !st.locked) void st.load();
  }, [isOpen, st.catalog, st.locked]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!c || !isOpen) return null;
  if (st.locked)
    return (
      <div className="save-field">
        <p className="hint">{t.saveUnlock}</p>
        <UnlockScreen initialised={st.locked.initialised} onUnlocked={st.unlocked} />
      </div>
    );
  const r = st.resolve(c);
  const n = st.naming[id];
  const catalog = st.catalog;
  const busy = st.busy.includes(id);
  return (
    <div className="save-field" onClick={(e) => e.stopPropagation()}>
      {!catalog ? (
        <small className="hint">{t.saveLoading}</small>
      ) : c.key ? (
        <p className="hint">{t.saveTo} <strong>{catalog.get(c.key)?.label ?? c.key}</strong> <code>{c.key}</code></p>
      ) : !n || n.state === "loading" ? (
        <small className="hint">{t.saveSuggesting}</small>
      ) : n.state === "error" ? (
        <p className="error">{n.message}</p>
      ) : (
        <NamingChoice id={id} naming={n} catalog={catalog} entries={st.entries}
          onLocked={() => void st.load(true)} onChoice={(x) => st.setChoice(id, x)} onLabel={(l) => st.setLabel(id, l)} />
      )}
      {r.needs === "value" && <p className="error">{t.saveBadValue}</p>}
      {r.existing && !c.resave && (
        <label className="check">
          <input type="checkbox" checked={st.replace.includes(id)} onChange={(e) => st.setReplace(id, e.target.checked)} />
          {t.replaceValue}
        </label>
      )}
      {st.errors[id] && <p className="error">{st.errors[id]}</p>}
      <div className="actions">
        <button className="primary" disabled={busy || !r.ready} onClick={() => void st.save(id)}>
          {busy ? t.saveBusy : t.saveConfirm}
        </button>
        <button onClick={() => st.setOpen(id, false)}>{t.cancel}</button>
      </div>
    </div>
  );
}

/** reuse: where it goes. new: the proposed key's label, editable. ask: same as a candidate, or new. */
function NamingChoice({ id, naming, catalog, entries, onLocked, onChoice, onLabel }: {
  id: string;
  naming: Extract<Naming, { state: "ready" }>;
  catalog: Map<string, VaultKeyDef>;
  entries: Map<string, VaultKeyMeta>;
  onLocked: () => void;
  onChoice: (c: string) => void;
  onLabel: (label: string) => void;
}) {
  const { suggestion, choice, proposal } = naming;
  const label = proposal && (
    <input className="save-label" value={proposal.label} aria-label={t.fieldLabel} onChange={(e) => onLabel(e.target.value)} />
  );
  if (suggestion.decision === "reuse" && choice === suggestion.key) {
    const k = suggestion.key!;
    return <p className="hint">{t.saveTo} <strong>{catalog.get(k)?.label ?? k}</strong> <code>{k}</code></p>;
  }
  if (suggestion.decision === "new") return <div className="hint">{t.saveNewKey} {label}</div>;
  return (
    <div className="save-ask">
      <p className="hint">{t.suggestAsk}</p>
      {suggestion.candidates.map((c) => (
        <label key={c.key} className="check">
          <input type="radio" name={`save-${id}`} checked={choice === c.key} onChange={() => onChoice(c.key)} />
          {t.askSame} <strong>{c.label}</strong> <code>{c.key}</code>
          {entries.has(c.key) && (
            <small className="hint"> · {t.youHaveValue} <RevealCell id={entries.get(c.key)!.id} onLocked={onLocked} /></small>
          )}
        </label>
      ))}
      <label className="check">
        <input type="radio" name={`save-${id}`} checked={choice === NEW} disabled={!proposal} onChange={() => onChoice(NEW)} />
        {t.askDifferent}
      </label>
      {choice === NEW && label}
    </div>
  );
}
