// Create or edit a vault entry (#24, #87). Creating has two ways in (design/backend/vault-keys.md §4):
// - "Descriu-la": the user describes the data in Catalan; only the description goes to the
//   key-naming agent (POST /vault/catalog/suggest), never the value. The answer is reuse
//   ("ja existeix com a …"), new (an editable proposal) or ask ("és la mateixa dada?", with the
//   stored value revealable so the user can compare).
// - "Tria-la del catàleg": pick a key that has no value yet.
// Editing changes the value (blank = unchanged) and the expiry, matching VaultEntryUpdate.
import { useEffect, useMemo, useState, type FormEvent } from "react";
import { ApiError, api } from "../../api/client";
import type {
  KeyCandidate, KeyCollision, KeySuggestion, ValueType, VaultDocumentMeta, VaultEntryUpdate, VaultKeyCreate, VaultKeyDef,
  VaultKeyMeta,
} from "../../api/types";
import { t } from "../../i18n/ca";
import { documentTitle } from "./DocumentsPanel";
import { RevealCell } from "./EntryTable";
import { NAMESPACES, byNamespace } from "./namespaces";

const VALUE_TYPES: ValueType[] = ["string", "number", "date", "boolean", "file"];
const NEW = "__new__"; // the "it's different data" choice

export function EntryDialog({ entry, initialKey, catalog, entries, onClose, onSaved, onLocked }: {
  entry: VaultKeyMeta | null; // null: new entry
  initialKey?: string; // new entry for this catalogue key ("Dades que encara no tens")
  catalog: VaultKeyDef[];
  entries: VaultKeyMeta[];
  onClose: () => void;
  onSaved: () => void;
  onLocked: () => void;
}) {
  const isNew = entry === null;
  const [mode, setMode] = useState<"describe" | "pick">(initialKey ? "pick" : "describe");
  const [key, setKey] = useState(entry?.key ?? initialKey ?? "");
  const [value, setValue] = useState("");
  const [expires, setExpires] = useState(entry?.expires_at ?? "");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // Describe mode
  const [description, setDescription] = useState("");
  const [suggestion, setSuggestion] = useState<KeySuggestion | null>(null);
  const [descError, setDescError] = useState<string | null>(null);
  const [choice, setChoice] = useState<string | null>(null); // a key, NEW, or undecided
  const [proposal, setProposal] = useState<VaultKeyCreate | null>(null);
  const [defined, setDefined] = useState<string | null>(null); // key created by an earlier attempt
  const [replace, setReplace] = useState(false);

  const defs = useMemo(() => new Map(catalog.map((d) => [d.key, d])), [catalog]);
  const entryOf = useMemo(() => new Map(entries.map((e) => [e.key, e])), [entries]);

  // The key the value will be written to, and its type.
  const target = !isNew ? entry.key : mode === "pick" ? key : choice === NEW ? null : choice;
  const valueType: ValueType = entry?.value_type
    ?? (target ? defs.get(target)?.value_type : proposal?.value_type) ?? "string";
  const existing = isNew && target ? entryOf.get(target) : undefined;
  const ready = !isNew || (mode === "pick" ? !!key : choice !== null && (choice !== NEW || !!proposal?.label));

  const pickGroups = useMemo(
    () => byNamespace(catalog.filter((k) => !k.has_entry), (k) => k.key, (k) => k.label),
    [catalog],
  );

  async function suggest() {
    setBusy(true);
    setDescError(null);
    setSuggestion(null);
    try {
      const s = await api.vault.suggestKey({ description });
      setSuggestion(s);
      setProposal(s.new ? { ...s.new, label: s.new.label.charAt(0).toUpperCase() + s.new.label.slice(1) } : null);
      setChoice(s.decision === "reuse" ? s.key ?? null : s.decision === "new" ? NEW : null);
      setReplace(false);
    } catch (err) {
      setDescError(err instanceof ApiError && err.status === 422 ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  async function defineProposal(): Promise<string | null> {
    if (defined) return defined;
    try {
      const def = await api.vault.defineKey(proposal!);
      setDefined(def.key);
      return def.key;
    } catch (err) {
      if (!(err instanceof ApiError && err.status === 409)) throw err;
      // The id exists (vault-keys.md §5.3): ask the user instead of overwriting.
      const ids = (err.body as KeyCollision | null)?.candidates ?? [];
      const found = ids.map((id) => defs.get(id)).filter((d): d is VaultKeyDef => !!d);
      setSuggestion((s) => s && { ...s, decision: "ask", candidates: [...s.candidates, ...found.map(asCandidate)] });
      setChoice(null);
      setError(t.keyCollision);
      return null;
    }
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (!isNew) {
        const patch: VaultEntryUpdate = {};
        if (value !== "") patch.value = value;
        if (expires !== (entry.expires_at ?? "")) patch.expires_at = expires || null;
        if (Object.keys(patch).length) await api.vault.update(entry.id, patch);
      } else {
        const to = target ?? (await defineProposal());
        if (!to) return;
        const current = entryOf.get(to);
        if (current) {
          if (!replace) return setError(t.keyHasValue);
          await api.vault.update(current.id, { value, expires_at: expires || current.expires_at || null });
        } else {
          await api.vault.create({ key: to, value, expires_at: expires || null });
        }
        // The user confirmed an existing key for their wording: learn it, so the same description
        // is an exact match next time (#102). Best effort: the value is already saved.
        const confirmed = mode === "describe" && target !== null && suggestion !== null
          && (suggestion.decision === "ask" || (suggestion.decision === "reuse" && suggestion.decided_by !== "exact"));
        if (confirmed) await api.vault.addAlias(to, description.trim()).catch(() => undefined);
      }
      onSaved();
    } catch (err) {
      if (err instanceof ApiError && err.locked) return onLocked();
      setError(String(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <form className="modal card" onSubmit={submit} onKeyDown={(e) => e.key === "Escape" && onClose()}>
        <h2>{isNew ? t.newTitle : t.editTitle}</h2>

        {isNew && (
          <div className="segmented">
            <button type="button" className={mode === "describe" ? "active" : ""} onClick={() => setMode("describe")}>
              {t.modeDescribe}
            </button>
            <button type="button" className={mode === "pick" ? "active" : ""} onClick={() => setMode("pick")}>
              {t.modePick}
            </button>
          </div>
        )}

        {!isNew ? (
          <label>
            {t.fieldKey}
            <input value={`${defs.get(entry.key)?.label ?? entry.label ?? ""} (${entry.key})`} disabled />
          </label>
        ) : mode === "pick" ? (
          <label>
            {t.fieldKey}
            <select value={key} required autoFocus onChange={(e) => setKey(e.target.value)}>
              <option value="" disabled>—</option>
              {pickGroups.map(([ns, keys]) => (
                <optgroup key={ns} label={ns}>
                  {keys.map((k) => <option key={k.key} value={k.key}>{k.label} ({k.key})</option>)}
                </optgroup>
              ))}
            </select>
          </label>
        ) : (
          <>
            <label>
              {t.fieldDescribe}
              <textarea rows={2} value={description} autoFocus placeholder={t.describePlaceholder}
                onChange={(e) => { setDescription(e.target.value); setSuggestion(null); setChoice(null); setDefined(null); }}
                onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); if (description.trim()) suggest(); } }} />
            </label>
            <p className="hint">{t.describeHint}</p>
            {descError && <p className="error">{descError}</p>}
            {!suggestion && (
              <div className="actions">
                <button type="button" onClick={suggest} disabled={busy || !description.trim()}>
                  {busy ? t.suggesting : t.suggest}
                </button>
              </div>
            )}
            {suggestion && (
              <SuggestionView suggestion={suggestion} choice={choice} onChoice={(c) => { setChoice(c); setReplace(false); setError(null); }}
                proposal={proposal} onProposal={setProposal} defs={defs} entryOf={entryOf} onLocked={onLocked} />
            )}
          </>
        )}

        {(!isNew || ready) && (
          <>
            {existing && (
              <label className="check">
                <input type="checkbox" checked={replace} onChange={(e) => setReplace(e.target.checked)} />
                {t.replaceValue}
              </label>
            )}
            <label>
              {t.fieldValue}
              <ValueInput type={valueType} value={value} onChange={setValue} required={isNew}
                placeholder={isNew ? "" : t.valueUnchanged} autoFocus={!isNew} />
            </label>
            {!isNew && (defs.get(entry.key)?.description || entry.description) && (
              <p className="hint">{defs.get(entry.key)?.description || entry.description}</p>
            )}
            {isNew && mode === "pick" && defs.get(key)?.description && <p className="hint">{defs.get(key)!.description}</p>}
            <label>
              {t.fieldExpires}
              <input type="date" value={expires} onChange={(e) => setExpires(e.target.value)} />
            </label>
          </>
        )}

        {error && <p className="error">{error}</p>}
        <div className="actions">
          <button type="button" onClick={onClose}>{t.cancel}</button>
          <button className="primary"
            disabled={busy || !ready || (isNew && value === "") || (!!existing && !replace)}>{t.save}</button>
        </div>
      </form>
    </div>
  );
}

function asCandidate(d: VaultKeyDef): KeyCandidate {
  return { key: d.key, label: d.label, description: d.description, value_type: d.value_type, score: 0, exact: false, signals: {} };
}

function SuggestionView({ suggestion, choice, onChoice, proposal, onProposal, defs, entryOf, onLocked }: {
  suggestion: KeySuggestion;
  choice: string | null;
  onChoice: (c: string) => void;
  proposal: VaultKeyCreate | null;
  onProposal: (p: VaultKeyCreate) => void;
  defs: Map<string, VaultKeyDef>;
  entryOf: Map<string, VaultKeyMeta>;
  onLocked: () => void;
}) {
  if (suggestion.decision === "reuse") {
    const k = suggestion.key!;
    return (
      <div className="suggestion">
        <p>{t.suggestReuse} <strong>{defs.get(k)?.label ?? k}</strong> <code>{k}</code></p>
        {entryOf.get(k) && <p className="hint">{t.youHaveValue} <RevealCell id={entryOf.get(k)!.id} onLocked={onLocked} /></p>}
      </div>
    );
  }
  if (suggestion.decision === "new") {
    return (
      <div className="suggestion">
        <p>{t.suggestNew}</p>
        {proposal && <ProposalEditor proposal={proposal} onChange={onProposal} />}
      </div>
    );
  }
  return (
    <div className="suggestion">
      <p>{t.suggestAsk}</p>
      {suggestion.candidates.map((c) => {
        const stored = entryOf.get(c.key);
        return (
          <div key={c.key} className="choice">
            <label className="check">
              <input type="radio" name="same" checked={choice === c.key} onChange={() => onChoice(c.key)} />
              {t.askSame} <strong>{c.label}</strong> <code>{c.key}</code>
            </label>
            {c.description && <p className="hint">{c.description}</p>}
            {stored && <p className="hint">{t.youHaveValue} <RevealCell id={stored.id} onLocked={onLocked} /></p>}
          </div>
        );
      })}
      <div className="choice">
        <label className="check">
          <input type="radio" name="same" checked={choice === NEW} onChange={() => onChoice(NEW)} disabled={!proposal} />
          {t.askDifferent}
        </label>
        {choice === NEW && proposal && <ProposalEditor proposal={proposal} onChange={onProposal} />}
      </div>
    </div>
  );
}

// The proposed definition, editable before saving. The id preview mirrors app/vault/keys.slug;
// the backend computes the real one.
function ProposalEditor({ proposal, onChange }: { proposal: VaultKeyCreate; onChange: (p: VaultKeyCreate) => void }) {
  const set = (patch: Partial<VaultKeyCreate>) => onChange({ ...proposal, ...patch });
  return (
    <div className="proposal">
      <label>
        {t.fieldLabel}
        <input value={proposal.label} required onChange={(e) => set({ label: e.target.value })} />
      </label>
      <label>
        {t.fieldKeyDescription}
        <textarea rows={2} value={proposal.description ?? ""} onChange={(e) => set({ description: e.target.value })} />
      </label>
      <div className="row">
        <label>
          {t.fieldNamespace}
          <select value={proposal.namespace} onChange={(e) => set({ namespace: e.target.value })}>
            {Object.entries(NAMESPACES).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
          </select>
        </label>
        <label>
          {t.fieldName}
          <input value={proposal.name} onChange={(e) => set({ name: e.target.value })} />
        </label>
        <label>
          {t.fieldValueType}
          <select value={proposal.value_type ?? "string"} onChange={(e) => set({ value_type: e.target.value as ValueType })}>
            {VALUE_TYPES.map((v) => <option key={v} value={v}>{t.valueTypes[v]}</option>)}
          </select>
        </label>
      </div>
      <p className="hint">{t.keyId} <code>{proposal.namespace}.{slug(proposal.name)}</code></p>
    </div>
  );
}

const ID_STOP = new Set("a al als amb d de del dels el els en i l la les o per pel pels un una".split(" "));

export function slug(words: string): string {
  const folded = words.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase().replace(/l·l/g, "ll");
  const parts = folded.split(/[^a-z0-9]+/).filter((w) => w && !ID_STOP.has(w));
  while (parts.length && /^\d/.test(parts[0])) parts.shift();
  return parts.join("_");
}

function ValueInput({ type, value, onChange, required, placeholder, autoFocus }: {
  type: ValueType;
  value: string;
  onChange: (v: string) => void;
  required: boolean;
  placeholder: string;
  autoFocus: boolean;
}) {
  if (type === "file") return <DocumentSelect value={value} onChange={onChange} required={required} />;
  if (type === "boolean") {
    return (
      <select value={value} required={required} autoFocus={autoFocus} onChange={(e) => onChange(e.target.value)}>
        <option value="">{placeholder || "—"}</option>
        <option value="true">{t.yes}</option>
        <option value="false">{t.no}</option>
      </select>
    );
  }
  const inputType = type === "date" ? "date" : type === "number" ? "number" : "text";
  return (
    <input type={inputType} value={value} required={required} placeholder={placeholder}
      autoFocus={autoFocus} autoComplete="off" spellCheck={false}
      onChange={(e) => onChange(e.target.value)} />
  );
}

/** A `file` value is a stored document's id (#67): pick one from the Documents list. */
function DocumentSelect({ value, onChange, required }: { value: string; onChange: (v: string) => void; required: boolean }) {
  const [docs, setDocs] = useState<VaultDocumentMeta[] | null>(null);
  useEffect(() => {
    api.vault.documents.list().then(setDocs, () => setDocs([]));
  }, []);
  if (docs && docs.length === 0) return <p className="hint">{t.documentNone}</p>;
  return (
    <select value={value} required={required} onChange={(e) => onChange(e.target.value)}>
      <option value="">{t.documentPick}</option>
      {(docs ?? []).map((d) => (
        <option key={d.id} value={String(d.id)}>
          {documentTitle(d)} · {new Date(d.created_at).toLocaleDateString("ca")}
        </option>
      ))}
    </select>
  );
}
