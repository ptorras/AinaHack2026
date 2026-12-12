// The strip over the open form that drives the fill (#166), in two steps:
// 1. Vault: as soon as the plan is known, "N dades del teu dipòsit encaixen" with the password box
//    (locked vault) or one button (unlocked). Unlocking, or the click, is the consent (#26): every
//    vault field fills at once, and the user can empty any of them afterwards ("Buida" in the panel).
// 2. Guide: the fields still to fill are outlined in the form (markFields, kept by useFillSync), and
//    "Següent camp" takes the cursor to each in turn, with its plain-language help (#78).
// Values never pass through here: they go from the vault to the form (useVaultFill).
import { t } from "../../i18n/ca";
import { todoFields, useWorkspace, vaultPending } from "../../state/workspace";
import { UnlockScreen } from "../vault/UnlockScreen";
import { useVaultFill } from "./useVaultFill";

export function VaultPrompt({ onUndo }: { onUndo?: () => void }) {
  const session = useWorkspace((s) => s.fill);
  const pdfForm = useWorkspace((s) => s.pdfForm);
  const activeField = useWorkspace((s) => s.activeField);
  const { lock, setLock, busy, error, result, fill } = useVaultFill();
  if (!session || !pdfForm) return null;

  const pending = vaultPending(session);
  const { dismissVault, setActiveField, setSkipped, setSideView } = useWorkspace.getState();

  if (pending.length && !session.vaultDismissed) {
    return (
      <div className="vault-prompt">
        <span className="vault-prompt-icon" aria-hidden>🔐</span>
        <div className="vault-prompt-text">
          <strong>{t.vaultPromptIntro(pending.length)}</strong>
          {lock !== "unlocked" && <small className="hint">{t.vaultPromptUnlock}</small>}
          {error && <small className="error">{error}</small>}
        </div>
        {lock === "locked" ? (
          <UnlockScreen
            compact
            initialised
            onUnlocked={() => {
              setLock("unlocked");
              void fill(pending);
            }}
          />
        ) : (
          <button className="primary" disabled={busy || lock === "unknown"} onClick={() => void fill(pending)}>
            {busy ? t.fillConsentBusy : t.vaultPromptFill(pending.length)}
          </button>
        )}
        <button className="link" onClick={() => dismissVault(true)}>{t.vaultPromptLater}</button>
      </div>
    );
  }

  const todo = todoFields(session);
  const current = activeField && todo.includes(activeField) ? activeField : null;
  const go = (id: string) => {
    setSideView("fields"); // the row with the field's help, even if the chat was showing
    setActiveField(id);
    void pdfForm.focusField(id, { focus: true });
  };
  const next = () => {
    const i = current ? todo.indexOf(current) : -1;
    go(todo[(i + 1) % todo.length]);
  };
  const skip = () => {
    if (!current) return;
    const rest = todo.filter((id) => id !== current);
    const after = rest[todo.indexOf(current) % Math.max(rest.length, 1)];
    setSkipped(current, true);
    if (after) go(after);
  };
  const field = current ? session.fields.find((f) => f.field_id === current) : null;
  const filledNote = result && session.filled.length ? result : null; // an undo hides it

  return (
    <div className={`vault-prompt guide${todo.length ? "" : " done"}`}>
      <div className="vault-prompt-text">
        {filledNote && (
          <small className="fill-done">
            {t.vaultPromptFilled(filledNote.filled)}
            {filledNote.failed > 0 && ` ${t.fillConsentFailed(filledNote.failed)}`}
            {onUndo && <> <button className="link" onClick={onUndo}>{t.pdfUndo}</button></>}
          </small>
        )}
        {todo.length ? (
          field ? (
            <span>
              <strong>{t.guideNow} {field.label || field.field_id}</strong>
              {session.explanations[field.field_id] && <small className="hint"> · {session.explanations[field.field_id]}</small>}
            </span>
          ) : (
            <strong>{t.guideLeft(todo.length)}</strong>
          )
        ) : (
          <strong>{t.guideDone}</strong>
        )}
        {pending.length > 0 && (
          <button className="link" onClick={() => dismissVault(false)}>{t.vaultPromptAgain(pending.length)}</button>
        )}
      </div>
      {todo.length > 0 && (
        <>
          {current && <small className="hint">{todo.indexOf(current) + 1}/{todo.length}</small>}
          {current && <button onClick={skip}>{t.guideSkip}</button>}
          <button className="primary" onClick={next}>{current ? t.guideNext : t.guideStart}</button>
        </>
      )}
    </div>
  );
}
