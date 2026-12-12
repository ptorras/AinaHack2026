// Create or edit a vault entry. Creating picks a key without a value from the key catalogue;
// editing can change the value (blank = unchanged) and the expiry, matching VaultEntryUpdate.
// Label and description belong to the key (#84). Describing new data is #87.
import { useMemo, useState, type FormEvent } from "react";
import { ApiError, api } from "../../api/client";
import type { ValueType, VaultEntryUpdate, VaultKeyDef, VaultKeyMeta } from "../../api/types";
import { t } from "../../i18n/ca";

export function EntryDialog({ entry, catalog, onClose, onSaved, onLocked }: {
  entry: VaultKeyMeta | null; // null: new entry
  catalog: VaultKeyDef[];
  onClose: () => void;
  onSaved: () => void;
  onLocked: () => void;
}) {
  const isNew = entry === null;
  const [key, setKey] = useState(entry?.key ?? "");
  const [value, setValue] = useState("");
  const [expires, setExpires] = useState(entry?.expires_at ?? "");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const def = catalog.find((k) => k.key === key);
  const valueType: ValueType = entry?.value_type ?? def?.value_type ?? "string";
  const groups = useMemo(() => {
    const byPrefix = new Map<string, VaultKeyDef[]>();
    for (const k of catalog.filter((k) => !k.has_entry)) {
      const prefix = k.key.split(".")[0];
      byPrefix.set(prefix, [...(byPrefix.get(prefix) ?? []), k]);
    }
    return [...byPrefix.entries()];
  }, [catalog]);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (isNew) {
        await api.vault.create({
          key,
          value,
          expires_at: expires || null,
        });
      } else {
        const patch: VaultEntryUpdate = {};
        if (value !== "") patch.value = value;
        if (expires !== (entry.expires_at ?? "")) patch.expires_at = expires || null;
        if (Object.keys(patch).length) await api.vault.update(entry.id, patch);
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

        <label>
          {t.fieldKey}
          {isNew ? (
            <select value={key} required autoFocus onChange={(e) => setKey(e.target.value)}>
              <option value="" disabled>—</option>
              {groups.map(([prefix, keys]) => (
                <optgroup key={prefix} label={t.keyGroups[prefix] ?? prefix}>
                  {keys.map((k) => <option key={k.key} value={k.key}>{k.label} ({k.key})</option>)}
                </optgroup>
              ))}
            </select>
          ) : (
            <input value={`${def?.label ?? entry.label ?? ""} (${entry.key})`} disabled />
          )}
        </label>

        <label>
          {t.fieldValue}
          <ValueInput type={valueType} value={value} onChange={setValue} required={isNew}
            placeholder={isNew ? "" : t.valueUnchanged} autoFocus={!isNew} />
        </label>

        {(def?.description || entry?.description) && (
          <p className="hint">{def?.description || entry?.description}</p>
        )}

        <label>
          {t.fieldExpires}
          <input type="date" value={expires} onChange={(e) => setExpires(e.target.value)} />
        </label>

        {error && <p className="error">{error}</p>}
        <div className="actions">
          <button type="button" onClick={onClose}>{t.cancel}</button>
          <button className="primary" disabled={busy || (isNew && (!key || value === ""))}>{t.save}</button>
        </div>
      </form>
    </div>
  );
}

function ValueInput({ type, value, onChange, required, placeholder, autoFocus }: {
  type: ValueType;
  value: string;
  onChange: (v: string) => void;
  required: boolean;
  placeholder: string;
  autoFocus: boolean;
}) {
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
