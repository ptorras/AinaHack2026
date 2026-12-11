// Sortable, filterable table of vault key metadata. Values stay hidden; "reveal" fetches one
// (audited by the backend) and hides it again after REVEAL_MS.
import { useEffect, useMemo, useState } from "react";
import { ApiError, api } from "../../api/client";
import type { VaultKeyMeta } from "../../api/types";
import { t } from "../../i18n/ca";
import { expiryState } from "./expiry";

const REVEAL_MS = 10_000;

type SortCol = "key" | "subject" | "description" | "expires_at" | "source";
const COLUMNS: [SortCol, string][] = [
  ["key", t.colKey],
  ["subject", t.colSubject],
  ["description", t.colDescription],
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
  const [subject, setSubject] = useState("");
  const [onlyExpiring, setOnlyExpiring] = useState(false);
  const [sort, setSort] = useState<{ col: SortCol; dir: 1 | -1 }>({ col: "key", dir: 1 });

  const subjects = useMemo(() => [...new Set(entries.map((e) => e.subject))].sort(), [entries]);

  const rows = useMemo(() => {
    const q = query.trim().toLowerCase();
    const filtered = entries.filter((e) =>
      (!subject || e.subject === subject) &&
      (!onlyExpiring || expiryState(e.expires_at) !== null) &&
      (!q || [e.key, e.subject, e.description, e.source ?? ""].some((f) => f.toLowerCase().includes(q))));
    // Empty values (no expiry, no source) always sort last; ties fall back to key, then subject.
    return filtered.sort((a, b) => {
      const va = a[sort.col] ?? "", vb = b[sort.col] ?? "";
      if (va !== vb) return !va ? 1 : !vb ? -1 : va.localeCompare(vb, "ca") * sort.dir;
      return a.key.localeCompare(b.key) || a.subject.localeCompare(b.subject);
    });
  }, [entries, query, subject, onlyExpiring, sort]);

  async function remove(e: VaultKeyMeta) {
    if (!confirm(`${t.confirmRemove}\n\n${e.key} (${e.subject})`)) return;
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
        <select value={subject} onChange={(e) => setSubject(e.target.value)}>
          <option value="">{t.allSubjects}</option>
          {subjects.map((s) => <option key={s} value={s}>{s}</option>)}
        </select>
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
              <td><code>{e.key}</code></td>
              <td>{e.subject}</td>
              <td className="desc">{e.description}</td>
              <td className="expiry"><Expiry date={e.expires_at} /></td>
              <td>{e.source ?? "—"}</td>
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

function Expiry({ date }: { date?: string | null }) {
  if (!date) return <>—</>;
  const state = expiryState(date);
  return (
    <>
      <span className="nowrap">{date}</span>{" "}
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
