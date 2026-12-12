// Step cards (#188): the steps of a tràmit, and its forms, as calm boxes of one shape. Collapsed, a
// card shows only its number, title and a short description; on the right, a column of the same
// width on every card holds its buttons, so they line up from card to card: what the step opens
// (an icon and colour per kind: PDF red, web blue…, the text on hover and focus), a "?" that asks
// the chat to explain it, and a chevron that shows everything else (full text, notices, deadlines,
// each requirement with its link).
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api } from "../../api/client";
import type { FlowNode, ProcedureDetail, ProcedureFlow, ProcedureForm, Requirement, Step } from "../../api/types";
import { t } from "../../i18n/ca";
import { useWorkspace } from "../../state/workspace";
import { downloadForWord } from "../word/openInWord";

/** What a button opens: decides its icon, colour and text. */
export type ActionKind = "pdf" | "web" | "link" | "payment" | "docx" | "xlsx";

export interface CardAction {
  key: string;
  kind: ActionKind;
  label: string; // the tooltip and accessible name
  run: () => void;
  url: string; // the original link, offered when opening fails
}

/** Most actions a collapsed card shows; more go behind a "+N" that opens the card. */
const MAX_ACTIONS = 3;

// ----------------------------------------------------------------------------------- opening

/** Opening a link, a web form in the app, a PDF in the viewer, or a Word form in Word. A PDF or a
 * Word form is fetched first by the backend (gencat.cat only), so it has a busy state and may fail:
 * then the card offers the link. A Word form is downloaded tagged with the tràmit (`procedureId`),
 * and the Word add-in carries on with it (#106). */
export function useOpeners(procedureId: string | null = null) {
  const openWeb = useWorkspace((s) => s.openWeb);
  const openPdf = useWorkspace((s) => s.openPdf);
  const [busy, setBusy] = useState<string | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  return useMemo(
    () => ({
      busy,
      failed,
      web: (url: string, title: string) => openWeb({ url, title }),
      tab: (url: string) => void window.open(url, "_blank", "noopener,noreferrer"),
      pdf: (url: string, title: string) => {
        setBusy(url);
        setFailed(null);
        api.forms
          .fetch(url)
          .then((ref) => openPdf({ url: `/api/forms/files/${ref.ref}`, title }))
          .catch(() => setFailed(url))
          .finally(() => setBusy(null));
      },
      word: (url: string, title: string) => {
        setBusy(url);
        setFailed(null);
        downloadForWord(url, title, procedureId)
          .catch(() => setFailed(url))
          .finally(() => setBusy(null));
      },
    }),
    [busy, failed, openWeb, openPdf, procedureId],
  );
}
export type Openers = ReturnType<typeof useOpeners>;

function requirementUrl(req: Requirement): string | null {
  return req.form_url || (req.submit_to?.startsWith("http") ? req.submit_to : null);
}

/** What kind of thing a requirement opens, or null when it is information only. The flow graph
 * shows these as coloured dots, in the colours of the card buttons. */
export function requirementKind(req: Requirement): ActionKind | null {
  if (!requirementUrl(req)) return null;
  if (req.kind === "form" && req.form_format === "pdf") return "pdf";
  if (req.kind === "form" && req.form_format === "web") return "web";
  if (req.form_format === "docx") return "docx";
  if (req.form_format === "xlsx") return "xlsx";
  if (req.kind === "payment") return "payment";
  return "link";
}

export const ACTION_LABEL: Record<ActionKind, string> = {
  pdf: t.cardOpenPdf,
  web: t.cardOpenWeb,
  link: t.cardOpenLink,
  payment: t.cardOpenPayment,
  docx: t.procOpenWord,
  xlsx: t.cardDownloadXlsx,
};

/** What a requirement opens, or null when it is information only. */
export function requirementAction(req: Requirement, open: Openers): CardAction | null {
  const kind = requirementKind(req);
  const url = requirementUrl(req);
  if (!kind || !url) return null;
  const run =
    kind === "pdf" ? () => open.pdf(url, req.title)
    : kind === "web" ? () => open.web(url, req.title)
    : kind === "docx" ? () => open.word(url, req.title)
    : () => open.tab(url);
  return { key: req.id || url, url, kind, label: ACTION_LABEL[kind], run };
}

function formAction(form: ProcedureForm, open: Openers): CardAction {
  const base = { key: form.url, url: form.url };
  if (form.format === "pdf") return { ...base, kind: "pdf", label: t.cardOpenPdf, run: () => open.pdf(form.url, form.title) };
  if (form.format === "docx") return { ...base, kind: "docx", label: t.procOpenWord, run: () => open.word(form.url, form.title) };
  return { ...base, kind: form.format, label: t.cardDownloadXlsx, run: () => open.tab(form.url) };
}

// ------------------------------------------------------------------------------------- icons

const svg = { width: 18, height: 18, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: 2, strokeLinecap: "round", strokeLinejoin: "round", "aria-hidden": true } as const;
const sheet = <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z M14 2v6h6" />;

const ICONS: Record<ActionKind | "help" | "chevron" | "more", ReactNode> = {
  pdf: (
    <svg {...svg}>
      {sheet}
      <text x="12" y="18.5" textAnchor="middle" fontSize="7.5" fontWeight="900" letterSpacing="-0.3" fill="currentColor" stroke="none" fontFamily="system-ui, sans-serif">PDF</text>
    </svg>
  ),
  web: (
    <svg {...svg}>
      <circle cx="12" cy="12" r="10" />
      <path d="M2 12h20 M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z" />
    </svg>
  ),
  link: (
    <svg {...svg}>
      <path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6 M15 3h6v6 M10 14 21 3" />
    </svg>
  ),
  payment: (
    <svg {...svg}>
      <rect x="2" y="5" width="20" height="14" rx="2" />
      <path d="M2 10h20 M6 15h4" />
    </svg>
  ),
  docx: (
    <svg {...svg}>
      {sheet}
      <path d="M8 12.5l1.3 5 1.7-4 1.7 4 1.3-5" strokeWidth="1.6" />
    </svg>
  ),
  xlsx: (
    <svg {...svg}>
      {sheet}
      <path d="M8 12h8 M8 15.5h8 M12 12v6.5" strokeWidth="1.6" />
    </svg>
  ),
  help: (
    <svg {...svg}>
      <circle cx="12" cy="12" r="10" />
      <path d="M9.1 9a3 3 0 0 1 5.8 1c0 2-3 3-3 3 M12 17h.01" />
    </svg>
  ),
  chevron: (
    <svg {...svg}>
      <path d="M6 9l6 6 6-6" />
    </svg>
  ),
  more: (
    <svg {...svg}>
      <circle cx="5" cy="12" r="1" fill="currentColor" />
      <circle cx="12" cy="12" r="1" fill="currentColor" />
      <circle cx="19" cy="12" r="1" fill="currentColor" />
    </svg>
  ),
};

/** The icon of an action kind, for other views that use the same colour code (the links, #188). */
export function ActionIcon({ kind }: { kind: ActionKind }) {
  return <>{ICONS[kind]}</>;
}

// ---------------------------------------------------------------------------------- buttons

/** A square icon button; its text shows as a tooltip on hover and keyboard focus. */
function IconButton(props: { variant: string; label: string; icon: ReactNode; onClick?: () => void; disabled?: boolean; busy?: boolean; expanded?: boolean; controls?: string; badge?: string }) {
  const { variant, label, icon, onClick, disabled, busy, expanded, controls, badge } = props;
  return (
    <button
      type="button"
      className={`icon-btn icon-${variant}${busy ? " busy" : ""}`}
      aria-label={busy ? `${label} — ${t.procOpening}` : label}
      data-tip={busy ? t.procOpening : label}
      aria-busy={busy || undefined}
      aria-expanded={expanded}
      aria-controls={controls}
      disabled={disabled}
      onClick={onClick}
    >
      {icon}
      {badge && <span className="icon-badge">{badge}</span>}
    </button>
  );
}

function ActionButton({ action, open, locked }: { action: CardAction; open: Openers; locked: boolean }) {
  return (
    <IconButton
      variant={action.kind}
      label={locked ? `${action.label} — ${t.termNotice}` : action.label}
      icon={ICONS[action.kind]}
      onClick={action.run}
      disabled={locked || open.busy !== null}
      busy={open.busy === action.url}
    />
  );
}

/** The same button with its text, for the expanded part of a card. */
function TextAction({ action, open, locked }: { action: CardAction; open: Openers; locked: boolean }) {
  return (
    <button type="button" className={`text-action icon-${action.kind}`} onClick={action.run} disabled={locked || open.busy !== null} title={locked ? t.termNotice : undefined}>
      {ICONS[action.kind]}
      <span>{open.busy === action.url ? t.procOpening : action.label}</span>
    </button>
  );
}

function Unavailable({ url, officialUrl }: { url: string; officialUrl?: string | null }) {
  return (
    <small className="error block">
      {t.procFormUnavailable}{" "}
      <a href={url} target="_blank" rel="noopener noreferrer">{t.procOriginalLink}</a>
      {officialUrl && (
        <>
          {" · "}
          <a href={officialUrl} target="_blank" rel="noopener noreferrer">{t.procOfficialPage}</a>
        </>
      )}
    </small>
  );
}

// -------------------------------------------------------------------------------------- card

interface CardProps {
  id: string;
  n: number | null;
  title: string;
  summary: string;
  actions: CardAction[];
  open: Openers;
  locked: boolean;
  onHelp: () => void;
  helpLabel: string;
  details: ReactNode | null; // null: nothing more to show, the chevron's place stays empty
  expanded: boolean;
  onToggle: () => void;
  selected?: boolean;
  error?: ReactNode;
  onHover?: (on: boolean) => void;
}

function Card(props: CardProps) {
  const { id, n, title, summary, actions, open, locked, details, expanded, onToggle, selected, error } = props;
  const many = actions.length > MAX_ACTIONS;
  const shown = many ? actions.slice(0, MAX_ACTIONS - 1) : actions;
  const bodyId = `${id}-details`;
  return (
    <li
      id={id}
      className={`step-card${expanded ? " open" : ""}${selected ? " selected" : ""}${locked ? " locked" : ""}`}
      onMouseEnter={props.onHover && (() => props.onHover!(true))}
      onMouseLeave={props.onHover && (() => props.onHover!(false))}
      onFocus={props.onHover && (() => props.onHover!(true))}
      onBlur={props.onHover && ((e) => !e.currentTarget.contains(e.relatedTarget) && props.onHover!(false))}
    >
      <div className="step-card-row">
        {n !== null ? <span className="step-card-n" aria-hidden="true">{n}</span> : <span className="step-card-n doc" aria-hidden="true">{ICONS[actions[0]?.kind ?? "link"]}</span>}
        <div className="step-card-text">
          <h4 className="step-card-title">
            {details ? (
              <button type="button" className="step-card-toggle" onClick={onToggle} aria-expanded={expanded} aria-controls={bodyId}>
                {n !== null && <span className="visually-hidden">{t.flowStep(n)}: </span>}
                {title}
              </button>
            ) : (
              title
            )}
          </h4>
          {summary && <p className="step-card-summary">{summary}</p>}
        </div>
        <div className="step-card-actions">
          <div className="step-card-opens">
            {shown.map((a) => <ActionButton key={a.key} action={a} open={open} locked={locked} />)}
            {many && <IconButton variant="more" label={t.cardMore(actions.length - shown.length)} icon={ICONS.more} badge={`+${actions.length - shown.length}`} onClick={onToggle} expanded={expanded} controls={bodyId} />}
          </div>
          <IconButton variant="help" label={props.helpLabel} icon={ICONS.help} onClick={props.onHelp} />
          {details ? (
            <IconButton variant={`chevron${expanded ? " up" : ""}`} label={expanded ? t.cardCollapse : t.cardExpand} icon={ICONS.chevron} onClick={onToggle} expanded={expanded} controls={bodyId} />
          ) : (
            <span className="icon-slot" aria-hidden="true" />
          )}
        </div>
      </div>
      {error}
      {details && expanded && (
        <div className="step-card-details" id={bodyId}>
          {details}
        </div>
      )}
    </li>
  );
}

// ------------------------------------------------------------------------------------- steps

/** Step titles are mostly generic; empty ones (about 1 in 20) borrow their first requirement's. */
export function stepTitle(node: FlowNode, index: number): string {
  return node.title.trim() || node.requirements[0]?.title || t.flowStep(index + 1);
}

/** The catalogue's text for a flow step: same id (ids repeat now and then, so the title decides). */
function catalogueStep(detail: ProcedureDetail, modalityId: string, node: FlowNode): Step | undefined {
  const steps = detail.modalities.find((m) => m.id === modalityId)?.steps.filter((s) => s.id === node.step_id) ?? [];
  return steps.find((s) => s.title.trim() === node.title.trim() && s.description) ?? steps.find((s) => s.description) ?? steps[0];
}

/** One line or two under the title: the step's own text, else what it needs, else its kind. */
function stepSummary(node: FlowNode, step: Step | undefined): string {
  const text = step?.description.trim() || node.requirements.find((r) => r.description.trim())?.description.trim();
  if (text) return text;
  const needs = node.requirements.map((r) => r.title).filter((x) => x && x !== node.title);
  return needs.length ? needs.join(" · ") : node.kind !== "info" ? t.flowKind[node.kind] : "";
}

/** Text compared without its line breaks: requirements often repeat the step's own text. */
const squash = (text: string) => text.replace(/\s+/g, " ").trim();

function fmtDate(iso: string | null): string | null {
  if (!iso) return null;
  const [y, m, d] = iso.slice(0, 10).split("-");
  return d && m && y ? `${d}/${m}/${y}` : iso;
}

export function cardId(modalityId: string, index: number): string {
  return `step-${modalityId}-${index}`.replace(/[^\w-]/g, "_");
}

/** Every modality's steps as cards, under the modality's name when there are several. */
/** `onHover`: the card under the pointer or keyboard focus (its cardId), so the graph can light up
 * its node; null when none. */
export function StepCards({ detail, flows, onHover }: { detail: ProcedureDetail; flows: ProcedureFlow[]; onHover?: (id: string | null) => void }) {
  const stepId = useWorkspace((s) => s.stepId);
  const modalityId = useWorkspace((s) => s.modalityId);
  const askChat = useWorkspace((s) => s.askChat);
  const selectStep = useWorkspace((s) => s.selectStep);
  const selectProcedure = useWorkspace((s) => s.selectProcedure);
  const open = useOpeners(detail.id);
  const locked = !detail.in_term; // #139: the steps can be read, but nothing opens
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const lists = flows.filter((f) => f.nodes.length > 0);
  const titles = Object.fromEntries(detail.modalities.map((m) => [m.id, m.title]));
  const current = lists.find((f) => f.modality_id === modalityId) ?? lists[0];

  // A step picked in the graph or by the chat: its card opens and comes into view.
  const picked = current && stepId ? current.nodes.findIndex((n) => n.step_id === stepId) : -1;
  const pickedId = picked >= 0 ? cardId(current.modality_id, picked) : null;
  const scrolled = useRef<string | null>(null);
  useEffect(() => {
    if (!pickedId || scrolled.current === pickedId) return;
    scrolled.current = pickedId;
    setExpanded((s) => new Set(s).add(pickedId));
    const reduce = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    requestAnimationFrame(() => document.getElementById(pickedId)?.scrollIntoView({ behavior: reduce ? "auto" : "smooth", block: "nearest" }));
  }, [pickedId]);

  const toggle = (id: string) =>
    setExpanded((s) => {
      const next = new Set(s);
      if (!next.delete(id)) next.add(id);
      return next;
    });

  if (lists.length === 0) return null;
  return (
    <section className="proc-section">
      <h3>{t.cardSteps}</h3>
      {lists.map((f) => (
        <div key={f.modality_id} className="step-group">
          {lists.length > 1 && <h4 className="step-group-title">{titles[f.modality_id] || f.modality_id}</h4>}
          <ol className="step-cards">
            {f.nodes.map((node, i) => {
              const id = cardId(f.modality_id, i);
              const step = catalogueStep(detail, f.modality_id, node);
              const title = stepTitle(node, i);
              const actions = node.requirements.map((r) => requirementAction(r, open)).filter((a): a is CardAction => a !== null);
              const failed = actions.find((a) => a.url === open.failed);
              return (
                <Card
                  key={id}
                  id={id}
                  n={i + 1}
                  title={title}
                  summary={stepSummary(node, step)}
                  actions={actions}
                  open={open}
                  locked={locked}
                  helpLabel={t.cardHelp}
                  onHelp={() => {
                    // The chat's context names this step, in this card's modality. The card stays as
                    // it is: selecting it here is not a pick in the graph.
                    scrolled.current = id;
                    if (f.modality_id !== current.modality_id) selectProcedure(detail.id, f.modality_id);
                    selectStep(node.step_id);
                    askChat(t.cardAskStep(detail.title, lists.length > 1 ? titles[f.modality_id] : null, i + 1, title));
                  }}
                  details={<StepDetails node={node} step={step} open={open} locked={locked} />}
                  expanded={expanded.has(id)}
                  onToggle={() => toggle(id)}
                  selected={id === pickedId}
                  onHover={onHover && ((on) => onHover(on ? id : null))}
                  error={failed && <Unavailable url={failed.url} officialUrl={detail.url} />}
                />
              );
            })}
          </ol>
        </div>
      ))}
    </section>
  );
}

function StepDetails({ node, step, open, locked }: { node: FlowNode; step: Step | undefined; open: Openers; locked: boolean }) {
  const deadlines = (step?.deadlines ?? []).map(([a, b]) => t.cardDeadline(fmtDate(a), fmtDate(b))).filter(Boolean);
  return (
    <>
      {step?.notice && (
        <p className="step-card-notice">
          <strong>{t.cardNotice}: </strong>
          {step.notice}
        </p>
      )}
      {deadlines.length > 0 && (
        <p>
          <strong>{t.cardDeadlines}: </strong>
          {deadlines.join(" · ")}
        </p>
      )}
      {node.requirements.length === 0 ? (
        <p className="hint small">{t.flowStepEmpty}</p>
      ) : (
        <>
          <h5>{t.cardNeeds}</h5>
          <ul className="step-card-reqs">
            {node.requirements.map((r) => {
              const action = requirementAction(r, open);
              return (
                <li key={r.id}>
                  <div>
                    <span>{r.title}</span>
                    {r.kind !== "form" && <small className="muted"> · {t.flowKind[r.kind]}</small>}
                    {r.description && squash(r.description) !== squash(step?.description ?? "") && <small className="muted block">{r.description}</small>}
                  </div>
                  {action && <TextAction action={action} open={open} locked={locked} />}
                </li>
              );
            })}
          </ul>
        </>
      )}
    </>
  );
}

// ------------------------------------------------------------------------------------- forms

/** Demo forms shipped with the app (public/demo), shown among their tràmit's forms and always
 * openable, even out of term. TEC038 is the Word form with content controls the add-in fills
 * (#106): the catalogue's live .docx links all use legacy form fields. */
const DEMO_FORMS: Record<string, ProcedureForm[]> = {
  "7929": [{ title: "Memòria descriptiva M1 (TEC038)", url: "/demo/TEC038_memoriaM1_2026.docx", format: "docx", modality: "" }],
};
const isDemo = (f: ProcedureForm) => f.url.startsWith("/demo/");

/** The procedure's forms (PDF, Word, spreadsheets) as cards with the same buttons, folded: each
 * step already offers its own forms, this is the summary of all of them. */
export function FormCards({ detail }: { detail: ProcedureDetail }) {
  const askChat = useWorkspace((s) => s.askChat);
  const open = useOpeners(detail.id);
  const locked = !detail.in_term;
  const modalities = Object.fromEntries(detail.modalities.map((m) => [m.id, m.title]));
  const forms = [...(DEMO_FORMS[detail.id] ?? []), ...detail.forms];
  if (forms.length === 0) return null;
  return (
    <details className="proc-section proc-fold" open={forms.some(isDemo) || undefined}>
      <summary>
        <h3>{t.procForms(forms.length)}</h3>
      </summary>
      <ul className="step-cards">
        {forms.map((f, i) => {
          const action = formAction(f, open);
          const where = modalities[f.modality];
          return (
            <Card
              key={f.url}
              id={`form-${i}`}
              n={null}
              title={f.title}
              summary={[t.cardFormat[f.format], where].filter(Boolean).join(" · ")}
              actions={[action]}
              open={open}
              locked={locked && !isDemo(f)}
              helpLabel={t.cardHelpForm}
              onHelp={() => askChat(t.cardAskForm(detail.title, f.title))}
              details={null}
              expanded={false}
              onToggle={() => {}}
              error={open.failed === f.url && <Unavailable url={f.url} officialUrl={detail.url} />}
            />
          );
        })}
      </ul>
    </details>
  );
}
