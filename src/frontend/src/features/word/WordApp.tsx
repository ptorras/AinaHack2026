// The app as Word's task pane (#106, `?host=word`). Word itself is the form viewer, so the pane is
// the app's side column plus the rest of the app in tabs: Assistent (the same chat / fields panel
// as beside the PDF viewer), Tràmit (the procedure the document belongs to) and Dipòsit (the
// vault). One document is one tràmit session: no tràmit tabs. PDFs and official pages have no
// viewer here and open in the browser, so the Word document stays the open form.
import { useEffect, useState } from "react";
import { t } from "../../i18n/ca";
import { setOutsideOpener, useWorkspace } from "../../state/workspace";
import { SidePanel } from "../side/SidePanel";
import { VaultTab } from "../vault/VaultTab";
import { ProcedureBrowser } from "../workspace/ProcedureBrowser";
import { ProcedureView } from "../workspace/ProcedureView";
import { openInBrowser } from "./office";
import { WordDocument } from "./WordDocument";

type WordTab = "assistant" | "tramit" | "vault";

export default function WordApp() {
  const [tab, setTab] = useState<WordTab>("assistant");
  const procedureId = useWorkspace((s) => s.procedureId);
  // A procedure opened from the chat while another tab shows: mark the Tràmit tab.
  const [seen, setSeen] = useState<string | null>(null);
  useEffect(() => {
    if (tab === "tramit") setSeen(procedureId);
  }, [tab, procedureId]);
  // The document's own tràmit, opened at start, is not news.
  const docProcedure = useWorkspace((s) => s.word?.procedureId ?? null);
  const fresh = procedureId !== null && procedureId !== seen && procedureId !== docProcedure;

  useEffect(() => {
    setOutsideOpener((what) => {
      if ("web" in what) openInBrowser(what.web.url);
      else if ("url" in what.pdf) openInBrowser(`/?pdf=${encodeURIComponent(what.pdf.url)}`);
      return true;
    });
    return () => setOutsideOpener(null);
  }, []);

  const tabButton = (id: WordTab, label: string, badge = false) => (
    <button className={tab === id ? "active" : ""} onClick={() => setTab(id)}>
      {label}
      {badge && <span className="side-badge">{t.wordTramitNew}</span>}
    </button>
  );

  return (
    <div className="app word-app">
      <WordDocument />
      <nav className="tabs">
        {tabButton("assistant", t.wordTabAssistant)}
        {tabButton("tramit", t.wordTabTramit, fresh)}
        {tabButton("vault", t.wordTabVault)}
      </nav>
      <section className="word-body" hidden={tab !== "assistant"}>
        <SidePanel />
      </section>
      <section className="tab-body" hidden={tab !== "tramit"}>
        {procedureId ? <ProcedureView procedureId={procedureId} /> : <ProcedureBrowser />}
      </section>
      {tab === "vault" && (
        <section className="tab-body">
          <VaultTab />
        </section>
      )}
    </div>
  );
}
