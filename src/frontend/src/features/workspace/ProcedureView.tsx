// Procedure view (#23): what the user can act on. The official page and the online processing links,
// the steps as a flow graph overview when there are several (#133: modalities as branches), then
// every step as a card with its buttons (#188), the procedure's forms as cards too (a PDF opens in
// the workspace viewer with the fill panel), and reliable related procedures to do before or after.
import { useEffect, useState, type ReactNode } from "react";
import { api } from "../../api/client";
import type { ProcedureDetail, ProcedureFlow, RelatedProcedure } from "../../api/types";
import { t } from "../../i18n/ca";
import { useWorkspace } from "../../state/workspace";
import { useSessions } from "../../state/sessions";
import { FlowGraph, graphable } from "./FlowGraph";
import { FormCards, StepCards } from "./StepCards";
import { TermBadge } from "./TermBadge";

export function ProcedureView({ procedureId }: { procedureId: string }) {
  const selectProcedure = useWorkspace((s) => s.selectProcedure);
  const [detail, setDetail] = useState<ProcedureDetail | null>(null);
  const [flows, setFlows] = useState<ProcedureFlow[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [hovered, setHovered] = useState<string | null>(null); // step card under the pointer: lit in the graph

  useEffect(() => {
    setDetail(null);
    setError(null);
    setFlows(null);
    api.procedures.get(procedureId).then((d) => {
      setDetail(d);
      useSessions.getState().nameActive(d.title); // the tràmit tab takes its name (#142)
    }, (e) => setError(String(e)));
    // The graph is extra: without flows the view still shows its lists.
    api.procedures.flows(procedureId).then(setFlows, () => setFlows([]));
  }, [procedureId]);

  // Only the modalities with steps, and only when one of them has several: else no graph, no box.
  const graphFlows = flows ? graphable(flows) : null;
  const before = detail?.related.filter((r) => r.kind === "before") ?? [];
  const after = detail?.related.filter((r) => r.kind === "after") ?? [];
  // Out of term (#139): the information stays, the ways to apply (online links, forms) go.
  const locked = detail ? !detail.in_term : false;
  const [online, ...moreOnline] = locked ? [] : (detail?.online_urls ?? []);

  return (
    <div className="procedure">
      <button onClick={() => selectProcedure(null)}>← {t.procBack}</button>
      {error && <p className="error">{error}</p>}
      {detail && (
        <>
          <header className={`proc-head${locked ? " out-of-term" : ""}`}>
            <h2>{detail.title}</h2>
            <TermBadge term={detail} />
            {locked && <p className="term-notice">{t.termNotice}</p>}
            {detail.organism && <p className="muted">{detail.organism}</p>}
            {detail.summary && <p>{detail.summary}</p>}
            <div className="proc-actions">
              {detail.url && (
                <a className="button primary" href={detail.url} target="_blank" rel="noopener noreferrer">
                  {t.procOfficialPage}
                </a>
              )}
              {online && (
                <a className="button" href={online} target="_blank" rel="noopener noreferrer">
                  {t.procOnline}
                </a>
              )}
            </div>
            {moreOnline.length > 0 && (
              <p className="muted small">
                {t.procMoreOnline} {joinLinks(moreOnline)}
              </p>
            )}
          </header>

          {flows === null && <p className="muted small">{t.flowLoading}</p>}
          {graphFlows && <FlowGraph key={procedureId} detail={detail} flows={graphFlows} hovered={hovered} />}

          {flows && <StepCards key={`cards-${procedureId}`} detail={detail} flows={flows} onHover={setHovered} />}
          <FormCards detail={detail} />

          <Related title={t.procBefore} items={before} onOpen={selectProcedure} />
          <Related title={t.procAfter} items={after} onOpen={selectProcedure} />

          {!locked && detail.forms.length === 0 && !online && detail.related.length === 0 && (
            <p className="muted">
              {t.procNothingElse}{" "}
              {detail.url ? (
                <a href={detail.url} target="_blank" rel="noopener noreferrer">{t.procNothingElseLink}</a>
              ) : (
                t.procNothingElseLink
              )}
              .
            </p>
          )}
        </>
      )}
    </div>
  );
}

/** "enllaç 2, enllaç 3": the online links after the first, numbered as on the official page. */
function joinLinks(urls: string[]): ReactNode[] {
  return urls.flatMap((u, i) => [
    i ? ", " : "",
    <a key={u} href={u} target="_blank" rel="noopener noreferrer">{t.procLink(i + 2)}</a>,
  ]);
}

/** Related procedures with the text that states the relation. Catalogue ones open here; the
 * others are outside the catalogue and link to the source that documents them. */
function Related({ title, items, onOpen }: { title: string; items: RelatedProcedure[]; onOpen: (id: string) => void }) {
  if (items.length === 0) return null;
  return (
    <section className="proc-section">
      <h3>{title}</h3>
      <ul className="proc-list">
        {items.map((r) => (
          <li key={r.id} className="proc-related">
            <span>
              {r.in_catalogue ? (
                <button className="link" onClick={() => onOpen(r.id)}>{r.title}</button>
              ) : (
                <>
                  {r.title}{" "}
                  {r.url && (
                    <small>
                      (<a href={r.url} target="_blank" rel="noopener noreferrer">{t.procSource}</a>)
                    </small>
                  )}
                </>
              )}
            </span>
            {r.evidence && <small className="muted evidence">{r.evidence}</small>}
          </li>
        ))}
      </ul>
    </section>
  );
}
