// TEMPORARY demo (#50): renders the procedure cards attached to the canned chat answer.
import { t } from "../../i18n/ca";
import { useWorkspace } from "../../state/workspace";
import type { DemoProcedure } from "./demoAnswer";

const KIND_LABEL = { web: "Web", pdf: "PDF", docx: "Word" } as const;

export function DemoCards({ procedures }: { procedures: DemoProcedure[] }) {
  const openPdf = useWorkspace((s) => s.openPdf);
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
                o.viewer ? (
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
          </div>
        </div>
      ))}
    </div>
  );
}
