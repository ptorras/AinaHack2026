// The tràmit's general information (#188), set for reading: who runs it, its title, the full
// description in a measure the eye can follow, the key facts (who can apply, fees, deadlines) and
// one big button that starts the tràmit (its first step's PDF, else its web form or link). Long
// text is folded to a few lines, with a toggle. The links (official page, online processing) are
// sources, not the purpose: they go folded at the end of the view (ProcedureLinks).
import { useState } from "react";
import type { FlowNode, ProcedureDetail, ProcedureFlow, Requirement } from "../../api/types";
import { t } from "../../i18n/ca";
import { useWorkspace } from "../../state/workspace";
import { ACTION_LABEL, ActionIcon, requirementKind, stepTitle, useOpeners, type ActionKind } from "./StepCards";
import { TermBadge } from "./TermBadge";

/** Text long enough to fold: about four lines at the header's measure. */
const LONG = 420;

export function ProcedureHeader({ detail, flows }: { detail: ProcedureDetail; flows: ProcedureFlow[] | null }) {
  const selectProcedure = useWorkspace((s) => s.selectProcedure);
  const locked = !detail.in_term;
  const [more, setMore] = useState(false);

  // The summary is the description cut at 300 characters: the description is the text to read.
  const lead = (detail.description || detail.summary).trim();
  const facts = keyFacts(detail);
  const foldable = lead.length > LONG || facts.some((f) => f.value.length > 200);

  return (
    <header className={`proc-head${locked ? " out-of-term" : ""}`}>
      <button className="proc-back" onClick={() => selectProcedure(null)}>
        <span aria-hidden="true">←</span> {t.procBack}
      </button>
      {detail.organism && <p className="proc-eyebrow">{detail.organism}</p>}
      <h2 className="proc-title">{detail.title}</h2>
      <TermBadge term={detail} />
      {locked && <p className="term-notice">{t.termNotice}</p>}

      <div id="proc-info" className={`proc-info${foldable && !more ? " folded" : ""}`}>
        {lead && <p className="proc-lead">{lead}</p>}
        {facts.length > 0 && (
          <dl className="proc-facts">
            {facts.map((f) => (
              <div key={f.label}>
                <dt>{f.label}</dt>
                <dd>{f.value}</dd>
              </div>
            ))}
          </dl>
        )}
      </div>
      {foldable && (
        <button className="proc-more" onClick={() => setMore(!more)} aria-expanded={more} aria-controls="proc-info">
          {more ? t.procLess : t.procMore}
        </button>
      )}

      <StartButton detail={detail} flows={flows} locked={locked} />
    </header>
  );
}

/** Who can apply, fees and deadlines, when they hold for the whole tràmit: a single modality, or
 * the same text in all of them (fees often are; deadlines almost never). */
function keyFacts(detail: ProcedureDetail): { label: string; value: string }[] {
  const ms = detail.modalities.filter((m) => m.steps.length > 0);
  const shared = (pick: (m: (typeof ms)[number]) => string) => {
    const values = [...new Set(ms.map((m) => pick(m).trim()))];
    return values.length === 1 ? values[0] : "";
  };
  return [
    { label: t.procAudience, value: detail.audience.trim() },
    { label: t.procFees, value: shared((m) => m.fees) },
    { label: t.procDeadlines, value: shared((m) => m.deadlines) },
  ].filter((f) => f.value);
}

/** Which kind of thing the start opens first: a PDF to fill is the most concrete start. */
const START_ORDER: ActionKind[] = ["pdf", "web", "docx", "xlsx", "payment", "link"];

type Start =
  | { kind: ActionKind; url: string; title: string; step: { node: FlowNode; index: number }; modality: string }
  | { kind: "pdf"; url: string; title: string; step: null; modality: "" };

/** The start of the tràmit: the first step of the chosen modality (the first one, until the user
 * picks another in the graph) that opens something, and what it opens. Without one, the tràmit's
 * own PDF form, if it has one. */
function findStart(detail: ProcedureDetail, flows: ProcedureFlow[] | null, modalityId: string | null): Start | null {
  const lists = (flows ?? []).filter((f) => f.nodes.length > 0);
  const flow = lists.find((f) => f.modality_id === modalityId) ?? lists[0];
  for (const [index, node] of (flow?.nodes ?? []).entries()) {
    const reqs = node.requirements
      .map((r) => ({ r, kind: requirementKind(r) }))
      .filter((x): x is { r: Requirement; kind: ActionKind } => x.kind !== null)
      .sort((a, b) => START_ORDER.indexOf(a.kind) - START_ORDER.indexOf(b.kind));
    if (reqs.length) {
      const { r, kind } = reqs[0];
      const modality = lists.length > 1 ? (detail.modalities.find((m) => m.id === flow.modality_id)?.title ?? "") : "";
      return { kind, url: r.form_url || r.submit_to || "", title: r.title, step: { node, index }, modality };
    }
  }
  const pdf = detail.forms.find((f) => f.format === "pdf");
  return pdf ? { kind: "pdf", url: pdf.url, title: pdf.title, step: null, modality: "" } : null;
}

/** The big button that starts the tràmit (#188): opens what its first step needs, like the step's
 * own button would, and marks that step as the one the user is on. */
function StartButton({ detail, flows, locked }: { detail: ProcedureDetail; flows: ProcedureFlow[] | null; locked: boolean }) {
  const modalityId = useWorkspace((s) => s.modalityId);
  const selectStep = useWorkspace((s) => s.selectStep);
  const open = useOpeners(detail.id);
  const start = findStart(detail, flows, modalityId);
  if (!start) return null;

  function go() {
    if (!start) return;
    if (start.step) selectStep(start.step.node.step_id);
    if (start.kind === "pdf") open.pdf(start.url, start.title);
    else if (start.kind === "web") open.web(start.url, start.title);
    else open.tab(start.url);
  }

  const busy = open.busy === start.url;
  const what = start.step ? `${t.flowStep(start.step.index + 1)} · ${stepTitle(start.step.node, start.step.index)}` : start.title;
  return (
    <div className="proc-start">
      <button type="button" className="proc-start-button" onClick={go} disabled={locked || open.busy !== null} aria-busy={busy || undefined}>
        <span className={`proc-start-icon icon-${start.kind}`} aria-hidden="true">
          <ActionIcon kind={start.kind} />
        </span>
        <span className="proc-start-text">
          <strong>{busy ? t.procOpening : t.procStart}</strong>
          <span>{what}</span>
          <small>{ACTION_LABEL[start.kind]}</small>
        </span>
        <span className="proc-start-arrow" aria-hidden="true">→</span>
      </button>
      {locked && <small className="muted">{t.termNotice}</small>}
      {!locked && start.modality && <small className="muted">{t.procStartModality(start.modality)}</small>}
      {open.failed === start.url && (
        <small className="error">
          {t.procFormUnavailable}{" "}
          <a href={start.url} target="_blank" rel="noopener noreferrer">{t.procOriginalLink}</a>
        </small>
      )}
    </div>
  );
}

interface LinkItem {
  key: string;
  kind: ActionKind;
  title: string;
  description: string;
  url: string;
  inApp: boolean; // an online form opens in the app's web view, like the step buttons
}

function host(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return "";
  }
}

/** The official page and the online processing links, each said what it is for: an online link
 * found in a modality's steps is named after that modality. Folded at the end of the view: they
 * are where the information comes from, not what the user came to do. */
export function ProcedureSources({ detail, flows }: { detail: ProcedureDetail; flows: ProcedureFlow[] | null }) {
  const locked = !detail.in_term;
  if (!detail.url && (locked || detail.online_urls.length === 0)) return null;
  return (
    <details className="proc-section proc-fold">
      <summary>
        <h3>{t.procMoreInfo}</h3>
      </summary>
      <p className="hint small">{t.procMoreInfoWhat}</p>
      <ProcedureLinks detail={detail} flows={flows} locked={locked} />
    </details>
  );
}

function ProcedureLinks({ detail, flows, locked }: { detail: ProcedureDetail; flows: ProcedureFlow[] | null; locked: boolean }) {
  const openWeb = useWorkspace((s) => s.openWeb);
  const titles = Object.fromEntries(detail.modalities.map((m) => [m.id, m.title]));
  const modalityOf = new Map<string, string>();
  for (const f of flows ?? []) for (const n of f.nodes) for (const r of n.requirements) if (r.form_url && !modalityOf.has(r.form_url)) modalityOf.set(r.form_url, f.modality_id);

  const items: LinkItem[] = [];
  if (detail.url) {
    items.push({ key: "official", kind: "link", title: t.procOfficialPage, description: t.procOfficialPageWhat, url: detail.url, inApp: false });
  }
  // Out of term (#139): the ways to apply go; the official page stays.
  const online = locked ? [] : detail.online_urls;
  online.forEach((url, i) => {
    const modality = titles[modalityOf.get(url) ?? ""];
    items.push({
      key: url,
      kind: "web",
      title: online.length > 1 && !modality ? `${t.procOnline} (${i + 1})` : t.procOnline,
      description: modality || t.procOnlineWhat,
      url,
      inApp: true,
    });
  });
  if (items.length === 0) return null;

  return (
    <nav className="proc-links" aria-label={t.procLinks}>
      {items.map((it) => {
        const body = (
          <>
            <span className={`proc-link-icon icon-${it.kind}`} aria-hidden="true">
              <ActionIcon kind={it.kind} />
            </span>
            <span className="proc-link-text">
              <strong>{it.title}</strong>
              <span className="proc-link-what">{it.description}</span>
              <span className="proc-link-host">
                {host(it.url)}
                {!it.inApp && <span className="visually-hidden"> {t.procNewTab}</span>}
              </span>
            </span>
          </>
        );
        return it.inApp ? (
          <button key={it.key} type="button" className="proc-link" onClick={() => openWeb({ url: it.url, title: `${detail.title} · ${it.description}` })}>
            {body}
          </button>
        ) : (
          <a key={it.key} className="proc-link" href={it.url} target="_blank" rel="noopener noreferrer">
            {body}
          </a>
        );
      })}
    </nav>
  );
}
