import { t } from "./i18n/ca";
import { useWorkspace } from "./state/workspace";
import { WorkspaceTab } from "./features/workspace/WorkspaceTab";
import { VaultTab } from "./features/vault/VaultTab";
import { SidePanel } from "./features/side/SidePanel";

export default function App() {
  const tab = useWorkspace((s) => s.tab);
  const setTab = useWorkspace((s) => s.setTab);

  return (
    <div className="layout">
      <main className="main">
        <nav className="tabs">
          <button className={tab === "workspace" ? "active" : ""} onClick={() => setTab("workspace")}>
            {t.tabWorkspace}
          </button>
          <button className={tab === "vault" ? "active" : ""} onClick={() => setTab("vault")}>
            {t.tabVault}
          </button>
        </nav>
        {/* The workspace stays mounted while the vault tab is open: the filled values live only in
            the open pdf.js document (#26), and unmounting it would drop them. */}
        <section className="tab-body" hidden={tab !== "workspace"}>
          <WorkspaceTab />
        </section>
        {tab === "vault" && (
          <section className="tab-body">
            <VaultTab />
          </section>
        )}
      </main>
      <aside className="side-col">
        <SidePanel />
      </aside>
    </div>
  );
}
