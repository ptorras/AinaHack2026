// Fields view of the side panel (#76 design, #79, #26, #126): the open form's fields as a list of
// "your data". Each row: what the field asks (plain language, #78), where the value comes from (the
// vault entry it would use, or "dada nova"), and an inline input for what is missing. Clicking a row
// takes you to the field in the form (#77). Tabs: one per overview section (#69), what is left, or
// everything; a finished section offers the next one.
// Vault values are never shown before consent (showing them would already release them, #26):
// the user reviews which entries go where, excludes what they don't want, and "Omple amb aquestes
// dades" sends only the ticked fields to /forms/consent → /forms/fill-values → pdf.js. The values
// go straight into the PDF and are not kept in the store. The agent only ever sees statuses (D7).
import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../../api/client";
import { ApiError } from "../../api/client";
import type { FillFieldStatus, FormField, VaultKeyMeta } from "../../api/types";
import { t } from "../../i18n/ca";
import { fieldStatus, requiredLeft, sectionProgress, useWorkspace, type FillSession } from "../../state/workspace";
import type { PdfForm } from "../../../../shared/pdf-fill/pdf-fill";
import { UnlockScreen } from "../vault/UnlockScreen";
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

export function FillPanel() {
  const session = useWorkspace((s) => s.fill);
  const load = useWorkspace((s) => s.fillLoad);
  const pdfForm = useWorkspace((s) => s.pdfForm);
  const tab = useWorkspace((s) => s.fieldsTab);
  const setTab = useWorkspace((s) => s.setFieldsTab);
  const activeField = useWorkspace((s) => s.activeField);
  const highlighted = useWorkspace((s) => s.highlighted);
  const [keys, setKeys] = useState<Map<string, VaultKeyMeta> | null>(null);
  const [unlocks, setUnlocks] = useState(0); // bumps after an unlock, to reload the key metadata
  const rows = useRef(new Map<string, HTMLDivElement>());
  const list = useRef<HTMLDivElement>(null);

  // Key metadata (label, description, expiry; never values) for the vault rows. Fails quietly
  // while the vault is locked: the rows then show only the key name.
  // Reloaded on any vault change (#72), so labels and expiries follow edits made elsewhere.
  const vaultVersion = useWorkspace((s) => s.vaultVersion);
  useEffect(() => {
    api.vault.keys().then((ks) => setKeys(new Map(ks.map((k) => [k.key, k]))), () => setKeys(null));
  }, [session?.plan, unlocks, vaultVersion]);

  const visible = useWorkspace((s) => s.sideView === "fields");
  // A new tab starts at its top, with its pill in view. Runs before the effect below, which then
  // brings the selected row into view.
  useEffect(() => {
    list.current?.scrollTo({ top: 0 });
    list.current?.querySelector('.fields-tabs [aria-selected="true"]')?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }, [tab, visible]);

  // Follow the selection (a click here, a focus in the form, or the agent's "Ves al camp"), only
  // while the fields are on screen. setActiveField has already switched to a tab that shows it.
  useEffect(() => {
    if (activeField && visible) rows.current.get(activeField)?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [activeField, visible, tab]);

  const sections = session?.sections ?? [];
  const section = typeof tab === "number" ? sections[tab] : undefined;

  const groups = useMemo(() => {
    if (!session) return [];
    if (section) {
      const ids = new Set(section.ids);
      return [[section.title, session.fields.filter((f) => ids.has(f.field_id))]] as [string, FormField[]][];
    }
    const byGroup = new Map<string, FormField[]>();
    for (const f of session.fields) {
      // "Per omplir": everything not yet in the form, i.e. all but the vault fields already filled.
      // Answered fields stay visible so the user sees what they just did.
      if (tab === "pending" && session.filled.includes(f.field_id)) continue;
      const page = pdfForm?.pageOf(f.field_id);
      const g = page ? t.fillPage(page) : f.context.split(" · ")[0] || t.fillFields;
      byGroup.set(g, [...(byGroup.get(g) ?? []), f]);
    }
    return [...byGroup.entries()];
  }, [session, section, tab, pdfForm]);

  if (load?.error) return <p className="error">{t.mapError}: {load.error}</p>;
  if (!session) return <p className="hint">{load ? t.mapRunning : t.mapNoFields}</p>;

  const counts = { vault: 0, todo: 0, answered: 0 };
  for (const f of session.fields) {
    const st = fieldStatus(session, f.field_id);
    if (st === "autofill") counts.vault++;
    else if (st === "answered") counts.answered++;
    else if (st !== "withheld") counts.todo++;
  }
  const pendingCount = session.fields.filter((f) => !session.filled.includes(f.field_id)).length;

  // The list scrolls; the save bar is its footer, always in view below it (#72).
  return (
    <div className="fill-panel-wrap">
      <div className="fill-panel" ref={list}>
        <div className="fill-panel-head">
          <div className="fill-counts">
            <span className="map-status map-ready">{t.fillFromVault} {counts.vault}</span>
            <span className="map-status map-missing">{t.fillToFill} {counts.todo}</span>
            <span className="map-status map-answered">{t.fillAnswered} {counts.answered}</span>
          </div>
          <div className="fields-tabs" role="tablist">
            {sections.map((sec, i) => {
              const p = sectionProgress(session, sec.ids);
              return (
                <button key={sec.title} role="tab" aria-selected={tab === i} onClick={() => setTab(i)} title={sec.why}>
                  {p.done === p.total && "✓ "}
                  {sec.title} <small>{p.done}/{p.total}</small>
                </button>
              );
            })}
            <button role="tab" aria-selected={tab === "pending"} onClick={() => setTab("pending")}>
              {t.fillOnlyPending} <small>{pendingCount}</small>
            </button>
            <button role="tab" aria-selected={tab === "all"} onClick={() => setTab("all")}>
              {t.fillAll(session.fields.length)}
            </button>
          </div>
          {section?.why && <p className="section-why">{section.why}</p>}
          {load?.explaining && <small className="hint">{t.fillExplaining}</small>}
        </div>
        <ConsentBar session={session} pdfForm={pdfForm} onUnlocked={() => setUnlocks((n) => n + 1)} />
        {groups.length === 0 && <p className="hint">{t.fillNothingPending}</p>}
        {groups.map(([group, gFields]) => (
          <DataGroup key={group} title={group} count={gFields.length}>
            {gFields.map((f) => (
              <FieldRow
                key={f.field_id}
                field={f}
                pdfForm={pdfForm}
                keyMeta={keys}
                active={activeField === f.field_id}
                highlighted={highlighted.includes(f.field_id)}
                rowRef={(el) => (el ? rows.current.set(f.field_id, el) : rows.current.delete(f.field_id))}
              />
            ))}
          </DataGroup>
        ))}
        {typeof tab === "number" && section && <SectionFooter session={session} index={tab} />}
        <small className="hint">{t.mapPrivacy}</small>
      </div>
      <SaveBar />
    </div>
  );
}

/** Under a finished section: the next one with fields left, or the whole form is done. */
function SectionFooter({ session, index }: { session: FillSession; index: number }) {
  const showFields = useWorkspace((s) => s.showFields);
  const setSideView = useWorkspace((s) => s.setSideView);
  const { sections } = session;
  const left = (i: number) => {
    const p = sectionProgress(session, sections[i].ids);
    return p.done < p.total;
  };
  if (left(index)) return null;
  const order = [...sections.keys()].map((k) => (index + 1 + k) % sections.length);
  const next = order.find((i) => i !== index && left(i));
  return (
    <div className="section-done">
      <p>✓ {t.sectionDone}</p>
      {next !== undefined ? (
        <button className="primary" onClick={() => showFields(sections[next].ids)}>
          {t.sectionNext(sections[next].title)}
        </button>
      ) : (
        <>
          <p className="hint">{requiredLeft(session).length ? t.sectionAllSeen : t.fillComplete}</p>
          <button onClick={() => setSideView("chat")}>{t.backToChat}</button>
        </>
      )}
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
  const fromVault = status === "autofill" || status === "withheld";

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
          {fromVault && !filled && (
            <button
              className="icon"
              title={status === "withheld" ? t.fillInclude : t.fillExclude}
              aria-label={status === "withheld" ? t.fillInclude : t.fillExclude}
              onClick={(e) => {
                e.stopPropagation();
                useWorkspace.getState().setWithheld(id, status !== "withheld");
              }}
            >
              {status === "withheld" ? "↺" : "✕"}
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

/** #26: consent for the ticked vault fields, then fill them into the open PDF. */
function ConsentBar({
  session,
  pdfForm,
  onUnlocked,
}: {
  session: FillSession;
  pdfForm: PdfForm | null;
  onUnlocked: () => void;
}) {
  const setFilled = useWorkspace((s) => s.setFilled);
  const [busy, setBusy] = useState(false);
  const [locked, setLocked] = useState<{ initialised: boolean } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<{ filled: number; failed: number } | null>(null);

  const approved = session.fields
    .map((f) => f.field_id)
    .filter((id) => fieldStatus(session, id) === "autofill" && !session.filled.includes(id));
  const withheld = session.fields.filter((f) => fieldStatus(session, f.field_id) === "withheld").length;

  async function fill() {
    if (!pdfForm || !approved.length) return;
    setBusy(true);
    setError(null);
    try {
      const token = await api.forms.consent({ plan: session.plan, approved_field_ids: approved });
      const { values } = await api.forms.fillValues(token.token);
      const res = pdfForm.applyValues(values, { merge: true });
      setFilled(res.applied);
      setDone({ filled: res.applied.length, failed: approved.length - res.applied.length });
    } catch (e) {
      if (e instanceof ApiError && e.locked) {
        const status = await api.vault.status().catch(() => null);
        setLocked({ initialised: status?.initialised ?? true });
      } else setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  if (locked)
    return (
      <div className="fill-consent">
        <p className="hint">{t.fillUnlockToFill}</p>
        <UnlockScreen
          initialised={locked.initialised}
          onUnlocked={() => {
            setLocked(null);
            onUnlocked();
            void fill();
          }}
        />
      </div>
    );
  // The success note only while its fields are still filled: an undo of the fill hides it.
  const shownDone = done && session.filled.length ? done : null;
  if (!approved.length && !shownDone) return null;
  return (
    <div className="fill-consent">
      {approved.length > 0 ? (
        <>
          <p>{t.fillConsentIntro(approved.length)}</p>
          {withheld > 0 && <small className="hint">{t.fillConsentWithheld(withheld)}</small>}
          {pdfForm ? (
            <button className="primary" disabled={busy} onClick={() => void fill()}>
              {busy ? t.fillConsentBusy : t.fillConsentButton(approved.length)}
            </button>
          ) : (
            <small className="hint">{t.fillConsentNoPdf}</small>
          )}
        </>
      ) : null}
      {shownDone && (
        <p className="fill-done">
          ✓ {t.fillConsentDone(shownDone.filled)}
          {shownDone.failed > 0 && <small className="hint"> {t.fillConsentFailed(shownDone.failed)}</small>}
        </p>
      )}
      {error && <p className="error">{error}</p>}
    </div>
  );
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
