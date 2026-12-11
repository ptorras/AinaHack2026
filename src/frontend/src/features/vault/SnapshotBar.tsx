// Dev-only: load a dummy vault snapshot (fixtures/vault/README.md) through the backend's dev
// endpoints. Renders nothing unless the backend runs with DEV_MODE (as `make dev` does).
import { useEffect, useState } from "react";
import { api } from "../../api/client";
import type { VaultSnapshotInfo, VaultStatus } from "../../api/types";
import { t } from "../../i18n/ca";

export function SnapshotBar({ onLoaded }: { onLoaded: (s: VaultStatus) => void }) {
  const [snapshots, setSnapshots] = useState<VaultSnapshotInfo[] | null>(null);
  const [name, setName] = useState("demo");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api.dev.vaultSnapshots().then(setSnapshots, () => setSnapshots(null));
  }, []);
  if (!snapshots?.length) return null;

  const selected = snapshots.find((s) => s.name === name) ?? snapshots[0];

  async function load() {
    if (!confirm(`${t.devSnapshotConfirm} «${selected.name}».`)) return;
    setBusy(true);
    try {
      onLoaded(await api.dev.loadVaultSnapshot(selected.name));
    } catch (err) {
      alert(String(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="snapshot-bar">
      <strong>{t.devSnapshots}</strong>
      <select value={selected.name} onChange={(e) => setName(e.target.value)}>
        {snapshots.map((s) => <option key={s.name} value={s.name}>{s.name} ({s.entries})</option>)}
      </select>
      <span className="hint" title={selected.description}>
        {selected.password !== null && <>{t.devSnapshotPassword}: <code>{selected.password}</code> · </>}
        {selected.description}
      </span>
      <button onClick={load} disabled={busy}>{t.devSnapshotLoad}</button>
    </div>
  );
}
