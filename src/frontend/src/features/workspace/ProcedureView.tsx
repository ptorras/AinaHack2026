// Procedure view (#23): what the user can act on. The official page and the online processing links,
// the steps as a flow graph when there are several (#133: modalities as branches, each step opens
// its form or link), the procedure's forms (a PDF opens in the workspace viewer with the fill
// panel), and reliable related procedures to do before or after this one.
import { useEffect, useState, type ReactNode } from "react";
import { api } from "../../api/client";
import type { ProcedureDetail, ProcedureFlow, ProcedureForm, RelatedProcedure } from "../../api/types";
import { t } from "../../i18n/ca";
import { useWorkspace } from "../../state/workspace";
import { useSessions } from "../../state/sessions";
import { FlowGraph, graphable } from "./FlowGraph";
import { downloadForWord } from "../word/openInWord";

export function ProcedureView({ procedureId }: { procedureId: string }) {
  const selectProcedure = useWorkspace((s) => s.selectProcedure);
  const openPdf = useWorkspace((s) => s.openPdf);
  const [detail, setDetail] = useState<ProcedureDetail | null>(null);
  const [flows, setFlows] = useState<ProcedureFlow[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [opening, setOpening] = useState<string | null>(null); // url of the form being fetched
  const [failed, setFailed] = useState<string | null>(null); // url of a form that could not be opened
  const [wordNote, setWordNote] = useState<string | null>(null); // the Word form just downloaded

  useEffect(() => {
    setDetail(null);
    setError(null);
    setFailed(null);
    setFlows(null);
    api.procedures.get(procedureId).then((d) => {
      setDetail(d);
      useSessions.getState().nameActive(d.title); // the tràmit tab takes its name (#142)
    }, (e) => setError(String(e)));
    // The graph is extra: without flows the view still shows its lists.
    api.procedures.flows(procedureId).then(setFlows, () => setFlows([]));
  }, [procedureId]);

  /** The backend downloads the PDF (gencat.cat only) and serves its copy to the viewer. Some
   * catalogue links are dead or lead to a page instead of the PDF: then the user gets the original
   * link and the official page. */
  async function openForm(form: ProcedureForm) {
    setOpening(form.url);
    setFailed(null);
    try {
      const ref = await api.forms.fetch(form.url);
      openPdf({ url: `/api/forms/files/${ref.ref}`, title: form.title });
    } catch {
      setFailed(form.url);
    } finally {
      setOpening(null);
    }
  }

  /** A Word form goes to Word, tagged with this tràmit, where the add-in carries on (#106). */
  async function openWord(form: ProcedureForm) {
    setOpening(form.url);
    setFailed(null);
    setWordNote(null);
    try {
      setWordNote(t.wordDownloaded(await downloadForWord(form.url, form.title, procedureId)));
    } catch {
      setFailed(form.url);
    } finally {
      setOpening(null);
    }
  }

  // Only the modalities with steps, and only when one of them has several: else no graph, no box.
  const graphFlows = flows ? graphable(flows) : null;
  const before = detail?.related.filter((r) => r.kind === "before") ?? [];
  const after = detail?.related.filter((r) => r.kind === "after") ?? [];
  const [online, ...moreOnline] = detail?.online_urls ?? [];

  return (
    <div className="procedure">
      <button onClick={() => selectProcedure(null)}>← {t.procBack}</button>
      {error && <p className="error">{error}</p>}
      {detail && (
        <>
          <header className="proc-head">
            <h2>{detail.title}</h2>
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
          {graphFlows && <FlowGraph key={procedureId} detail={detail} flows={graphFlows} />}

          {detail.forms.length > 0 && (
            <section className="proc-section">
              <h3>{t.procForms}</h3>
              <ul className="proc-list">
                {detail.forms.map((f) => (
                  <li key={f.url}>
                    <span>
                      {f.title} <small className="muted">({f.format.toUpperCase()})</small>
                      {failed === f.url && (
                        <small className="error block">
                          {t.procFormUnavailable}{" "}
                          <a href={f.url} target="_blank" rel="noopener noreferrer">{t.procOriginalLink}</a>
                          {detail.url && (
                            <>
                              {" · "}
                              <a href={detail.url} target="_blank" rel="noopener noreferrer">{t.procOfficialPage}</a>
                            </>
                          )}
                        </small>
                      )}
                    </span>
                    {f.format === "pdf" ? (
                      <button disabled={opening !== null} onClick={() => openForm(f)}>
                        {opening === f.url ? t.procOpening : t.procOpenForm}
                      </button>
                    ) : f.format === "docx" ? (
                      <button disabled={opening !== null} onClick={() => openWord(f)} title={t.procOpenWordHint}>
                        {opening === f.url ? t.procOpening : t.procOpenWord}
                      </button>
                    ) : (
                      <a href={f.url} target="_blank" rel="noopener noreferrer">{t.procDownload}</a>
                    )}
                  </li>
                ))}
              </ul>
              {wordNote && <p className="hint">{wordNote}</p>}
            </section>
          )}

          <Related title={t.procBefore} items={before} onOpen={selectProcedure} />
          <Related title={t.procAfter} items={after} onOpen={selectProcedure} />

          {detail.forms.length === 0 && !online && detail.related.length === 0 && (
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
