// Sortable, filterable table of vault key metadata. Values stay hidden; "reveal" fetches one
// (audited by the backend) and hides it again after REVEAL_MS.
import { useEffect, useMemo, useState } from "react";
import { ApiError, api } from "../../api/client";
import type { EntrySource, VaultKeyMeta } from "../../api/types";
import { t } from "../../i18n/ca";
import { expiryState } from "./expiry";

const REVEAL_MS = 10_000;

type SortCol = "description" | "expires_at" | "source";
const COLUMNS: [SortCol, string][] = [
  ["description", t.colData],
  ["expires_at", t.colExpires],
  ["source", t.colSource],
];

export function EntryTable({ entries, onEdit, onChanged, onLocked }: {
  entries: VaultKeyMeta[];
  onEdit: (e: VaultKeyMeta) => void;
  onChanged: () => void;
  onLocked: () => void;
}) {
  const [query, setQuery] = useState("");
  const [onlyExpiring, setOnlyExpiring] = useState(false);
  const [sort, setSort] = useState<{ col: SortCol; dir: 1 | -1 }>({ col: "description", dir: 1 });

  const rows = useMemo(() => {
    const q = query.trim().toLowerCase();
    const filtered = entries.filter((e) =>
      (!onlyExpiring || expiryState(e.expires_at) !== null) &&
      (!q || [e.key, e.description, sourceLabel(e.source)].some((f) => f.toLowerCase().includes(q))));
    // Empty values (no expiry, no source) always sort last; ties fall back to the key.
    return filtered.sort((a, b) => {
      const va = a[sort.col] ?? "", vb = b[sort.col] ?? "";
      if (va !== vb) return !va ? 1 : !vb ? -1 : va.localeCompare(vb, "ca") * sort.dir;
      return a.key.localeCompare(b.key);
    });
  }, [entries, query, onlyExpiring, sort]);

  async function remove(e: VaultKeyMeta) {
    if (!confirm(`${t.confirmRemove}\n\n${e.description || e.key}`)) return;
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
      <table className="vault-table">
        <thead>
          <tr>
            {COLUMNS.map(([col, label]) => (
              <th key={col} className="sortable" aria-sort={sort.col === col ? (sort.dir === 1 ? "ascending" : "descending") : "none"}
                onClick={() => setSort((s) => ({ col, dir: s.col === col ? (-s.dir as 1 | -1) : 1 }))}>
                {label} {sort.col === col ? (sort.dir === 1 ? "▲" : "▼") : ""}
              </th>
            ))}
            <th>{t.colValue}</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {rows.map((e) => (
            <tr key={e.id}>
              <td className="desc">
                {e.description || <span className="hint">—</span>}
                <code className="key">{e.key}</code>
              </td>
              <td className="expiry"><Expiry date={e.expires_at} /></td>
              <td>{sourceLabel(e.source) || "—"}</td>
              <td><RevealCell id={e.id} onLocked={onLocked} /></td>
              <td className="nowrap">
                <button onClick={() => onEdit(e)}>{t.edit}</button>
                <button className="danger" onClick={() => remove(e)}>{t.remove}</button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {rows.length === 0 && <p className="hint">{entries.length ? t.noMatches : t.noEntries}</p>}
    </>
  );
}

// Provenance as stored by the backend (manual | snapshot | form), shown in Catalan. Entries
// written before #83 may still hold other strings; those are shown as they are.
const SOURCE_LABELS: Record<EntrySource, string> = {
  manual: t.sourceManual,
  snapshot: t.sourceSnapshot,
  form: t.sourceForm,
};

function sourceLabel(source?: string | null): string {
  if (!source) return "";
  return SOURCE_LABELS[source as EntrySource] ?? source;
}

// "2026-12-11" → "11/12/2026", parsed as a calendar date (no timezone shift).
function formatDate(iso: string): string {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(y, m - 1, d).toLocaleDateString("ca", { day: "2-digit", month: "2-digit", year: "numeric" });
}

function Expiry({ date }: { date?: string | null }) {
  if (!date) return <>—</>;
  const state = expiryState(date);
  return (
    <>
      <span className="nowrap">{formatDate(date)}</span>{" "}
      {state === "expired" && <span className="badge badge-expired">{t.expired}</span>}
      {state === "soon" && <span className="badge badge-soon">{t.expiringSoon}</span>}
    </>
  );
}

function RevealCell({ id, onLocked }: { id: number; onLocked: () => void }) {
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
