// "Parla amb l'Agent" (issue: chat panel). Sends the workspace context with every message and
// applies returned UI actions to the shared store (D10).
import { useEffect, useRef, useState } from "react";
import { api } from "../../api/client";
import { t } from "../../i18n/ca";
import { useSessions } from "../../state/sessions";
import {
  fieldThreadKey,
  sectionProgress,
  threadKey,
  threadMessages,
  threadScope,
  useWorkspace,
  type FillSection,
} from "../../state/workspace";
import { DemoCards } from "../demo/DemoCards";
import { demoAnswer, demoQuestion, type DemoMessage } from "../demo/demoAnswer";
import { speak, stopPlayback, usePlayback, useRecorder } from "./speech";

export function ChatPanel() {
  const state = useWorkspace();
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  // While a reply streams into this session, the tràmit tabs wait (#142).
  useEffect(() => {
    useSessions.getState().setChatBusy(busy);
    return () => useSessions.getState().setChatBusy(false);
  }, [busy]);
  const askField = state.askField;
  const preparing = state.guiding !== null && state.guiding === (state.fill?.form.ref ?? state.fillLoad?.ref);
  const askedField = askField ? state.fill?.fields.find((f) => f.field_id === askField) : undefined;
  // Scoped threads (#20): the main chat shows, and sends, only the open thread. In a "?" block
  // (#80) only that field's turns are shown.
  const thread = threadKey(state);
  const scope = threadScope(thread);
  const messages = askField ? state.messages.filter((m) => m.field_id === askField) : threadMessages(state);
  const list = useRef<HTMLDivElement>(null);
  const atBottom = useRef(true); // was the user at the bottom before the latest render?

  // Speech (#32): which sides the backend has on. A question asked by voice is answered aloud;
  // the transcript lands in the input first, so the user sees what was understood.
  const [speechOn, setSpeechOn] = useState({ stt: false, tts: false });
  useEffect(() => {
    api.speech.status().then(setSpeechOn, () => undefined);
  }, []);
  const voiceDraft = useRef(false);
  const [micError, setMicError] = useState<string | null>(null);
  const recorder = useRecorder(
    (text) => {
      setMicError(null);
      voiceDraft.current = true;
      setDraft((d) => (d.trim() ? `${d.trim()} ${text}` : text));
      document.getElementById("chat-input")?.focus();
    },
    setMicError,
  );

  // Follow new messages, unless the user scrolled up to read older ones.
  useEffect(() => {
    if (atBottom.current) list.current?.scrollTo({ top: list.current.scrollHeight });
  }, [messages.length, messages.at(-1)?.content]);

  function onScroll() {
    const el = list.current!;
    atBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40;
  }

  async function send() {
    const content = draft.trim();
    if (!content) return;
    const spoken = voiceDraft.current && speechOn.tts;
    voiceDraft.current = false;
    if (askField && askedField && state.fill) return sendFieldQuestion(content, spoken);
    setDraft("");
    setBusy(true);
    try {
      await ask(content, true, spoken);
    } finally {
      setBusy(false);
    }
  }

  /**
   * One /chat turn in the thread open now. If the agent moves the user to another thread
   * (leave_scope, #20), the same question is asked again there, once, so they need not retype it.
   */
  async function ask(content: string, mayReroute: boolean, spoken = false) {
    const s = useWorkspace.getState(); // fresh: a previous turn's actions may have moved the user
    const tag = { procedure_id: s.procedureId, step_id: s.stepId, thread: threadKey(s) };
    // The procedures listed under earlier replies go back too, so "obre el primer" resolves (#110).
    const history = threadMessages(s).map(({ role, content, procedures }) => ({ role, content, procedures }));
    s.addMessage({ role: "user", content, ...tag });
    // The reply is one message updated in place (#112): what the agent is doing while it works,
    // then the answer as it streams in. Tagged with the thread at send time: the reply belongs
    // here even if its actions move the user.
    const id = `turn-${Date.now()}-${Math.random().toString(36).slice(2)}`;
    s.addMessage({ role: "assistant", content: t.chatThinking, ...tag, id, pending: true });
    let text = "";
    const working = (label: string) => {
      text = "";
      s.updateMessage(id, { content: label, pending: true, streaming: false });
    };
    try {
      const res = await api.chatStream({ message: content, context: s.context(), history }, (e) => {
        if (e.type === "thinking" || e.type === "reset") working(t.chatThinking);
        else if (e.type === "tool") working(e.name.startsWith("ui_") ? t.chatToolUi : (t.chatTool[e.name] ?? t.chatThinking));
        else if (e.type === "delta") {
          text += e.text;
          if (text.trim()) s.updateMessage(id, { content: text.trimStart(), pending: false, streaming: true });
        }
      });
      s.updateMessage(id, { ...res.message, ...tag, pending: false, streaming: false });
      s.applyActions(res.ui_actions);
      // Found procedures go to the main window as cards (#131); the reply only points there.
      // The finder runs in discovery only, so no procedure is open to cover them.
      if (res.message.procedures?.length && !res.ui_actions.some((a) => a.type === "select_procedure")) {
        s.setFound(res.message.procedures);
        s.setTab("workspace");
      }
      const rerouted = mayReroute && res.ui_actions.some((a) => a.type === "leave_scope");
      if (spoken && !rerouted && res.message.content.trim()) void speak(id, res.message.content);
      if (rerouted) await ask(content, false, spoken);
    } catch (e) {
      s.updateMessage(id, { content: `⚠️ ${String(e)}`, pending: false, streaming: false });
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
      thread: fieldThreadKey(state, askField),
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
  async function sendFieldQuestion(question: string, spoken = false) {
    const fill = state.fill!;
    const field = askedField!;
    const tag = { procedure_id: state.procedureId, step_id: state.stepId, field_id: field.field_id, thread: fieldThreadKey(state, field.field_id) };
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
      const id = `ask-${Date.now()}`;
      state.addMessage({ role: "assistant", content: res.redacted ? `${t.askRedacted}\n\n${text}` : text, ...tag, id });
      if (spoken) void speak(id, text);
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
        {!askedField && <small className="chat-scope">{t.threadLabel[scope]}</small>}
        <button className="demo-trigger" onClick={demo} title="Resposta de prova (temporal)">
          🧪 Demo
        </button>
      </div>
      {askedField && (
        <div className="ask-block-head">
          <button
            className="link"
            onClick={() => {
              state.askAbout(null);
              state.setSideView("fields");
            }}
          >
            {t.backToFields}
          </button>
          <strong>❓ {t.askAbout(askedField.label || askedField.field_id)}</strong>
          <button className="icon" onClick={() => state.askAbout(null)} title={t.askClose} aria-label={t.askClose}>✕</button>
        </div>
      )}
      <div className={`messages${askedField ? " ask-block" : ""}`} ref={list} onScroll={onScroll}>
        {!askedField && messages.length === 0 && <div className="msg msg-assistant">{t.threadGreeting[scope]}</div>}
        {messages.map((m, i) => (
          <div key={m.id ?? i} className={`msg msg-${m.role}${m.pending ? " pending" : ""}${m.streaming ? " streaming" : ""}`}>
            {m.pending ? <span className="typing-dots">{m.content.replace(/…$/, "")}</span> : <Linkified text={m.content} />}
            {speechOn.tts && m.role === "assistant" && !m.pending && !m.streaming && m.content.trim() && (
              <SpeakButton id={m.id ?? `${thread}-${i}`} text={m.content} />
            )}
            {(m as DemoMessage).demo && <DemoCards procedures={(m as DemoMessage).demo!} />}
            {m.gotoGroups && m.gotoGroups.length > 0 && <SectionCards sections={m.gotoGroups} />}
            {m.goto && m.goto.length > 0 && (
              <div>
                <button className="goto" onClick={() => state.showFields(m.goto!)}>↗ {t.chatGoTo}</button>
              </div>
            )}
          </div>
        ))}
        {preparing && !askedField && (
          <div className="msg msg-assistant pending">
            <span className="typing-dots">{t.fillPreparing}</span>
          </div>
        )}
      </div>
      {micError ? <small className="hint mic-error">⚠️ {micError}</small> : <small className="hint">{t.chatNoPersonalData}</small>}
      <form className="chat-form" onSubmit={(e) => { e.preventDefault(); send(); }}>
        <input
          id="chat-input"
          value={draft}
          disabled={busy || messages.some((m) => m.pending) || recorder.state !== "idle"}
          onChange={(e) => {
            setDraft(e.target.value);
            if (!e.target.value.trim()) voiceDraft.current = false;
          }}
          placeholder={recorder.state === "transcribing" ? t.micTranscribing : askedField ? t.askPlaceholder : t.chatPlaceholder}
        />
        {speechOn.stt && recorder.supported && (
          <button
            type="button"
            className={`mic ${recorder.state}`}
            onClick={() => { setMicError(null); recorder.toggle(); }}
            disabled={busy || recorder.state === "transcribing"}
            title={recorder.state === "recording" ? t.micStop : t.micStart}
            aria-label={recorder.state === "recording" ? t.micStop : t.micStart}
            aria-pressed={recorder.state === "recording"}
          >
            {recorder.state === "recording" ? "⏹" : recorder.state === "transcribing" ? "…" : "🎤"}
          </button>
        )}
      </form>
    </div>
  );
}

/** 🔊 on a reply (#32): read it aloud, or stop it. */
function SpeakButton({ id, text }: { id: string; text: string }) {
  const playback = usePlayback(id);
  const label = playback === "idle" ? t.speakReply : t.speakStop;
  return (
    <button
      type="button"
      className={`speak ${playback}`}
      onClick={() => (playback === "idle" ? void speak(id, text) : stopPlayback())}
      title={label}
      aria-label={label}
    >
      {playback === "idle" ? "🔊" : playback === "loading" ? "…" : "⏹"}
    </button>
  );
}

/** The fill overview (#69, #126): one card per block of fields, each with why the form asks it and
 * a button that opens it in the fields view. Progress is live; optional fields go in one line. */
function SectionCards({ sections }: { sections: FillSection[] }) {
  const fill = useWorkspace((s) => s.fill);
  const showFields = useWorkspace((s) => s.showFields);
  // Checkbox labels can be whole paragraphs: a few words are enough to recognise the field.
  const short = (l: string) => (l.length > 40 ? `${l.slice(0, 38).trimEnd()}…` : l);
  const labels = new Map(fill?.fields.map((f) => [f.field_id, short(f.label || f.field_id)]));
  const optional = (fill?.optional ?? []).map((id) => labels.get(id) ?? id);
  return (
    <div className="section-cards">
      {sections.map((sec) => {
        const p = fill ? sectionProgress(fill, sec.ids) : { done: 0, total: sec.ids.length };
        const done = p.done === p.total;
        return (
          <div key={sec.title} className={`section-card${done ? " done" : ""}`}>
            <div className="section-card-text">
              <strong>{done ? "✓ " : ""}{sec.title}</strong>
              <small className="hint"> · {p.done}/{p.total}</small>
              {sec.why && <small className="section-card-why">{sec.why}</small>}
            </div>
            <button className={done ? "" : "primary"} onClick={() => showFields(sec.ids)}>
              {done ? t.sectionReview : t.sectionFill}
            </button>
          </div>
        );
      })}
      {optional.length > 0 && <small className="hint">{t.overviewOptional(optional)}</small>}
    </div>
  );
}

// Official links in answers (forms, models, procedure pages) should open directly: clickable URLs,
// in a new tab. Trailing punctuation stays outside the link. **Bold** is shown as bold, since the
// model sometimes writes markdown despite the prompt (#110).
const URL_RE = /(https?:\/\/[^\s<>"]+[^\s<>".,;:!?)»])/g;
const BOLD_RE = /\*\*([^*\n]+)\*\*/g;

function Linkified({ text }: { text: string }) {
  const parts = text.split(URL_RE);
  return (
    <>
      {parts.map((part, i) =>
        i % 2 === 1 ? (
          <a key={i} href={part} target="_blank" rel="noopener noreferrer">{part}</a>
        ) : (
          part.split(BOLD_RE).map((piece, j) => (j % 2 === 1 ? <strong key={`${i}-${j}`}>{piece}</strong> : piece))
        ),
      )}
    </>
  );
}
