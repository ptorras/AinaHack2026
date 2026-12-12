// Saving form answers to the vault (#72), UI side; the pipeline is in vaultSave.ts.
// - SaveFieldCheck: under each new answer, an unticked "Desa al dipòsit" box (many fields are not
//   worth keeping). Ticked, it shows where the value goes and anything the user has to decide.
// - SaveBar: shown below the fields list while at least one box is ticked; saves those.
// Values come from the fill store; nothing is sent to the naming agent but the field's wording.
import { useEffect, useMemo, useState } from "react";
import type { VaultKeyDef, VaultKeyMeta } from "../../api/types";
import { t } from "../../i18n/ca";
import { useWorkspace } from "../../state/workspace";
import { RevealCell } from "../vault/EntryTable";
import { UnlockScreen } from "../vault/UnlockScreen";
import {
  NEW, candidateFor, saveCandidates, useVaultSave, type Naming, type SaveCandidate, type VaultSaveStore,
} from "./vaultSave";

export function SaveBar() {
  const session = useWorkspace((s) => s.fill)!;
  const showFields = useWorkspace((s) => s.showFields);
  const { saveChecked, locked, unlocked, checked, errors } = useVaultSave();
  const ticked = useMemo(
    () => saveCandidates(session).filter((c) => checked.includes(c.field.field_id)).map((c) => c.field.field_id),
    [session, checked],
  );
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ saved: number; review: string[] } | null>(null);

  // The "saved" line fades after a while; the rows keep their "desat al dipòsit" badge.
  useEffect(() => {
    if (!result?.saved) return;
    const timer = setTimeout(() => setResult((r) => r && { ...r, saved: 0 }), 6000);
    return () => clearTimeout(timer);
  }, [result]);

  // Ticked rows the last save left waiting for a decision.
  const review = (result?.review ?? []).filter((id) => ticked.includes(id));
  if (!ticked.length && !result?.saved && !locked) return null;

  async function save() {
    setBusy(true);
    try {
      setResult(await saveChecked());
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="save-bar">
      {locked && (
        <>
          <small className="hint">{t.saveUnlock}</small>
          <UnlockScreen initialised={locked.initialised} onUnlocked={unlocked} />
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
      {ticked.length > 0 && (
        <button className="primary" disabled={busy} title={t.saveIntro} onClick={() => void save()}>
          ⤓ {busy ? t.saveBusy : t.saveCheckedButton(ticked.length)}
        </button>
      )}
    </div>
  );
}

/** Under a new answer: "Desa al dipòsit" and, once ticked, where it goes and what to decide. */
export function SaveFieldCheck({ id }: { id: string }) {
  const session = useWorkspace((s) => s.fill)!;
  const c = candidateFor(session, id);
  return c ? <SaveChoice candidate={c} store={useVaultSave} /> : null;
}

/** The tick box and the decisions of one candidate, for any save store (the fill's, a document's). */
export function SaveChoice({ candidate: c, store, label }: {
  candidate: SaveCandidate;
  store: VaultSaveStore;
  /** The tick box's text; by default it says what kind of save this is. */
  label?: string;
}) {
  const st = store();
  const id = c.field.field_id;
  const on = st.checked.includes(id);
  // Ticked with no suggestion yet (e.g. right after an unlock): ask for it.
  const needsName = on && !c.key && !st.naming[id] && !!st.catalog && !st.locked;
  useEffect(() => {
    if (needsName) void st.suggest([c.field]);
  }, [needsName]); // eslint-disable-line react-hooks/exhaustive-deps

  const r = st.resolve(c);
  const n = st.naming[id];
  const catalog = st.catalog;
  const where = (k: string) => (
    <>{t.saveTo} <strong>{catalog?.get(k)?.label ?? k}</strong> <code>{k}</code></>
  );
  return (
    <div className="save-field" onClick={(e) => e.stopPropagation()}>
      <label className="check">
        <input type="checkbox" checked={on} disabled={st.busy.includes(id)} onChange={(e) => st.setChecked(id, e.target.checked)} />
        {label ?? (c.resave ? t.saveFieldAgain : c.replaces !== undefined ? t.saveReplaced : t.saveField)}
      </label>
      {on && !st.locked && (
        <div className="save-field-detail">
          {!catalog ? (
            <small className="hint">{t.saveLoading}</small>
          ) : c.key ? (
            <small className="hint">{where(c.key)}</small>
          ) : !n || n.state === "loading" ? (
            <small className="hint">{t.saveSuggesting}</small>
          ) : n.state === "error" ? (
            <small className="error">{n.message}</small>
          ) : (
            <NamingChoice id={id} naming={n} catalog={catalog} entries={st.entries} replaces={c.replaces}
              onLocked={() => void st.load(true)} onChoice={(x) => st.setChoice(id, x)} onLabel={(l) => st.setLabel(id, l)} />
          )}
          {r.needs === "value" && <small className="error">{t.saveBadValue}</small>}
          {r.existing && !c.resave && c.replaces === undefined && (
            <label className="check">
              <input type="checkbox" checked={st.replace.includes(id)} onChange={(e) => st.setReplace(id, e.target.checked)} />
              {t.replaceValue}
            </label>
          )}
          {st.errors[id] && <small className="error">{st.errors[id]}</small>}
        </div>
      )}
    </div>
  );
}

/** reuse: where it goes. new: the proposed key's label, editable. ask: same as a candidate, or new. */
function NamingChoice({ id, naming, catalog, entries, replaces, onLocked, onChoice, onLabel }: {
  id: string;
  /** Set when the user replaced a vault value: always a choice between updating a key and new data. */
  replaces?: string | null;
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
  const stored = (k: string) =>
    entries.has(k) && (
      <small className="hint"> · {t.youHaveValue} <RevealCell id={entries.get(k)!.id} onLocked={onLocked} /></small>
    );
  if (replaces !== undefined) {
    // The agent re-read the field's wording: its opinion is preselected, the user decides.
    const opinion =
      suggestion.decision === "new" ? t.saveLooksNew
      : suggestion.decision === "reuse" && suggestion.key ? t.saveLooksSame(catalog.get(suggestion.key)?.label ?? suggestion.key)
      : t.saveLooksUnsure;
    return (
      <div className="save-ask">
        <small className="hint">{opinion}</small>
        {suggestion.candidates.map((c) => (
          <label key={c.key} className="check">
            <input type="radio" name={`save-${id}`} checked={choice === c.key} onChange={() => onChoice(c.key)} />
            {t.saveUpdate} <strong>{c.label}</strong> <code>{c.key}</code>
            {c.key === replaces && <small className="hint"> ({t.saveFilledFrom})</small>}
            {stored(c.key)}
          </label>
        ))}
        <label className="check">
          <input type="radio" name={`save-${id}`} checked={choice === NEW} disabled={!proposal} onChange={() => onChoice(NEW)} />
          {t.saveAsNew}
        </label>
        {choice === NEW && label}
      </div>
    );
  }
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
          {stored(c.key)}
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
