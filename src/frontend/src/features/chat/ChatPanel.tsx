// "Parla amb l'Agent" (issue: chat panel). Sends the workspace context with every message and
// applies returned UI actions to the shared store (D10).
import { useEffect, useRef, useState } from "react";
import { api } from "../../api/client";
import { t } from "../../i18n/ca";
import { useWorkspace, visibleMessages } from "../../state/workspace";
import { DemoCards } from "../demo/DemoCards";
import { demoAnswer, demoQuestion, type DemoMessage } from "../demo/demoAnswer";

export function ChatPanel() {
  const state = useWorkspace();
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const askField = state.askField;
  const askedField = askField ? state.fill?.fields.find((f) => f.field_id === askField) : undefined;
  // In a "?" block (#80) only that field's turns are shown; otherwise the usual step-filtered chat.
  const messages = askField ? state.messages.filter((m) => m.field_id === askField) : visibleMessages(state);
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
    if (askField && askedField && state.fill) return sendFieldQuestion(content);
    const tag = { procedure_id: state.procedureId, step_id: state.stepId };
    state.addMessage({ role: "user", content, ...tag });
    setDraft("");
    setBusy(true);
    try {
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

  // "?" block (#80): when it opens on a field with no turns yet, ask the AI for a brief help
  // automatically, so the user starts from an explanation and only asks what is still unclear.
  const introsAsked = useRef(new Set<string>());
  useEffect(() => {
    const fill = state.fill;
    if (!askField || !askedField || !fill) return;
    if (introsAsked.current.has(askField) || state.messages.some((m) => m.field_id === askField)) return;
    introsAsked.current.add(askField);
    const id = `intro-${askField}-${Date.now()}`;
    const help = fill.explanations[askField];
    state.addMessage({
      role: "assistant",
      content: t.askThinking,
      procedure_id: state.procedureId,
      step_id: state.stepId,
      field_id: askField,
      id,
      pending: true,
    });
    api.forms
      .ask({
        form: fill.form,
        field: askedField,
        question: "",
        explanation: help ?? null,
        procedure_title: state.pdf?.title ?? state.mapping?.title ?? null,
        history: [],
      })
      .then((res) => (res.error || !res.answer ? Promise.reject(res.error) : res.answer))
      // Without the AI, fall back to the static explanation (#78) so the block is still useful.
      .then(
        (answer) => state.updateMessage(id, { content: answer, pending: false }),
        () => state.updateMessage(id, { content: help ? `${help}\n\n${t.askIntro}` : t.askIntro, pending: false }),
      );
  }, [askField]); // eslint-disable-line react-hooks/exhaustive-deps

  /** "?" block (#80): single-turn /forms/ask about one field, until the chat loop (#20) does it. */
  async function sendFieldQuestion(question: string) {
    const fill = state.fill!;
    const field = askedField!;
    const tag = { procedure_id: state.procedureId, step_id: state.stepId, field_id: field.field_id };
    const history = messages.filter((m) => !m.pending).map(({ role, content }) => ({ role, content }));
    state.addMessage({ role: "user", content: question, ...tag });
    setDraft("");
    setBusy(true);
    try {
      const res = await api.forms.ask({
        form: fill.form,
        field,
        question,
        explanation: fill.explanations[field.field_id] ?? null,
        procedure_title: state.pdf?.title ?? state.mapping?.title ?? null,
        history,
      });
      const text = res.error ? t.askUnavailable : res.answer;
      state.addMessage({ role: "assistant", content: res.redacted ? `${t.askRedacted}\n\n${text}` : text, ...tag });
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
      {askedField && (
        <div className="ask-block-head">
          <strong>❓ {t.askAbout(askedField.label || askedField.field_id)}</strong>
          <button className="icon" onClick={() => state.askAbout(null)} title={t.askClose} aria-label={t.askClose}>✕</button>
        </div>
      )}
      <div className={`messages${askedField ? " ask-block" : ""}`} ref={list} onScroll={onScroll}>
        {messages.map((m, i) => (
          <div key={i} className={`msg msg-${m.role}${m.pending ? " pending" : ""}`}>
            <Linkified text={m.content} />
            {(m as DemoMessage).demo && <DemoCards procedures={(m as DemoMessage).demo!} />}
            {m.goto && m.goto.length > 0 && (
              <div>
                <button className="goto" onClick={() => state.showFields(m.goto!)}>↗ {t.chatGoTo}</button>
              </div>
            )}
          </div>
        ))}
      </div>
      <small className="hint">{t.chatNoPersonalData}</small>
      <form onSubmit={(e) => { e.preventDefault(); send(); }}>
        <input value={draft} disabled={busy || messages.some((m) => m.pending)} onChange={(e) => setDraft(e.target.value)} placeholder={askedField ? t.askPlaceholder : t.chatPlaceholder} />
      </form>
    </div>
  );
}

// Official links in answers (forms, models, procedure pages) should open directly: clickable URLs,
// in a new tab. Trailing punctuation stays outside the link.
const URL_RE = /(https?:\/\/[^\s<>"]+[^\s<>".,;:!?)»])/g;

function Linkified({ text }: { text: string }) {
  const parts = text.split(URL_RE);
  return (
    <>
      {parts.map((part, i) =>
        i % 2 === 1 ? (
          <a key={i} href={part} target="_blank" rel="noopener noreferrer">{part}</a>
        ) : (
          part
        ),
      )}
    </>
  );
}
