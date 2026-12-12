// TEMPORARY demo (#50): renders the procedure cards attached to the canned chat answer.
import { useState } from "react";
import { api } from "../../api/client";
import { t } from "../../i18n/ca";
import { useWorkspace } from "../../state/workspace";
import type { DemoProcedure } from "./demoAnswer";
import { downloadForWord } from "../word/openInWord";

const KIND_LABEL = { web: "Web", pdf: "PDF", docx: "Word" } as const;

/** Fetch a demo file, upload it, let the backend list its fields, and show the plan (#64). */
async function analyse(href: string, openMapping: ReturnType<typeof useWorkspace.getState>["openMapping"]) {
  const title = href.split("/").pop()!;
  const blob = await fetch(href).then((r) => {
    if (!r.ok) throw new Error(`${r.status} ${href}`);
    return r.blob();
  });
  const form = await api.forms.upload(blob, title);
  openMapping({ title, form, fields: await api.forms.inspect(form) });
}

export function DemoCards({ procedures }: { procedures: DemoProcedure[] }) {
  const openPdf = useWorkspace((s) => s.openPdf);
  const openWeb = useWorkspace((s) => s.openWeb);
  const openMapping = useWorkspace((s) => s.openMapping);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);

  function word(href: string, title: string) {
    setBusy(`${href}#word`);
    setError(null);
    downloadForWord(href, title, null)
      .then((name) => setNote(t.wordDownloaded(name)), (e) => setError(String(e.message ?? e)))
      .finally(() => setBusy(null));
  }

  function run(href: string) {
    setBusy(href);
    setError(null);
    analyse(href, openMapping)
      .catch((e) => setError(`${t.mapError}: ${e.message ?? e}`))
      .finally(() => setBusy(null));
  }

  return (
    <div className="demo-cards">
      {procedures.map((p) => (
        <div key={p.title} className="demo-card">
          <strong>{p.title}</strong>
          <p>{p.description}</p>
          {p.page && (
            <a href={p.page} target="_blank" rel="noreferrer">
              Fitxa del tràmit ↗
            </a>
          )}
          <div className="demo-form">
            <span className={`demo-kind demo-kind-${p.form.kind}`}>{KIND_LABEL[p.form.kind]}</span>{" "}
            <strong>{p.form.title}</strong>
            <small>{p.form.note}</small>
            <div className="demo-actions">
              {p.form.open.map((o) =>
                o.word ? (
                  <button key={`${o.href}#word`} className="demo-button" disabled={busy !== null} onClick={() => word(o.href, p.form.title)}
                    title={t.procOpenWordHint}>
                    {busy === `${o.href}#word` ? t.procOpening : o.label}
                  </button>
                ) : o.analyse ? (
                  <button key={`${o.href}#analyse`} className="demo-button" disabled={busy !== null} onClick={() => run(o.href)}>
                    {busy === o.href ? t.mapAnalysing : o.label}
                  </button>
                ) : o.embed ? (
                  <button key={`${o.href}#embed`} className="demo-button" onClick={() => openWeb({ url: o.href, title: o.label })}>
                    🧪 {o.label}
                  </button>
                ) : o.viewer ? (
                  <button
                    key={o.href}
                    className="demo-button"
                    onClick={() => openPdf({ url: o.href, title: o.href.split("/").pop()! })}
                  >
                    {o.label}: {t.pdfOpenInViewer}
                  </button>
                ) : (
                  <a key={o.href} className="demo-button" href={o.href} target="_blank" rel="noreferrer">
                    {o.label}
                  </a>
                ),
              )}
              {p.form.source && (
                <a href={p.form.source} target="_blank" rel="noreferrer">
                  Original ↗
                </a>
              )}
            </div>
            {error && busy === null && p.form.open.some((o) => o.analyse || o.word) && <small className="error">{error}</small>}
            {note && p.form.open.some((o) => o.word) && <small className="hint">{note}</small>}
          </div>
        </div>
      ))}
    </div>
  );
}
