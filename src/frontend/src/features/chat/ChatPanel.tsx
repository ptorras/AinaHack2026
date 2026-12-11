// "Parla amb l'Agent" (issue: chat panel). Sends the workspace context with every message and
// applies returned UI actions to the shared store (D10).
import { useState } from "react";
import { api } from "../../api/client";
import { t } from "../../i18n/ca";
import { useWorkspace, visibleMessages } from "../../state/workspace";

export function ChatPanel() {
  const state = useWorkspace();
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const messages = visibleMessages(state);

  async function send() {
    const content = draft.trim();
    if (!content) return;
    const tag = { procedure_id: state.procedureId, step_id: state.stepId };
    state.addMessage({ role: "user", content, ...tag });
    setDraft("");
    setBusy(true);
    try {
      const res = await api.chat({ message: content, context: state.context(), history: messages });
      state.addMessage({ ...tag, ...res.message });
      state.applyActions(res.ui_actions);
    } catch (e) {
      state.addMessage({ role: "assistant", content: `⚠️ ${String(e)}`, ...tag });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="chat-panel">
      <h2>{t.chatTitle}</h2>
      <div className="messages">
        {messages.map((m, i) => (
          <div key={i} className={`msg msg-${m.role}`}>{m.content}</div>
        ))}
      </div>
      <small className="hint">{t.chatNoPersonalData}</small>
      <form onSubmit={(e) => { e.preventDefault(); send(); }}>
        <input value={draft} disabled={busy} onChange={(e) => setDraft(e.target.value)} placeholder={t.chatPlaceholder} />
      </form>
    </div>
  );
}
