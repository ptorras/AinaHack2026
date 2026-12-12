// Fill panel (#76 design, #79): the form's fields as a list of "your data", beside the form.
// Each row: what the field asks (plain language, #78), where the value comes from (a vault key,
// masked and revealable, or "dada nova"), and an inline input for what is missing. Clicking a row
// takes you to the field in the PDF (#77). Answers stay in the browser: the agent only ever sees
// statuses (D7).
import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../../api/client";
import type { FillFieldStatus, FormField, FormRef, VaultKeyMeta } from "../../api/types";
import { t } from "../../i18n/ca";
import { fieldStatus, fillContext, pendingFields, useWorkspace } from "../../state/workspace";
import type { PdfForm } from "../../../../shared/pdf-fill/pdf-fill";
import { RevealCell } from "../vault/EntryTable";
import { DataGroup, DataRow } from "./DataRow";
import { FieldInput } from "./FieldInput";

// In-flight requests by key: the same request made twice while pending is sent once.
const inflight = new Map<string, Promise<unknown>>();
function shared<T>(key: string, make: () => Promise<T>): Promise<T> {
  let p = inflight.get(key) as Promise<T> | undefined;
  if (!p) {
    p = make().finally(() => setTimeout(() => inflight.delete(key), 1000));
    inflight.set(key, p);
  }
  return p;
}

const STATUS_LABEL: Record<FillFieldStatus, string> = {
  autofill: t.fillFromVault,
  missing_value: t.fillToFill,
  unmapped: t.fillToFill,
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

export function FillPanel({
  title,
  form,
  fields,
  pdfForm,
}: {
  title: string;
  form: FormRef;
  fields: FormField[];
  pdfForm?: PdfForm | null;
}) {
  const fill = useWorkspace((s) => s.fill);
  const startFill = useWorkspace((s) => s.startFill);
  const setExplanations = useWorkspace((s) => s.setExplanations);
  const activeField = useWorkspace((s) => s.activeField);
  const highlighted = useWorkspace((s) => s.highlighted);
  const [error, setError] = useState<string | null>(null);
  const [explaining, setExplaining] = useState(false);
  const [onlyPending, setOnlyPending] = useState(true);
  const [keys, setKeys] = useState<Map<string, VaultKeyMeta> | null>(null);
  const rows = useRef(new Map<string, HTMLDivElement>());

  const session = fill?.form.ref === form.ref ? fill : null;

  // Map the fields to vault keys (#21) and ask for plain-language help (#78) at the same time:
  // the explanations don't depend on the plan. Requests are shared while in flight, so React's
  // dev double-mount (StrictMode) or a quick re-render doesn't send each LLM call twice.
  useEffect(() => {
    let cancelled = false;
    setError(null);
    if (!fields.length) return;
    const key = `${form.ref}|${fields.length}`;
    const plan = shared(`map|${key}`, () => api.forms.map(form, fields));
    const help = shared(`explain|${key}`, () => api.forms.explain({ form, fields, procedure_title: title }));
    plan
      .then((p) => {
        if (cancelled) return;
        startFill(form, fields, p);
        guide();
        // Explanations may have arrived first: apply them once the session exists.
        setExplaining(true);
        return help.then(({ explanations }) => !cancelled && setExplanations(explanations));
      })
      .catch((e) => !cancelled && setError(String(e.message ?? e)))
      .finally(() => !cancelled && setExplaining(false));
    return () => {
      cancelled = true;
    };
  }, [form.ref, fields]); // eslint-disable-line react-hooks/exhaustive-deps

  // The chat's opening guide to the blanks (#69), once per form. Value-free: statuses only.
  function guide() {
    const s = useWorkspace.getState();
    if (!s.fill || s.fill.form.ref !== form.ref || s.fill.guided) return;
    shared(`overview|${form.ref}|${fields.length}`, () =>
      api.forms.overview({ fill: fillContext(s.fill!), procedure_title: title }),
    ).then((ov) => useWorkspace.getState().guideFill(form.ref, ov), () => {}); // the panel works without it
  }

  // Key metadata, to reveal vault values on autofill rows (fails quietly while the vault is locked).
  useEffect(() => {
    api.vault.keys().then((ks) => setKeys(new Map(ks.map((k) => [k.key, k]))), () => setKeys(null));
  }, [session?.plan]);

  // Follow the selection (a click here, a focus in the PDF, or the agent's "Ves al camp").
  useEffect(() => {
    if (activeField) rows.current.get(activeField)?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [activeField]);

  const groups = useMemo(() => {
    if (!session) return [];
    const show = onlyPending ? new Set(pendingFields(session).map((f) => f.field_id)) : null;
    const byGroup = new Map<string, FormField[]>();
    for (const f of fields) {
      // Keep answered fields visible in "per omplir" so the user sees what they just did.
      if (show && !show.has(f.field_id) && fieldStatus(session, f.field_id) !== "answered") continue;
      const page = pdfForm?.pageOf(f.field_id);
      const g = page ? t.fillPage(page) : f.context.split(" · ")[0] || t.fillFields;
      byGroup.set(g, [...(byGroup.get(g) ?? []), f]);
    }
    return [...byGroup.entries()];
  }, [session, fields, onlyPending, pdfForm]);

  if (!fields.length) return <p className="hint">{t.mapNoFields}</p>;
  if (error) return <p className="error">{t.mapError}: {error}</p>;
  if (!session) return <p className="hint">{t.mapRunning}</p>;

  const counts = { vault: 0, todo: 0, answered: 0 };
  for (const f of fields) {
    const st = fieldStatus(session, f.field_id);
    if (st === "autofill") counts.vault++;
    else if (st === "answered") counts.answered++;
    else counts.todo++;
  }

  return (
    <div className="fill-panel">
      <div className="fill-panel-head">
        <div className="fill-counts">
          <span className="map-status map-ready">{t.fillFromVault} {counts.vault}</span>
          <span className="map-status map-missing">{t.fillToFill} {counts.todo}</span>
          <span className="map-status map-answered">{t.fillAnswered} {counts.answered}</span>
        </div>
        <div className="fill-filter" role="tablist">
          <button role="tab" aria-selected={onlyPending} onClick={() => setOnlyPending(true)}>
            {t.fillOnlyPending}
          </button>
          <button role="tab" aria-selected={!onlyPending} onClick={() => setOnlyPending(false)}>
            {t.fillAll(fields.length)}
          </button>
        </div>
        <small className="hint">{explaining ? t.fillExplaining : t.mapPrivacy}</small>
      </div>
      {groups.length === 0 && <p className="hint">{t.fillNothingPending}</p>}
      {groups.map(([group, gFields]) => (
        <DataGroup key={group} title={group} count={gFields.length}>
          {gFields.map((f) => (
            <FieldRow
              key={f.field_id}
              field={f}
              pdfForm={pdfForm ?? null}
              keyMeta={keys}
              active={activeField === f.field_id}
              highlighted={highlighted.includes(f.field_id)}
              rowRef={(el) => (el ? rows.current.set(f.field_id, el) : rows.current.delete(f.field_id))}
            />
          ))}
        </DataGroup>
      ))}
    </div>
  );
}

function FieldRow({
  field,
  pdfForm,
  keyMeta,
  active,
  highlighted,
  rowRef,
}: {
  field: FormField;
  pdfForm: PdfForm | null;
  keyMeta: Map<string, VaultKeyMeta> | null;
  active: boolean;
  highlighted: boolean;
  rowRef: (el: HTMLDivElement | null) => void;
}) {
  const fill = useWorkspace((s) => s.fill)!;
  const { setAnswer, setSkipped, setActiveField, askAbout } = useWorkspace.getState();
  const asking = useWorkspace((s) => s.askField === field.field_id);
  const id = field.field_id;
  const status = fieldStatus(fill, id);
  const vaultKey = fill.plan.items.find((i) => i.field_id === id)?.vault_key ?? null;
  const stored = fill.answers[id] ?? fill.typed[id] ?? "";
  const [draft, setDraft] = useState(stored);
  useEffect(() => setDraft(stored), [stored]); // e.g. the user typed into the PDF meanwhile

  const go = (focus: boolean) => {
    setActiveField(id);
    pdfForm?.focusField(id, { focus });
  };
  const meta = vaultKeyFor(vaultKey, keyMeta);

  return (
    <DataRow
      rowRef={rowRef}
      active={active}
      highlighted={highlighted && status !== "answered"}
      onSelect={() => go(true)}
      title={field.label || id}
      subtitle={fill.explanations[id]}
      meta={
        vaultKey ? (
          <code>{vaultKey}</code>
        ) : (
          <span>{t.fillNewData}</span>
        )
      }
      badges={
        <>
          <span className={`map-status ${STATUS_CLASS[status]}`}>{STATUS_LABEL[status]}</span>
          {fill.optional.includes(id) && (status === "missing_value" || status === "unmapped") && (
            <span className="map-status map-skipped">{t.fillMaybeOptional}</span>
          )}
        </>
      }
      actions={
        <>
          {pdfForm && (
            <button className="icon" title={t.fillGoTo} aria-label={t.fillGoTo} onClick={() => go(true)}>
              ↗
            </button>
          )}
          <button
            className={`icon ask${asking ? " on" : ""}`}
            title={t.askButton}
            aria-label={t.askButton}
            onClick={() => askAbout(asking ? null : id)}
          >
            ?
          </button>
        </>
      }
    >
      {status === "autofill" ? (
        meta ? (
          <RevealCell id={meta.id} onLocked={() => undefined} />
        ) : (
          <span className="hint">{t.fillVaultLocked}</span>
        )
      ) : (
        <div className="answer-input">
          <FieldInput
            id={`fill-${id}`}
            field={field}
            value={draft}
            disabled={status === "skipped"}
            onChange={setDraft}
            onCommit={(v) => v !== stored && setAnswer(id, v)}
            onFocus={() => go(false)}
          />
          <label className="answer-skip">
            <input type="checkbox" checked={status === "skipped"} onChange={(e) => setSkipped(id, e.target.checked)} />
            {t.fillSkip}
          </label>
          {fill.typed[id] && !fill.answers[id] && <small className="hint">{t.fillTypedInForm}</small>}
        </div>
      )}
    </DataRow>
  );
}

function vaultKeyFor(key: string | null, metas: Map<string, VaultKeyMeta> | null) {
  if (!key || !metas) return null;
  const m = metas.get(key);
  return m && m.has_value ? m : null;
}
