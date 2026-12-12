// Filling the open form with the user's vault data (#26, #166): one call = consent for the fields
// given, then the single-use values go straight into the form (pdf.js or the site's page) and are
// never kept in the store, which only records which fields were filled. Also knows whether the
// vault is locked, so the prompt can ask for the password before the first try.
import { useEffect, useState } from "react";
import { ApiError, api } from "../../api/client";
import { useWorkspace } from "../../state/workspace";

export type VaultLock = "unknown" | "locked" | "unlocked" | "none"; // none: no vault created yet

export function useVaultFill() {
  const vaultVersion = useWorkspace((s) => s.vaultVersion);
  const [lock, setLock] = useState<VaultLock>("unknown");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<{ filled: number; failed: number } | null>(null);

  const refresh = () =>
    api.vault.status().then(
      (st) => setLock(!st.initialised ? "none" : st.unlocked ? "unlocked" : "locked"),
      () => setLock("unknown"),
    );
  useEffect(() => void refresh(), [vaultVersion]);

  /** Fill these vault fields into the open form. A locked vault switches to "locked" instead. */
  async function fill(fieldIds: string[]) {
    const { fill: session, pdfForm, setFilled } = useWorkspace.getState();
    if (!session || !pdfForm || !fieldIds.length) return;
    setBusy(true);
    setError(null);
    try {
      const token = await api.forms.consent({ plan: session.plan, approved_field_ids: fieldIds });
      const { values } = await api.forms.fillValues(token.token);
      const res = pdfForm.applyValues(values, { merge: true });
      setFilled(res.applied);
      setResult({ filled: res.applied.length, failed: fieldIds.length - res.applied.length });
    } catch (e) {
      if (e instanceof ApiError && e.locked) await refresh();
      else setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return { lock, setLock, busy, error, result, fill };
}
