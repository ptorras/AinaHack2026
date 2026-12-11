// Dev-only bar shown when the Vault API is served by the mock (fixtures/vault/README.md).
import { SNAPSHOTS, resetSnapshot, selectSnapshot } from "../../api/mock/vault";
import { t } from "../../i18n/ca";

export function SnapshotBar({ name }: { name: string }) {
  return (
    <div className="snapshot-bar" title={SNAPSHOTS[name]?.description}>
      <strong>{t.mockBanner}</strong>
      <select value={name} onChange={(e) => selectSnapshot(e.target.value)}>
        {Object.keys(SNAPSHOTS).sort().map((n) => <option key={n} value={n}>{n}</option>)}
      </select>
      <span className="hint">{SNAPSHOTS[name]?.description}</span>
      <button onClick={() => resetSnapshot(name)}>{t.mockReset}</button>
      <button onClick={() => selectSnapshot("off")}>{t.mockOff}</button>
    </div>
  );
}
