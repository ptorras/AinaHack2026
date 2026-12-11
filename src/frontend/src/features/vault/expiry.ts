// Expiry helpers. Dates are ISO "YYYY-MM-DD" compared as local calendar days.
export const SOON_DAYS = 30;

export type ExpiryState = "expired" | "soon" | null;

function today(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

export function daysUntil(isoDate: string): number {
  const ms = Date.parse(`${isoDate}T00:00:00Z`) - Date.parse(`${today()}T00:00:00Z`);
  return Math.round(ms / 86_400_000);
}

/** "expired" once the date has passed (an entry is still valid on its expiry day). */
export function expiryState(expires_at?: string | null): ExpiryState {
  if (!expires_at) return null;
  const days = daysUntil(expires_at);
  if (days < 0) return "expired";
  if (days <= SOON_DAYS) return "soon";
  return null;
}
