import { t } from "./i18n/ca";
import { useWorkspace } from "./state/workspace";
import { WorkspaceTab } from "./features/workspace/WorkspaceTab";
import { VaultTab } from "./features/vault/VaultTab";
import { ChatPanel } from "./features/chat/ChatPanel";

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
        <section className="tab-body">{tab === "workspace" ? <WorkspaceTab /> : <VaultTab />}</section>
      </main>
      <aside className="chat">
        <ChatPanel />
      </aside>
    </div>
  );
}
