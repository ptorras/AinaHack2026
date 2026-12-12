// Side panel / sidebar (#105): hosts the app's assistant (/embed?host=parent, #104) and is its
// FormHost: each call goes to content.js on the active tab. Protocol: src/shared/form-host.d.ts.
// Values typed in the assistant go only to the page; values read from the page go only to the
// assistant (trusted side, for statuses). Nothing here talks to the backend.
// The frontend dev server (make dev); `sidepanel.html?app=…` points at another one.
const APP = new URLSearchParams(location.search).get("app") || "http://localhost:5173";
const frame = document.getElementById("aina");
const status = document.getElementById("status");
let tabId = null; // the tab the assistant is working on

frame.src = `${APP}/embed?host=parent`;
const toEmbed = (m) => frame.contentWindow?.postMessage(m, APP);

async function activeTab() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab?.id) throw new Error("No hi ha cap pestanya activa");
  return tab;
}

async function send(msg) {
  const tab = await activeTab();
  tabId = tab.id;
  try {
    await chrome.scripting.executeScript({ target: { tabId: tab.id }, files: ["content.js"] });
  } catch (e) {
    throw new Error(
      "No puc llegir aquesta pàgina. Funciona a les pàgines de gencat.cat i localhost; " +
        "per a altres, fes clic a la icona d'Aina en aquesta pestanya. (" + (e.message || e) + ")",
    );
  }
  const reply = await chrome.tabs.sendMessage(tab.id, msg);
  if (!reply?.ok) throw new Error(reply?.error || "La pàgina no respon");
  return reply.data;
}

const host = {
  async info() {
    const tab = await activeTab();
    return { title: tab.title || tab.url, kind: "web", ref: tab.url };
  },
  async collectFields() {
    const fields = await send({ type: "collect" });
    await send({ type: "watch" }); // report the user's edits and focus from now on
    return fields;
  },
  applyValues: (values, options) => send({ type: "apply", values, merge: !!options?.merge }),
  undo: () => send({ type: "undo" }),
  readValues: (ids) => send({ type: "read", ids }),
  focusField: (id, options) => send({ type: "focus", id, focus: !!options?.focus }),
};

window.addEventListener("message", async (e) => {
  if (e.source !== frame.contentWindow || e.origin !== APP) return;
  const m = e.data;
  if (m?.aina === "embed-ready") return toEmbed({ aina: "host-hello" });
  if (m?.aina !== "host-call" || !(m.method in host)) return;
  try {
    toEmbed({ aina: "host-result", id: m.id, ok: true, data: await host[m.method](...(m.args || [])) });
  } catch (err) {
    toEmbed({ aina: "host-result", id: m.id, ok: false, error: String(err.message || err) });
  }
});

// The user's edits and focus on the page → the assistant.
chrome.runtime.onMessage.addListener((msg, sender) => {
  if (msg?.aina === "page-event" && sender.tab?.id === tabId) {
    toEmbed({ aina: "host-event", event: msg.event, fieldId: msg.fieldId });
  }
});

// Another tab, or a new page in this one: the assistant collects the fields again.
const changed = () => toEmbed({ aina: "host-event", event: "changed" });
chrome.tabs.onActivated.addListener(changed);
chrome.tabs.onUpdated.addListener((id, info) => id === tabId && info.status === "complete" && changed());

// The app isn't running: say so instead of an empty panel.
fetch(`${APP}/embed`, { method: "HEAD" }).catch(() => {
  status.textContent = `No trobo l'aplicació a ${APP}. Engega-la amb "make dev" i torna a obrir el panell.`;
  frame.hidden = true;
});
