// Secure answer card (#70, D7): the agent asks for fields the vault could not fill, and the user
// answers here, inside the chat. The values go to the fill store only (and from there into the
// form): never into a chat message, the history or a /chat request. Once submitted, the card shows
// counts, not values.
import { useState } from "react";
import type { FormField, MissingValueRequest } from "../../api/types";
import { t } from "../../i18n/ca";
import { fieldStatus, useWorkspace } from "../../state/workspace";

export function AnswerCard({ cardId, request }: { cardId: string; request: MissingValueRequest }) {
  const result = useWorkspace((s) => s.cards[cardId]);
  const fill = useWorkspace((s) => s.fill);
  const submitCard = useWorkspace((s) => s.submitCard);
  const [values, setValues] = useState<Record<string, string>>({});
  const [skip, setSkip] = useState<Set<string>>(new Set());

  if (result) {
    return (
      <div className="answer-card done">
        ✓ {t.fillCardDone(result.answered, result.skipped)}
      </div>
    );
  }
  if (!fill || fill.form.ref !== request.form.ref) {
    return <div className="answer-card done hint">{t.fillCardClosed}</div>;
  }

  // Fields answered meanwhile (e.g. typed into the form) need no input.
  const open = request.fields.filter((f) => fieldStatus(fill, f.field_id) !== "answered");
  const ready = open.every((f) => skip.has(f.field_id) || values[f.field_id]);

  function submit(e: React.FormEvent) {
    e.preventDefault();
    const given = Object.fromEntries(
      open.filter((f) => !skip.has(f.field_id) && values[f.field_id]).map((f) => [f.field_id, values[f.field_id]]),
    );
    submitCard(cardId, given, open.filter((f) => skip.has(f.field_id)).map((f) => f.field_id));
    setValues({}); // drop the values from this component as soon as they are handed over
  }

  return (
    <form className="answer-card" onSubmit={submit} autoComplete="off">
      {request.fields.map((f) => {
        const done = !open.includes(f);
        const skipped = skip.has(f.field_id);
        return (
          <div key={f.field_id} className="answer-row">
            <label htmlFor={`${cardId}-${f.field_id}`}>
              {f.label || f.field_id}
              {f.context && <small className="hint"> · {f.context}</small>}
            </label>
            {done ? (
              <span className="map-status map-answered">{t.fillAnswered}</span>
            ) : (
              <div className="answer-input">
                <FieldInput
                  id={`${cardId}-${f.field_id}`}
                  field={f}
                  value={values[f.field_id] ?? ""}
                  disabled={skipped}
                  onChange={(v) => setValues((s) => ({ ...s, [f.field_id]: v }))}
                />
                <label className="answer-skip">
                  <input
                    type="checkbox"
                    checked={skipped}
                    onChange={() =>
                      setSkip((s) => {
                        const n = new Set(s);
                        if (n.has(f.field_id)) n.delete(f.field_id);
                        else n.add(f.field_id);
                        return n;
                      })
                    }
                  />
                  {t.fillSkip}
                </label>
              </div>
            )}
          </div>
        );
      })}
      <div className="answer-actions">
        <small className="hint">{t.fillCardPrivacy}</small>
        <button type="submit" disabled={!open.length || !ready}>{t.fillCardSubmit}</button>
      </div>
    </form>
  );
}

function FieldInput({
  id,
  field,
  value,
  disabled,
  onChange,
}: {
  id: string;
  field: FormField;
  value: string;
  disabled: boolean;
  onChange: (v: string) => void;
}) {
  const options = field.options ?? [];
  if ((field.field_type === "select" || field.field_type === "radio") && options.length) {
    return (
      <select id={id} value={value} disabled={disabled} onChange={(e) => onChange(e.target.value)}>
        <option value="">{t.fillChoose}</option>
        {options.map((o) => (
          <option key={o} value={o}>{o}</option>
        ))}
      </select>
    );
  }
  if (field.field_type === "checkbox") {
    return (
      <select id={id} value={value} disabled={disabled} onChange={(e) => onChange(e.target.value)}>
        <option value="">{t.fillChoose}</option>
        <option value="true">{t.fillYes}</option>
        <option value="false">{t.fillNo}</option>
      </select>
    );
  }
  if (field.field_type === "file") return <span className="hint">{t.fillFileUnsupported}</span>;
  return (
    <input
      id={id}
      type={field.field_type === "date" ? "date" : field.field_type === "number" ? "number" : "text"}
      value={value}
      disabled={disabled}
      onChange={(e) => onChange(e.target.value)}
    />
  );
}
