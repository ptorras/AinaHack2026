// Key namespaces in Catalan (app/vault/keys.py NAMESPACES). Ids from before #83 (English) still
// get a name so old local vaults read well.
import { t } from "../../i18n/ca";

export const NAMESPACES: Record<string, string> = {
  identitat: "Identitat",
  contacte: "Contacte",
  adreca: "Adreça",
  familia: "Família",
  feina: "Feina",
  formacio: "Formació",
  salut: "Salut",
  seguretat_social: "Seguretat Social",
  fiscal: "Fiscal",
  banc: "Banc",
  vehicle: "Vehicle",
  habitatge: "Habitatge",
  documents: "Documents",
  altres: "Altres",
};

const LEGACY: Record<string, string> = {
  identity: "Identitat", contact: "Contacte", address: "Adreça", family: "Família", work: "Feina",
  education: "Formació", health: "Salut", social_security: "Seguretat Social", tax: "Fiscal",
  bank: "Banc", housing: "Habitatge", documents: "Documents",
};

/** "identitat.nif" → "Identitat". */
export function namespaceOf(key: string): string {
  const ns = key.split(".")[0];
  return NAMESPACES[ns] ?? LEGACY[ns] ?? (key.includes(".") ? ns : t.vaultOther);
}

/** Items grouped by namespace label, groups and items sorted in Catalan order. */
export function byNamespace<T>(items: T[], key: (x: T) => string, label: (x: T) => string): [string, T[]][] {
  const groups = new Map<string, T[]>();
  for (const x of [...items].sort((a, b) => label(a).localeCompare(label(b), "ca"))) {
    const ns = namespaceOf(key(x));
    groups.set(ns, [...(groups.get(ns) ?? []), x]);
  }
  return [...groups.entries()].sort(([a], [b]) => a.localeCompare(b, "ca"));
}
