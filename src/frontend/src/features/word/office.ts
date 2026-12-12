// Office.js for the Word add-in (#106), loaded only when the app runs as the task pane
// (?host=word). There is no npm package for the runtime (it must come from Microsoft's CDN) and
// the app does not need its types elsewhere, so the API is typed loosely here.
/* eslint-disable @typescript-eslint/no-explicit-any */
export type OfficeApi = any;

declare global {
  interface Window {
    Office?: OfficeApi;
    Word?: OfficeApi;
  }
}

const OFFICE_JS = "https://appsforoffice.microsoft.com/lib/1/hosted/office.js";

let loading: Promise<{ Office: OfficeApi; Word: OfficeApi }> | null = null;

/** Load Office.js and wait for Word. Rejects outside Word (e.g. the page opened in a browser). */
export function loadWord(): Promise<{ Office: OfficeApi; Word: OfficeApi }> {
  loading ??= (async () => {
    // Office.js replaces history.pushState / replaceState with null in some hosts; the app (and
    // React Router-less code like WorkspaceTab) calls them, so keep the originals.
    const { pushState, replaceState } = window.history;
    await new Promise<void>((resolve, reject) => {
      const s = document.createElement("script");
      s.src = OFFICE_JS;
      s.onload = () => resolve();
      s.onerror = () => reject(new Error("No s'ha pogut carregar Office.js"));
      document.head.appendChild(s);
    });
    window.history.pushState ??= pushState;
    window.history.replaceState ??= replaceState;
    const info = await window.Office.onReady();
    if (info.host !== window.Office.HostType.Word) throw new Error("not-word");
    return { Office: window.Office, Word: window.Word };
  })();
  return loading;
}

/** Open a link in the user's browser (the task pane cannot show PDFs or official sites). */
export function openInBrowser(url: string) {
  const abs = new URL(url, location.href).href;
  const ui = window.Office?.context?.ui;
  try {
    if (ui?.openBrowserWindow) return ui.openBrowserWindow(abs);
  } catch {
    // fall through to window.open
  }
  window.open(abs, "_blank", "noopener");
}

/** Ask Word to open this pane again whenever this document is opened (saved with the document). */
export function autoShowWithDocument(Office: OfficeApi) {
  const settings = Office?.context?.document?.settings;
  if (!settings || settings.get("Office.AutoShowTaskpaneWithDocument")) return;
  settings.set("Office.AutoShowTaskpaneWithDocument", true);
  settings.saveAsync?.(() => undefined);
}
