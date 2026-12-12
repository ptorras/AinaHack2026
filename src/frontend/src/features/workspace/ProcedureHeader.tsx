// The tràmit's general information (#188), set for reading: who runs it, its title, the full
// description in a measure the eye can follow, the key facts (who can apply, fees, deadlines) and
// its links as described cards: where each one leads and what it is for, in the colour code of
// the step buttons. Long text is folded to a few lines, with a toggle.
import { useState } from "react";
import type { ProcedureDetail, ProcedureFlow } from "../../api/types";
import { t } from "../../i18n/ca";
import { useWorkspace } from "../../state/workspace";
import { ActionIcon, type ActionKind } from "./StepCards";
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

      <ProcedureLinks detail={detail} flows={flows} locked={locked} />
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
 * found in a modality's steps is named after that modality. */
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
