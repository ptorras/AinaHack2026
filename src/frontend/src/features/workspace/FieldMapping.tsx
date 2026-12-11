// Field → vault key plan from the mapping agent (#21), for any form (#64). Value-free: it shows
// labels and key names only. Consent and filling with real values belong to the fill dialog (#26).
import { useEffect, useState } from "react";
import { api } from "../../api/client";
import type { FillPlan, FormField, FormRef } from "../../api/types";
import { t } from "../../i18n/ca";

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
  const missing = new Set(plan.missing);
  return (
    <div className="field-mapping">
      <p>
        <strong>{t.mapSummary(fields.length, plan.items.length, plan.missing.length)}</strong>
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
                  {item && (
                    <span className={`map-status ${missing.has(f.field_id) ? "map-missing" : "map-ready"}`}>
                      {missing.has(f.field_id) ? t.mapNoValue : t.mapReady}
                    </span>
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
