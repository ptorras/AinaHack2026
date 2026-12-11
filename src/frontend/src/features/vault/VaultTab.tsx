// KeePass/Zotero-like table of vault keys (issue: vault UI). Values are never shown unless the
// user clicks "reveal" (api.vault.reveal, audited). Lock state comes from api.vault.status.
import { useEffect, useState } from "react";
import { api } from "../../api/client";
import type { VaultKeyMeta, VaultStatus } from "../../api/types";
import { t } from "../../i18n/ca";

export function VaultTab() {
  const [status, setStatus] = useState<VaultStatus | null>(null);
  const [keys, setKeys] = useState<VaultKeyMeta[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.vault.status().then(setStatus, (e) => setError(String(e)));
    api.vault.keys().then(setKeys, (e) => setError(String(e)));
  }, []);

  return (
    <div className="vault">
      {status && !status.unlocked && <p>{t.vaultLocked} {/* TODO: unlock form */}</p>}
      {error && <p className="error">{error}</p>}
      <table>
        <thead>
          <tr><th>Clau</th><th>Titular</th><th>Descripció</th><th>Caduca</th><th>Origen</th></tr>
        </thead>
        <tbody>
          {keys.map((k) => (
            <tr key={k.id}>
              <td>{k.key}</td><td>{k.subject}</td><td>{k.description}</td>
              <td>{k.expires_at ?? "—"}</td><td>{k.source ?? "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
