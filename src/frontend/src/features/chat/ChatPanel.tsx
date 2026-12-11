// "Parla amb l'Agent" (issue: chat panel). Sends the workspace context with every message and
// applies returned UI actions to the shared store (D10).
import { useEffect, useRef, useState } from "react";
import { api } from "../../api/client";
import { t } from "../../i18n/ca";
import { useWorkspace, visibleMessages } from "../../state/workspace";
import { DemoCards } from "../demo/DemoCards";
import { AnswerCard } from "./AnswerCard";
import { demoAnswer, demoQuestion, type DemoMessage } from "../demo/demoAnswer";

export function ChatPanel() {
  const state = useWorkspace();
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const messages = visibleMessages(state);
  const list = useRef<HTMLDivElement>(null);
  const atBottom = useRef(true); // was the user at the bottom before the latest render?

  // Follow new messages, unless the user scrolled up to read older ones.
  useEffect(() => {
    if (atBottom.current) list.current?.scrollTo({ top: list.current.scrollHeight });
  }, [messages.length]);

  function onScroll() {
    const el = list.current!;
    atBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40;
  }

  async function send() {
    const content = draft.trim();
    if (!content) return;
    const tag = { procedure_id: state.procedureId, step_id: state.stepId };
    state.addMessage({ role: "user", content, ...tag });
    setDraft("");
    setBusy(true);
    try {
      // Only role and content: answer cards (#70) keep their data in the browser.
      const history = messages.map(({ role, content, procedure_id, step_id }) => ({ role, content, procedure_id, step_id }));
      const res = await api.chat({ message: content, context: state.context(), history });
      state.addMessage({ ...tag, ...res.message });
      state.applyActions(res.ui_actions);
    } catch (e) {
      state.addMessage({ role: "assistant", content: `⚠️ ${String(e)}`, ...tag });
    } finally {
      setBusy(false);
    }
  }

  // TEMPORARY (#50): canned answer with real web/PDF/DOCX forms. Remove with features/demo/.
  function demo() {
    const tag = { procedure_id: state.procedureId, step_id: state.stepId };
    state.addMessage({ role: "user", content: demoQuestion, ...tag });
    state.addMessage({ ...tag, ...demoAnswer() } as DemoMessage);
  }

  return (
    <div className="chat-panel">
      <div className="chat-header">
        <h2>{t.chatTitle}</h2>
        <button className="demo-trigger" onClick={demo} title="Resposta de prova (temporal)">
          🧪 Demo
        </button>
      </div>
      <div className="messages" ref={list} onScroll={onScroll}>
        {messages.map((m, i) => (
          <div key={i} className={`msg msg-${m.role}`}>
            {m.content}
            {(m as DemoMessage).demo && <DemoCards procedures={(m as DemoMessage).demo!} />}
            {m.missing && m.cardId && <AnswerCard cardId={m.cardId} request={m.missing} />}
          </div>
        ))}
      </div>
      <small className="hint">{t.chatNoPersonalData}</small>
      <form onSubmit={(e) => { e.preventDefault(); send(); }}>
        <input value={draft} disabled={busy} onChange={(e) => setDraft(e.target.value)} placeholder={t.chatPlaceholder} />
      </form>
    </div>
  );
}
