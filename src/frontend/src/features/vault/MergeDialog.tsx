// Merge a key into another (#84, #87; vault-keys.md §5.4): the value and aliases move to the
// target, and the old id keeps working as an alias. When both keys hold a value the user picks
// which one survives, with both revealable.
import { useMemo, useState, type FormEvent } from "react";
import { ApiError, api } from "../../api/client";
import type { VaultKeyDef, VaultKeyMeta } from "../../api/types";
import { t } from "../../i18n/ca";
import { RevealCell } from "./EntryTable";
import { byNamespace } from "./namespaces";

export function MergeDialog({ source, catalog, entries, onClose, onMerged, onLocked }: {
  source: VaultKeyMeta;
  catalog: VaultKeyDef[];
  entries: VaultKeyMeta[];
  onClose: () => void;
  onMerged: () => void;
  onLocked: () => void;
}) {
  const [into, setInto] = useState("");
  const [keep, setKeep] = useState<"source" | "target">("source");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // Only keys of the same type can hold the value.
  const groups = useMemo(() => byNamespace(
    catalog.filter((d) => d.key !== source.key && d.value_type === source.value_type),
    (d) => d.key, (d) => d.label,
  ), [catalog, source]);
  const targetEntry = entries.find((e) => e.key === into);
  const targetLabel = catalog.find((d) => d.key === into)?.label ?? into;

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.vault.mergeKey(source.key, { into, keep: targetEntry ? keep : null });
      onMerged();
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
        <h2>{t.mergeTitle}</h2>
        <p>{t.mergeHint} <strong>{source.label || source.key}</strong> <code>{source.key}</code></p>
        <label>
          {t.mergeInto}
          <select value={into} required autoFocus onChange={(e) => setInto(e.target.value)}>
            <option value="" disabled>—</option>
            {groups.map(([ns, defs]) => (
              <optgroup key={ns} label={ns}>
                {defs.map((d) => <option key={d.key} value={d.key}>{d.label} ({d.key})</option>)}
              </optgroup>
            ))}
          </select>
        </label>
        {targetEntry && (
          <fieldset className="keep">
            <legend>{t.mergeBothHaveValue}</legend>
            <label className="check">
              <input type="radio" name="keep" checked={keep === "source"} onChange={() => setKeep("source")} />
              {source.label || source.key}: <RevealCell id={source.id} onLocked={onLocked} />
            </label>
            <label className="check">
              <input type="radio" name="keep" checked={keep === "target"} onChange={() => setKeep("target")} />
              {targetLabel}: <RevealCell id={targetEntry.id} onLocked={onLocked} />
            </label>
          </fieldset>
        )}
        {error && <p className="error">{error}</p>}
        <div className="actions">
          <button type="button" onClick={onClose}>{t.cancel}</button>
          <button className="primary" disabled={busy || !into}>{t.merge}</button>
        </div>
      </form>
    </div>
  );
}
