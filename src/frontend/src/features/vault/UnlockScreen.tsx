// First run creates the vault (password typed twice); afterwards it unlocks it.
import { useState, type FormEvent } from "react";
import { ApiError, api } from "../../api/client";
import type { VaultStatus } from "../../api/types";
import { t } from "../../i18n/ca";

export function UnlockScreen({ initialised, onUnlocked }: {
  initialised: boolean;
  onUnlocked: (s: VaultStatus) => void;
}) {
  const [password, setPassword] = useState("");
  const [repeat, setRepeat] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!initialised && password !== repeat) return setError(t.passwordMismatch);
    setBusy(true);
    setError(null);
    try {
      onUnlocked(await api.vault.unlock(password));
    } catch (err) {
      setError(err instanceof ApiError && err.status === 401 ? t.passwordWrong : String(err));
      setPassword("");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="unlock card" onSubmit={submit}>
      <h2>{initialised ? t.vaultLocked : t.vaultCreateTitle}</h2>
      {!initialised && <p className="hint">{t.vaultCreateHint}</p>}
      <label>
        {t.password}
        <input type="password" autoFocus autoComplete={initialised ? "current-password" : "new-password"}
          value={password} onChange={(e) => setPassword(e.target.value)} />
      </label>
      {!initialised && (
        <label>
          {t.passwordRepeat}
          <input type="password" autoComplete="new-password" value={repeat}
            onChange={(e) => setRepeat(e.target.value)} />
        </label>
      )}
      {error && <p className="error">{error}</p>}
      <button className="primary" disabled={busy || !password}>
        {initialised ? t.unlock : t.vaultCreate}
      </button>
    </form>
  );
}
