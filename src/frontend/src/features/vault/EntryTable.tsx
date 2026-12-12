// Your vault as grouped rows (#76): the same row look as the fill panel, grouped by key namespace.
// Values stay hidden; "reveal" fetches one (audited by the backend) and hides it again after
// REVEAL_MS.
import { useEffect, useMemo, useState } from "react";
import { ApiError, api } from "../../api/client";
import type { EntrySource, VaultKeyMeta } from "../../api/types";
import { t } from "../../i18n/ca";
import { DataGroup, DataRow } from "../fill/DataRow";
import { downloadDocument } from "./DocumentsPanel";
import { expiryState } from "./expiry";
import { byNamespace, namespaceOf } from "./namespaces";

const REVEAL_MS = 10_000;

export function EntryTable({ entries, onEdit, onMerge, onChanged, onLocked }: {
  entries: VaultKeyMeta[];
  onEdit: (e: VaultKeyMeta) => void;
  onMerge: (e: VaultKeyMeta) => void;
  onChanged: () => void;
  onLocked: () => void;
}) {
  const [query, setQuery] = useState("");
  const [onlyExpiring, setOnlyExpiring] = useState(false);

  const groups = useMemo(() => {
    const q = query.trim().toLowerCase();
    const filtered = entries.filter((e) =>
      (!onlyExpiring || expiryState(e.expires_at) !== null) &&
      (!q || [e.key, e.label, e.description, sourceLabel(e.source), namespaceOf(e.key)].some((f) => f.toLowerCase().includes(q))));
    return byNamespace(filtered, (e) => e.key, (e) => e.label || e.key);
  }, [entries, query, onlyExpiring]);

  async function remove(e: VaultKeyMeta) {
    if (!confirm(`${t.confirmRemove}\n\n${e.label || e.key}`)) return;
    try {
      await api.vault.remove(e.id);
      onChanged();
    } catch (err) {
      if (err instanceof ApiError && err.locked) onLocked();
      else alert(String(err));
    }
  }

  return (
    <>
      <div className="toolbar">
        <input className="grow" type="search" placeholder={t.filterPlaceholder} value={query}
          onChange={(e) => setQuery(e.target.value)} />
        <label className="check">
          <input type="checkbox" checked={onlyExpiring} onChange={(e) => setOnlyExpiring(e.target.checked)} />
          {t.onlyExpiring}
        </label>
      </div>
      <div className="vault-rows">
        {groups.map(([ns, rows]) => (
          <DataGroup key={ns} title={ns} count={rows.length}>
            {rows.map((e) => (
              <DataRow
                key={e.id}
                title={e.label || e.key}
                meta={
                  <>
                    <code>{e.key}</code>
                    {sourceLabel(e.source) && <> · {sourceLabel(e.source)}</>}
                    {e.expires_at && <> · {t.colExpires}: <Expiry date={e.expires_at} /></>}
                  </>
                }
                badges={<ExpiryBadge date={e.expires_at} />}
                actions={
                  <>
                    <button onClick={() => onEdit(e)}>{t.edit}</button>
                    <button onClick={() => onMerge(e)} title={t.mergeTooltip}>{t.merge}</button>
                    <button className="danger" onClick={() => remove(e)}>{t.remove}</button>
                  </>
                }
              >
                {e.value_type === "file"
                  ? <FileCell id={e.id} onLocked={onLocked} />
                  : <RevealCell id={e.id} onLocked={onLocked} />}
              </DataRow>
            ))}
          </DataGroup>
        ))}
      </div>
      {groups.length === 0 && <p className="hint">{entries.length ? t.noMatches : t.noEntries}</p>}
    </>
  );
}

function ExpiryBadge({ date }: { date?: string | null }) {
  const state = date ? expiryState(date) : null;
  if (state === "expired") return <span className="badge badge-expired">{t.expired}</span>;
  if (state === "soon") return <span className="badge badge-soon">{t.expiringSoon}</span>;
  return null;
}

// Provenance as stored by the backend (manual | snapshot | form), shown in Catalan. Entries
// written before #83 may still hold other strings; those are shown as they are.
const SOURCE_LABELS: Record<EntrySource, string> = {
  manual: t.sourceManual,
  snapshot: t.sourceSnapshot,
  form: t.sourceForm,
  document: t.sourceDocument,
};

export function sourceLabel(source?: string | null): string {
  if (!source) return "";
  return SOURCE_LABELS[source as EntrySource] ?? source;
}

// "2026-12-11" → "11/12/2026", parsed as a calendar date (no timezone shift).
function formatDate(iso: string): string {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(y, m - 1, d).toLocaleDateString("ca", { day: "2-digit", month: "2-digit", year: "numeric" });
}

export function Expiry({ date }: { date?: string | null }) {
  if (!date) return <>—</>;
  return <span className="nowrap">{formatDate(date)}</span>;
}

export function RevealCell({ id, onLocked }: { id: number; onLocked: () => void }) {
  const [value, setValue] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (value === null) return;
    const timer = setTimeout(() => setValue(null), REVEAL_MS);
    return () => clearTimeout(timer);
  }, [value]);

  async function reveal() {
    setBusy(true);
    try {
      setValue((await api.vault.reveal(id)).value);
    } catch (err) {
      if (err instanceof ApiError && err.locked) onLocked();
      else alert(String(err));
    } finally {
      setBusy(false);
    }
  }

  return value === null ? (
    <span className="secret">
      <span className="mask">••••••</span>
      <button onClick={reveal} disabled={busy}>{t.reveal}</button>
    </span>
  ) : (
    <span className="secret revealed">
      <span className="value">{value}</span>
      <button onClick={() => setValue(null)}>{t.hide}</button>
    </span>
  );
}

/** A `file` entry (#67): its value is a stored document's id. Reading it is audited like any
 * reveal; the file is then downloaded (audited too). */
function FileCell({ id, onLocked }: { id: number; onLocked: () => void }) {
  async function download() {
    try {
      const { value } = await api.vault.reveal(id);
      await downloadDocument(Number(value), onLocked);
    } catch (err) {
      if (err instanceof ApiError && err.locked) onLocked();
      else alert(String(err));
    }
  }
  return <button onClick={() => void download()}>{t.documentDownload}</button>;
}
