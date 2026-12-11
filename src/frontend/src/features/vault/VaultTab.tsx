// KeePass/Zotero-like management of vault entries (issue #24). Values are never shown unless the
// user clicks "reveal" (api.vault.reveal, audited). Any 423 from the API sends the user back to
// the unlock screen; a timer re-checks status when the idle auto-lock deadline passes.
import { useCallback, useEffect, useState } from "react";
import { ApiError, api } from "../../api/client";
import { mockSnapshot } from "../../api/mock/vault";
import type { TaxonomyKey, VaultKeyMeta, VaultStatus } from "../../api/types";
import { t } from "../../i18n/ca";
import { EntryDialog } from "./EntryDialog";
import { EntryTable } from "./EntryTable";
import { SnapshotBar } from "./SnapshotBar";
import { UnlockScreen } from "./UnlockScreen";

const snapshot = mockSnapshot();

export function VaultTab() {
  const [status, setStatus] = useState<VaultStatus | null>(null);
  const [error, setError] = useState<unknown>(null);

  const refreshStatus = useCallback(() => {
    api.vault.status().then((s) => { setStatus(s); setError(null); }, setError);
  }, []);
  useEffect(refreshStatus, [refreshStatus]);

  // Re-check when the auto-lock deadline passes (the server may have extended it meanwhile).
  useEffect(() => {
    if (!status?.unlocked || !status.expires_at) return;
    const ms = Math.max(0, Date.parse(status.expires_at) - Date.now()) + 500;
    const timer = setTimeout(refreshStatus, Math.min(ms, 2 ** 31 - 1));
    return () => clearTimeout(timer);
  }, [status, refreshStatus]);

  return (
    <div className="vault">
      {snapshot && <SnapshotBar name={snapshot} />}
      {error ? <ErrorMessage error={error} />
        : !status ? <p className="hint">{t.loading}</p>
        : !status.unlocked ? <UnlockScreen initialised={status.initialised} onUnlocked={setStatus} />
        : <VaultBrowser status={status} onLocked={refreshStatus} />}
    </div>
  );
}

function VaultBrowser({ status, onLocked }: { status: VaultStatus; onLocked: () => void }) {
  const [entries, setEntries] = useState<VaultKeyMeta[] | null>(null);
  const [taxonomy, setTaxonomy] = useState<TaxonomyKey[]>([]);
  const [editing, setEditing] = useState<VaultKeyMeta | "new" | null>(null);
  const [error, setError] = useState<unknown>(null);

  const reload = useCallback(() => {
    api.vault.keys().then(setEntries, setError);
  }, []);
  useEffect(() => {
    reload();
    api.vault.taxonomy().then(setTaxonomy, setError);
  }, [reload]);

  async function lock() {
    await api.vault.lock().catch(() => undefined);
    onLocked();
  }

  return (
    <>
      <div className="toolbar">
        <button className="primary" onClick={() => setEditing("new")}>+ {t.newEntry}</button>
        <span className="grow" />
        {status.expires_at && (
          <span className="hint">
            {t.autoLockAt} {new Date(status.expires_at).toLocaleTimeString("ca", { hour: "2-digit", minute: "2-digit" })}
          </span>
        )}
        <button onClick={lock}>🔒 {t.lock}</button>
      </div>
      {error ? <ErrorMessage error={error} />
        : !entries ? <p className="hint">{t.loading}</p>
        : <EntryTable entries={entries} onEdit={setEditing} onChanged={reload} onLocked={onLocked} />}
      {editing && (
        <EntryDialog
          entry={editing === "new" ? null : editing}
          taxonomy={taxonomy}
          subjects={[...new Set(entries?.map((e) => e.subject))]}
          onClose={() => setEditing(null)}
          onSaved={() => { setEditing(null); reload(); }}
          onLocked={onLocked}
        />
      )}
    </>
  );
}

function ErrorMessage({ error }: { error: unknown }) {
  if (error instanceof ApiError && error.notImplemented) return <p className="hint">{t.notImplementedVault}</p>;
  return <p className="error">{String(error)}</p>;
}
