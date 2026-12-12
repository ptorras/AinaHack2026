// KeePass/Zotero-like management of vault entries (issue #24). Values are never shown unless the
// user clicks "reveal" (api.vault.reveal, audited). Any 423 from the API sends the user back to
// the unlock screen; a timer re-checks status when the idle auto-lock deadline passes.
import { useCallback, useEffect, useState } from "react";
import { useWorkspace } from "../../state/workspace";
import { ApiError, api } from "../../api/client";
import type { VaultKeyDef, VaultKeyMeta, VaultStatus } from "../../api/types";
import { t } from "../../i18n/ca";
import { EntryDialog } from "./EntryDialog";
import { DocumentsPanel } from "./DocumentsPanel";
import { EntryTable } from "./EntryTable";
import { MergeDialog } from "./MergeDialog";
import { MissingKeys } from "./MissingKeys";
import { SnapshotBar } from "./SnapshotBar";
import { UnlockScreen } from "./UnlockScreen";

export function VaultTab() {
  const [status, setStatus] = useState<VaultStatus | null>(null);
  const [error, setError] = useState<unknown>(null);

  const refreshStatus = useCallback(() => {
    api.vault.status().then((s) => { setStatus(s); setError(null); }, setError);
  }, []);
  // Also on any vault change: an unlock or lock from the fill panel shows here too (#72).
  const vaultVersion = useWorkspace((s) => s.vaultVersion);
  useEffect(refreshStatus, [refreshStatus, vaultVersion]);

  // Re-check when the auto-lock deadline passes (the server may have extended it meanwhile).
  useEffect(() => {
    if (!status?.unlocked || !status.expires_at) return;
    const ms = Math.max(0, Date.parse(status.expires_at) - Date.now()) + 500;
    const timer = setTimeout(refreshStatus, Math.min(ms, 2 ** 31 - 1));
    return () => clearTimeout(timer);
  }, [status, refreshStatus]);

  return (
    <div className="vault">
      <SnapshotBar onLoaded={setStatus} />
      {error ? <ErrorMessage error={error} />
        : !status ? <p className="hint">{t.loading}</p>
        : !status.unlocked ? <UnlockScreen initialised={status.initialised} onUnlocked={setStatus} />
        : <VaultBrowser status={status} onLocked={refreshStatus} />}
    </div>
  );
}

function VaultBrowser({ status, onLocked }: { status: VaultStatus; onLocked: () => void }) {
  const [entries, setEntries] = useState<VaultKeyMeta[] | null>(null);
  const [catalog, setCatalog] = useState<VaultKeyDef[]>([]);
  // "new", a catalogue key to fill in, or an entry to edit.
  const [editing, setEditing] = useState<VaultKeyMeta | { newKey?: string } | null>(null);
  const [merging, setMerging] = useState<VaultKeyMeta | null>(null);
  const [error, setError] = useState<unknown>(null);

  const reload = useCallback(() => {
    // Locked meanwhile (e.g. from the fill panel): back to the unlock screen, not an error.
    const failed = (e: unknown) => (e instanceof ApiError && e.locked ? onLocked() : setError(e));
    api.vault.keys().then(setEntries, failed);
    api.vault.catalog().then(setCatalog, failed);
  }, [onLocked]);
  // Any vault write reloads the list, including saves from the fill panel beside it (#72).
  const vaultVersion = useWorkspace((s) => s.vaultVersion);
  useEffect(() => {
    reload();
  }, [reload, vaultVersion]);

  async function lock() {
    await api.vault.lock().catch(() => undefined);
    onLocked();
  }

  return (
    <>
      <div className="toolbar">
        <button className="primary" onClick={() => setEditing({})}>+ {t.newEntry}</button>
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
        : (
          <>
            <EntryTable entries={entries} onEdit={setEditing} onMerge={setMerging} onChanged={reload} onLocked={onLocked} />
            <MissingKeys catalog={catalog} onAdd={(key) => setEditing({ newKey: key })} />
            <DocumentsPanel onLocked={onLocked} />
          </>
        )}
      {editing && (
        <EntryDialog
          entry={"id" in editing ? editing : null}
          initialKey={"id" in editing ? undefined : editing.newKey}
          catalog={catalog}
          entries={entries ?? []}
          onClose={() => setEditing(null)}
          onSaved={() => { setEditing(null); reload(); }}
          onLocked={onLocked}
        />
      )}
      {merging && (
        <MergeDialog
          source={merging}
          catalog={catalog}
          entries={entries ?? []}
          onClose={() => setMerging(null)}
          onMerged={() => { setMerging(null); reload(); }}
          onLocked={onLocked}
        />
      )}
    </>
  );
}

function ErrorMessage({ error }: { error: unknown }) {
  return <p className="error">{String(error)}</p>;
}
