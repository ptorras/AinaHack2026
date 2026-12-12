// "Dades que encara no tens" (#87): catalogue keys without a value, grouped by namespace, so the
// user can see what the vault knows about and fill it in. Collapsed by default.
import { useMemo } from "react";
import type { VaultKeyDef } from "../../api/types";
import { t } from "../../i18n/ca";
import { DataGroup, DataRow } from "../fill/DataRow";
import { byNamespace } from "./namespaces";

export function MissingKeys({ catalog, onAdd }: { catalog: VaultKeyDef[]; onAdd: (key: string) => void }) {
  const missing = useMemo(() => catalog.filter((d) => !d.has_entry && d.value_type !== "file"), [catalog]);
  const groups = useMemo(() => byNamespace(missing, (d) => d.key, (d) => d.label), [missing]);
  if (!missing.length) return null;
  return (
    <details className="missing-keys">
      <summary>{t.missingKeys(missing.length)}</summary>
      <div className="vault-rows">
        {groups.map(([ns, defs]) => (
          <DataGroup key={ns} title={ns} count={defs.length}>
            {defs.map((d) => (
              <DataRow key={d.key} title={d.label} meta={<><code>{d.key}</code>{d.description && <> · {d.description}</>}</>}
                actions={<button onClick={() => onAdd(d.key)}>+ {t.add}</button>} />
            ))}
          </DataGroup>
        ))}
      </div>
    </details>
  );
}
