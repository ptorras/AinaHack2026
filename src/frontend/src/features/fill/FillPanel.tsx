// Fields view of the side panel (#76 design, #79, #126, #166): the open form's fields as a list of
// "your data", grouped by the overview's sections (#69), or by page / part of the form. Each row:
// what the field asks (plain language, #78), where the value comes from (the vault entry it uses,
// or "dada nova"), and an inline input for what is missing. Clicking a row takes you to the field
// in the form (#77). In each group the fields left come first; those the vault filled fold away.
// The vault fill itself runs from the prompt over the form (VaultPrompt, #166): values go from the
// vault straight into the form, never through the store. The agent only ever sees statuses (D7).
import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../../api/client";
import type { FillFieldStatus, FormField, VaultKeyMeta } from "../../api/types";
import { t } from "../../i18n/ca";
import { fieldStatus, sectionProgress, useWorkspace, vaultPending, type FillSession } from "../../state/workspace";
import type { PdfForm } from "../../../../shared/pdf-fill/pdf-fill";
import { DataGroup, DataRow } from "./DataRow";
import { filterLabel, templateParts } from "./template";
import { FieldInput } from "./FieldInput";
import { SaveBar, SaveFieldCheck } from "./SaveToVault";

const STATUS_LABEL: Record<FillFieldStatus, string> = {
  autofill: t.fillFromVault,
  missing_value: t.fillToFill,
  unmapped: t.fillToFill,
  answered: t.fillAnswered,
  skipped: t.fillSkipped,
  withheld: t.fillWithheld,
};
const STATUS_CLASS: Record<FillFieldStatus, string> = {
  autofill: "map-ready",
  missing_value: "map-missing",
  unmapped: "map-missing",
  answered: "map-answered",
  skipped: "map-skipped",
  withheld: "map-skipped",
};

interface Group { title: string; why?: string; fields: FormField[] }

/** A vault field already written into the form, and not changed by the user since. */
const isFilled = (s: FillSession, id: string) => s.filled.includes(id) && fieldStatus(s, id) !== "answered";

export function FillPanel() {
  const session = useWorkspace((s) => s.fill);
  const load = useWorkspace((s) => s.fillLoad);
  const pdfForm = useWorkspace((s) => s.pdfForm);
  const activeField = useWorkspace((s) => s.activeField);
  const highlighted = useWorkspace((s) => s.highlighted);
  const [keys, setKeys] = useState<Map<string, VaultKeyMeta> | null>(null);
  const [opened, setOpened] = useState<Set<string>>(new Set()); // groups whose filled fields are shown
  const rows = useRef(new Map<string, HTMLDivElement>());

  // Key metadata (label, description, expiry; never values) for the vault rows. Fails quietly
  // while the vault is locked: the rows then show only the key name.
  // Reloaded on any vault change (#72), so labels and expiries follow edits made elsewhere.
  const vaultVersion = useWorkspace((s) => s.vaultVersion);
  useEffect(() => {
    api.vault.keys().then((ks) => setKeys(new Map(ks.map((k) => [k.key, k]))), () => setKeys(null));
  }, [session?.plan, vaultVersion]);

  const groups = useMemo<Group[]>(() => {
    if (!session) return [];
    if (session.sections.length) {
      const byId = new Map(session.fields.map((f) => [f.field_id, f]));
      const inSection = new Set(session.sections.flatMap((sec) => sec.ids));
      const out: Group[] = session.sections.map((sec) => ({
        title: sec.title,
        why: sec.why,
        fields: sec.ids.flatMap((id) => byId.get(id) ?? []),
      }));
      const rest = session.fields.filter((f) => !inSection.has(f.field_id));
      if (rest.length) out.push({ title: t.vaultOther, fields: rest });
      return out;
    }
    const byGroup = new Map<string, FormField[]>();
    for (const f of session.fields) {
      const page = pdfForm?.pageOf(f.field_id);
      const g = page ? t.fillPage(page) : f.context.split(" · ")[0] || t.fillFields;
      byGroup.set(g, [...(byGroup.get(g) ?? []), f]);
    }
    return [...byGroup.entries()].map(([title, fields]) => ({ title, fields }));
  }, [session, pdfForm]);

  // Follow the selection (a click here, a focus in the form, the guide or the agent's "Ves al
  // camp"), only while the fields are on screen. A filled field folded away opens its group first.
  const visible = useWorkspace((s) => s.sideView === "fields");
  const activeGroup = activeField && session && isFilled(session, activeField)
    ? groups.find((g) => g.fields.some((f) => f.field_id === activeField))?.title
    : undefined;
  useEffect(() => {
    if (activeGroup && !opened.has(activeGroup)) setOpened((o) => new Set(o).add(activeGroup));
  }, [activeGroup]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (activeField && visible) rows.current.get(activeField)?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [activeField, visible, opened]);

  if (load?.error) return <p className="error">{t.mapError}: {load.error}</p>;
  if (!session) return <p className="hint">{load ? t.mapRunning : t.mapNoFields}</p>;

  const counts = { vault: 0, todo: 0, answered: 0 };
  for (const f of session.fields) {
    const st = fieldStatus(session, f.field_id);
    if (st === "autofill") counts.vault++;
    else if (st === "answered") counts.answered++;
    else if (st !== "withheld" && st !== "skipped") counts.todo++;
  }
  const pending = vaultPending(session).length;
  const row = (f: FormField) => (
    <FieldRow
      key={f.field_id}
      field={f}
      pdfForm={pdfForm}
      keyMeta={keys}
      active={activeField === f.field_id}
      highlighted={highlighted.includes(f.field_id)}
      rowRef={(el) => (el ? rows.current.set(f.field_id, el) : rows.current.delete(f.field_id))}
    />
  );

  // The list scrolls; the save bar is its footer, always in view below it (#72).
  return (
    <div className="fill-panel-wrap">
      <div className="fill-panel">
        <div className="fill-panel-head">
          <div className="fill-counts">
            <span className="map-status map-ready">{t.fillFromVault} {counts.vault}</span>
            <span className="map-status map-missing">{t.fillToFill} {counts.todo}</span>
            <span className="map-status map-answered">{t.fillAnswered} {counts.answered}</span>
          </div>
          {pending > 0 && (pdfForm ? (
            session.vaultDismissed && (
              <button className="link" onClick={() => useWorkspace.getState().dismissVault(false)}>
                {t.vaultPromptAgain(pending)}
              </button>
            )
          ) : (
            <small className="hint">{t.fillConsentNoPdf}</small>
          ))}
          {load?.explaining && <small className="hint">{t.fillExplaining}</small>}
        </div>
        {groups.map((g) => {
          const filled = g.fields.filter((f) => isFilled(session, f.field_id));
          const open = g.fields.filter((f) => !isFilled(session, f.field_id));
          const p = sectionProgress(session, g.fields.map((f) => f.field_id));
          const shown = opened.has(g.title);
          const toggle = () =>
            setOpened((o) => {
              const n = new Set(o);
              if (shown) n.delete(g.title);
              else n.add(g.title);
              return n;
            });
          return (
            <DataGroup key={g.title} title={`${p.done === p.total ? "✓ " : ""}${g.title}`} count={g.fields.length}>
              {g.why && <p className="section-why">{g.why}</p>}
              {open.map(row)}
              {filled.length > 0 && (
                <button className="link filled-toggle" aria-expanded={shown} onClick={toggle}>
                  {t.fillFilledGroup(filled.length)} {shown ? "▾" : "▸"}
                </button>
              )}
              {shown && filled.map(row)}
            </DataGroup>
          );
        })}
        <small className="hint">{t.mapPrivacy}</small>
      </div>
      <SaveBar />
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
  const item = fill.plan.items.find((i) => i.field_id === id);
  const vaultKey = item?.vault_key ?? null;
  const template = item?.template ?? null; // composite field (#74)
  const stored = fill.answers[id] ?? fill.typed[id] ?? "";
  const [draft, setDraft] = useState(stored);
  useEffect(() => setDraft(stored), [stored]); // e.g. the user typed into the PDF meanwhile

  const go = (focus: boolean) => {
    setActiveField(id);
    pdfForm?.focusField(id, { focus });
  };
  const meta = vaultKeyFor(vaultKey, keyMeta);
  const filled = fill.filled.includes(id);

  return (
    <DataRow
      rowRef={rowRef}
      active={active}
      highlighted={highlighted && status !== "answered"}
      onSelect={() => go(true)}
      title={field.label || id}
      subtitle={fill.explanations[id]}
      meta={
        template ? (
          <TemplateChips template={template} metas={keyMeta} missing={fill.plan.missing_keys?.[id] ?? []} />
        ) : vaultKey ? (
          <>
            {meta?.label && <span>{meta.label} · </span>}
            <code>{vaultKey}</code>
          </>
        ) : (
          <span>{t.fillNewData}</span>
        )
      }
      badges={
        <>
          {/* A filled field the user then changed is their own answer now (#72). */}
          <span className={`map-status ${filled && status !== "answered" ? "map-answered" : STATUS_CLASS[status]}`}>
            {filled && status !== "answered" ? t.fillFilled : STATUS_LABEL[status]}
          </span>
          {fill.saved.includes(id) && status === "answered" && <span className="map-status map-ready">{t.saveSaved}</span>}
          {fill.optional.includes(id) && (status === "missing_value" || status === "unmapped") && (
            <span className="map-status map-skipped">{t.fillMaybeOptional}</span>
          )}
        </>
      }
      actions={
        <>
          {/* After the vault fill (#166): empty a field the user doesn't want to give, or take it back. */}
          {status === "autofill" && filled && pdfForm && (
            <button
              className="icon"
              title={t.fillClear}
              aria-label={t.fillClear}
              onClick={(e) => {
                e.stopPropagation();
                pdfForm.applyValues({ [id]: "" }, { merge: true });
                const ws = useWorkspace.getState();
                ws.setFilled(fill.filled.filter((x) => x !== id), true);
                ws.setWithheld(id, true);
              }}
            >
              ✕
            </button>
          )}
          {status === "withheld" && (
            <button
              className="icon"
              title={t.fillInclude}
              aria-label={t.fillInclude}
              onClick={(e) => {
                e.stopPropagation();
                useWorkspace.getState().setWithheld(id, false);
              }}
            >
              ↺
            </button>
          )}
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
        <VaultEntryNote
          metas={template ? (item?.keys ?? []).map((k) => vaultKeyFor(k, keyMeta)) : [meta]}
          filled={filled}
          composite={!!template}
        />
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
          {status === "answered" && <SaveFieldCheck id={id} />}
        </div>
      )}
    </DataRow>
  );
}

/** What a vault row says instead of the value: the entry's description and its expiry. A composite
 * field (#74) lists the expiry of each entry it uses; its chips already name them. */
function VaultEntryNote({
  metas,
  filled,
  composite,
}: {
  metas: (VaultKeyMeta | null)[];
  filled: boolean;
  composite: boolean;
}) {
  const meta = metas[0] ?? null;
  const expiries = metas.flatMap((m) => {
    const e = m?.expires_at ? expiryNote(m.expires_at) : null;
    return e ? [{ ...e, text: composite ? `${m!.label}: ${e.text}` : e.text }] : [];
  });
  return (
    <div className="vault-entry-note">
      {composite ? <small>{t.fillComposite}</small> : meta?.description && <small>{meta.description}</small>}
      {expiries.map((e) => (
        <small key={e.text} className={`expiry ${e.cls}`}>⚠️ {e.text}</small>
      ))}
      {!filled && <small className="hint">{t.fillVaultHidden}</small>}
    </div>
  );
}

function expiryNote(date: string): { text: string; cls: string } | null {
  const days = Math.floor((new Date(date).getTime() - Date.now()) / 86_400_000);
  const when = new Date(date).toLocaleDateString("ca-ES");
  if (days < 0) return { text: t.fillExpired(when), cls: "expired" };
  if (days <= 30) return { text: t.fillExpiresSoon(when), cls: "soon" };
  return null;
}

/** A template as text and key chips: `[Primer cognom] [Segon cognom?]`. Names only, never values. */
function TemplateChips({
  template,
  metas,
  missing,
}: {
  template: string;
  metas: Map<string, VaultKeyMeta> | null;
  missing: string[];
}) {
  return (
    <span className="template-chips">
      {templateParts(template).map((p, i) => {
        if ("text" in p) return <span key={i} className="template-text">{p.text}</span>;
        const label = p.key === "today" ? t.fillToday : (metas?.get(p.key)?.label ?? p.key);
        const detail = filterLabel(p.filters);
        const absent = missing.includes(p.key);
        return (
          <span
            key={i}
            className={`key-chip${p.optional ? " optional" : ""}${absent ? " absent" : ""}`}
            title={`${p.key}${p.optional ? ` · ${t.fillOptionalKey}` : ""}${absent ? ` · ${t.fillAbsentKey}` : ""}`}
          >
            {label}
            {detail && <small> · {detail}</small>}
            {p.optional && "?"}
          </span>
        );
      })}
    </span>
  );
}

function vaultKeyFor(key: string | null, metas: Map<string, VaultKeyMeta> | null) {
  if (!key || !metas) return null;
  const m = metas.get(key);
  return m && m.has_value ? m : null;
}
