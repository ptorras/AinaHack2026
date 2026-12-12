// Tràmit tabs bar (#142): one tab per session, named after its tràmit (or its first question),
// "×" to close, "+ Nou tràmit" for a fresh session with an empty chat. Closing the last tab starts
// over in a new one, so it doubles as a reset. Switching waits while the chat is replying.
import { t } from "../../i18n/ca";
import { useSessions, type SessionTab } from "../../state/sessions";
import { useWorkspace, type ChatEntry } from "../../state/workspace";

const MAX_TITLE = 32;

function firstQuestion(messages: ChatEntry[] | undefined): string | null {
  const q = messages?.find((m) => m.role === "user")?.content.trim();
  if (!q) return null;
  return q.length > MAX_TITLE ? `${q.slice(0, MAX_TITLE - 1)}…` : q;
}

export function SessionTabs() {
  const { tabs, activeId, saved, chatBusy, newTab, switchTab, closeTab } = useSessions();
  const liveMessages = useWorkspace((s) => s.messages);

  const label = (tab: SessionTab) =>
    tab.title ?? firstQuestion(tab.id === activeId ? liveMessages : saved[tab.id]?.messages) ?? t.tabsNew;

  return (
    <div className="session-tabs">
      <div role="tablist" aria-label={t.tabsLabel} className="session-tablist">
        {tabs.map((tab) => {
          const active = tab.id === activeId;
          const name = label(tab);
          return (
            <div key={tab.id} className={`session-tab${active ? " active" : ""}`}>
              <button
                role="tab"
                aria-selected={active}
                disabled={chatBusy && !active}
                onClick={() => switchTab(tab.id)}
                title={name}
              >
                {name}
              </button>
              <button
                className="session-close"
                aria-label={t.tabsClose(name)}
                title={t.tabsClose(name)}
                disabled={chatBusy}
                onClick={() => closeTab(tab.id)}
              >
                ×
              </button>
            </div>
          );
        })}
      </div>
      <button className="session-new" disabled={chatBusy} onClick={newTab}>
        + {t.tabsNew}
      </button>
      {chatBusy && <small className="hint">{t.tabsWaiting}</small>}
    </div>
  );
}
