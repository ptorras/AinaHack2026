// Field → vault key plan from the mapping agent (#21), for any form (#64). Value-free: it shows
// labels, key names and fill statuses only. The plan starts the fill session in the store (#71),
// whose statuses update live as the user answers. Consent and vault filling belong to #26.
import { useEffect, useState } from "react";
import { api } from "../../api/client";
import type { FillFieldStatus, FillPlan, FormField, FormRef } from "../../api/types";
import { t } from "../../i18n/ca";
import { fieldStatus, pendingFields, useWorkspace } from "../../state/workspace";

const STATUS_LABEL: Record<FillFieldStatus, string> = {
  autofill: t.mapReady,
  missing_value: t.mapNoValue,
  unmapped: t.mapNoValue,
  answered: t.fillAnswered,
  skipped: t.fillSkipped,
};
const STATUS_CLASS: Record<FillFieldStatus, string> = {
  autofill: "map-ready",
  missing_value: "map-missing",
  unmapped: "map-missing",
  answered: "map-answered",
  skipped: "map-skipped",
};

export function FieldMapping({
  form,
  fields,
  onPlan,
}: {
  form: FormRef;
  fields: FormField[];
  onPlan?: (plan: FillPlan) => void;
}) {
  const [plan, setPlan] = useState<FillPlan | null>(null);
  const [error, setError] = useState<string | null>(null);
  const startFill = useWorkspace((s) => s.startFill);
  const fill = useWorkspace((s) => s.fill);
  const askInChat = useWorkspace((s) => s.askInChat);

  useEffect(() => {
    let cancelled = false;
    setPlan(null);
    setError(null);
    if (!fields.length) return;
    api.forms
      .map(form, fields)
      .then((p) => {
        if (cancelled) return;
        setPlan(p);
        startFill(form, fields, p);
        onPlan?.(p);
      })
      .catch((e) => !cancelled && setError(String(e.message ?? e)));
    return () => {
      cancelled = true;
    };
  }, [form.ref, fields]); // onPlan is not a trigger: a new plan only for a new form or fields

  if (!fields.length) return <p className="hint">{t.mapNoFields}</p>;
  if (error) return <p className="error">{t.mapError}: {error}</p>;
  if (!plan) return <p className="hint">{t.mapRunning}</p>;

  const byField = new Map(plan.items.map((i) => [i.field_id, i]));
  const session = fill?.form.ref === form.ref ? fill : null;
  const statusOf = (id: string): FillFieldStatus =>
    session ? fieldStatus(session, id) : !byField.has(id) ? "unmapped" : plan.missing.includes(id) ? "missing_value" : "autofill";
  const answered = fields.filter((f) => statusOf(f.field_id) === "answered").length;
  const pending = session ? pendingFields(session).length : 0;
  return (
    <div className="field-mapping">
      <p>
        <strong>{t.mapSummary(fields.length, plan.items.length, plan.missing.length)}</strong>
        {answered > 0 && <> · <strong>{t.fillAnsweredCount(answered)}</strong></>}
        {pending > 0 && (
          <button className="ask-chat" onClick={() => askInChat()}>💬 {t.fillAskAll(pending)}</button>
        )}
        <br />
        <small className="hint">{t.mapPrivacy}</small>
      </p>
      <table>
        <thead>
          <tr>
            <th>{t.mapField}</th>
            <th>{t.mapKey}</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {fields.map((f) => {
            const item = byField.get(f.field_id);
            return (
              <tr key={f.field_id} className={item ? "mapped" : "unmapped"}>
                <td>
                  {f.label || f.field_id}
                  {f.context && <small className="hint"> · {f.context}</small>}
                </td>
                <td>
                  {item ? (
                    <code title={`${Math.round(item.confidence * 100)}%`}>{item.vault_key}</code>
                  ) : (
                    <span className="hint">{t.mapNoKey}</span>
                  )}
                </td>
                <td>
                  <span className={`map-status ${STATUS_CLASS[statusOf(f.field_id)]}`}>
                    {STATUS_LABEL[statusOf(f.field_id)]}
                  </span>
                  {session && ["missing_value", "unmapped", "skipped"].includes(statusOf(f.field_id)) && (
                    <button className="ask-chat small" title={t.fillAskOne} onClick={() => askInChat([f.field_id])}>
                      💬
                    </button>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

/** Workspace view for a server-inspected form (DOCX): the plan, full width. */
export function FormMappingView({
  title,
  form,
  fields,
  onClose,
}: {
  title: string;
  form: FormRef;
  fields: FormField[];
  onClose: () => void;
}) {
  return (
    <div className="pdf-viewer">
      <div className="pdf-toolbar">
        <strong className="pdf-title">{title}</strong>
        <span className="pdf-kind">{form.kind.toUpperCase()}</span>
        <span className="spacer" />
        <button onClick={onClose} aria-label={t.mapClose}>✕</button>
      </div>
      <FieldMapping form={form} fields={fields} />
    </div>
  );
}
