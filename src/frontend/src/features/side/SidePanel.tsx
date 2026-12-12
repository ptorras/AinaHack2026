// The one side panel (#126): the chat, or the open form's fields, never both. Both views stay
// mounted on a sliding track, so the chat keeps its scroll and the fields their drafts when the
// user switches. With no form open it is just the chat.
import { t } from "../../i18n/ca";
import { requiredLeft, useWorkspace } from "../../state/workspace";
import { ChatPanel } from "../chat/ChatPanel";
import { FillPanel } from "../fill/FillPanel";

export function SidePanel() {
  const view = useWorkspace((s) => s.sideView);
  const setView = useWorkspace((s) => s.setSideView);
  const load = useWorkspace((s) => s.fillLoad);
  const fill = useWorkspace((s) => s.fill);
  const hasForm = Boolean(fill || load);
  const shown = hasForm ? view : "chat";
  const left = fill ? requiredLeft(fill).length : null;

  return (
    <div className="side">
      {hasForm && (
        <div className="side-switch" role="tablist" aria-label={load?.title}>
          <button role="tab" aria-selected={shown === "chat"} onClick={() => setView("chat")}>
            {t.sideChat}
          </button>
          <button role="tab" aria-selected={shown === "fields"} onClick={() => setView("fields")}>
            {t.sideFields}
            {left ? <span className="side-badge">{left}</span> : left === 0 ? " ✓" : null}
          </button>
        </div>
      )}
      <div className={`side-track${shown === "fields" ? " at-fields" : ""}`}>
        <section className="side-view" inert={shown !== "chat"} aria-hidden={shown !== "chat"}>
          <ChatPanel />
        </section>
        <section className="side-view side-fields" inert={shown !== "fields"} aria-hidden={shown !== "fields"}>
          {hasForm && <FillPanel />}
        </section>
      </div>
    </div>
  );
}
