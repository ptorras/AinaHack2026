// Your vault as grouped rows (#76): the same row look as the fill panel, grouped by key namespace.
// Values stay hidden; "reveal" fetches one (audited by the backend) and hides it again after
// REVEAL_MS.
import { useEffect, useMemo, useState } from "react";
import { ApiError, api } from "../../api/client";
import type { EntrySource, VaultKeyMeta } from "../../api/types";
import { t } from "../../i18n/ca";
import { DataGroup, DataRow } from "../fill/DataRow";
import { expiryState } from "./expiry";

const REVEAL_MS = 10_000;

// Namespace of a key ("identity.nif" → "identity"), shown in Catalan. Both the current English
// seed ids and the Catalan ones proposed in #60 are covered.
const NAMESPACES: Record<string, string> = {
  identity: "Identitat", identitat: "Identitat",
  contact: "Contacte", contacte: "Contacte",
  address: "Adreça", adreca: "Adreça",
  family: "Família", familia: "Família",
  work: "Feina", feina: "Feina",
  education: "Formació", formacio: "Formació",
  health: "Salut", salut: "Salut",
  social_security: "Seguretat Social", seguretat_social: "Seguretat Social",
  tax: "Fiscal", fiscal: "Fiscal",
  bank: "Banc", banc: "Banc",
  vehicle: "Vehicle",
  housing: "Habitatge", habitatge: "Habitatge",
  documents: "Documents",
};
const namespaceOf = (key: string) => {
  const ns = key.split(".")[0];
  return NAMESPACES[ns] ?? (key.includes(".") ? ns : t.vaultOther);
};

export function EntryTable({ entries, onEdit, onChanged, onLocked }: {
  entries: VaultKeyMeta[];
  onEdit: (e: VaultKeyMeta) => void;
  onChanged: () => void;
  onLocked: () => void;
}) {
  const [query, setQuery] = useState("");
  const [onlyExpiring, setOnlyExpiring] = useState(false);

  const groups = useMemo(() => {
    const q = query.trim().toLowerCase();
    const filtered = entries.filter((e) =>
      (!onlyExpiring || expiryState(e.expires_at) !== null) &&
      (!q || [e.key, e.description, sourceLabel(e.source), namespaceOf(e.key)].some((f) => f.toLowerCase().includes(q))));
    const byNs = new Map<string, VaultKeyMeta[]>();
    for (const e of filtered.sort((a, b) => (a.description || a.key).localeCompare(b.description || b.key, "ca"))) {
      const ns = namespaceOf(e.key);
      byNs.set(ns, [...(byNs.get(ns) ?? []), e]);
    }
    return [...byNs.entries()].sort(([a], [b]) => a.localeCompare(b, "ca"));
  }, [entries, query, onlyExpiring]);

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
      <div className="vault-rows">
        {groups.map(([ns, rows]) => (
          <DataGroup key={ns} title={ns} count={rows.length}>
            {rows.map((e) => (
              <DataRow
                key={e.id}
                title={e.description || e.key}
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
                    <button className="danger" onClick={() => remove(e)}>{t.remove}</button>
                  </>
                }
              >
                <RevealCell id={e.id} onLocked={onLocked} />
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
