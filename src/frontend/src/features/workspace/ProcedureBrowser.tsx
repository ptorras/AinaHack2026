// Left side of the workspace with no procedure open. The chat is the way in (#149): until its
// finder returns procedures, this only points at it; then the found procedures fill it as cards (#131).
import { useRef } from "react";
import type { FoundProcedure } from "../../api/types";
import { t } from "../../i18n/ca";
import { useWorkspace } from "../../state/workspace";
import { TermBadge } from "./TermBadge";

export function ProcedureBrowser() {
  const selectProcedure = useWorkspace((s) => s.selectProcedure);
  const found = useWorkspace((s) => s.found);

  return (
    <div className="browser">
      {found ? <FoundCards procedures={found} onOpen={selectProcedure} /> : <ChatPointer />}
      <OpenLocalPdf />
    </div>
  );
}

/** A form the user already has on disk: opens it in the viewer, without a procedure. */
function OpenLocalPdf() {
  const openPdf = useWorkspace((s) => s.openPdf);
  const picker = useRef<HTMLInputElement>(null);
  return (
    <p className="open-local">
      <button className="link" onClick={() => picker.current?.click()}>{t.pdfOpenLocal}</button>
      <input
        ref={picker}
        type="file"
        accept="application/pdf,.pdf"
        hidden
        onChange={(e) => {
          const file = e.target.files?.[0];
          if (file) openPdf({ title: file.name, file });
          e.target.value = "";
        }}
      />
    </p>
  );
}

function focusChat() {
  document.getElementById("chat-input")?.focus();
}

/** Landing: tells the user to describe what they need in the chat, with an arrow towards it. */
function ChatPointer() {
  return (
    <section className="landing">
      <div className="landing-text">
        <h2>{t.landingTitle}</h2>
        <p>{t.landingBody}</p>
        <ul className="landing-examples">
          {t.landingExamples.map((e) => <li key={e}>«{e}»</li>)}
        </ul>
        <button className="primary" onClick={focusChat}>{t.landingStart}</button>
      </div>
      <span className="landing-arrow" aria-hidden="true">→</span>
    </section>
  );
}

/** One card per procedure the assistant found, numbered as the chat refers to them (#121). */
function FoundCards({ procedures, onOpen }: { procedures: FoundProcedure[]; onOpen: (id: string) => void }) {
  return (
    <section className="found">
      <h3>{t.foundTitle}</h3>
      <ol className="found-cards">
        {procedures.map((p) => (
          <li key={p.id} className={`found-card${p.in_term ? "" : " out-of-term"}`}>
            <strong>{p.title}</strong>
            <TermBadge term={p} />
            {p.organism && <small>{p.organism}</small>}
            {p.reason && <p>{p.reason}</p>}
            <div className="found-actions">
              {/* Out of term (#139): it can still be read, so the button opens it to consult. */}
              <button
                className={p.in_term ? "primary" : undefined}
                onClick={() => onOpen(p.id)}
                aria-label={t.foundOpenNamed(p.title)}
              >
                {p.in_term ? t.foundOpen : t.termConsult}
              </button>
              {p.url && (
                <a href={p.url} target="_blank" rel="noopener noreferrer">{t.foundOfficial} ↗</a>
              )}
            </div>
          </li>
        ))}
      </ol>
    </section>
  );
}
