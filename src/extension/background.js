// Service worker: the only part of the extension that talks to the backend.
// Flow (design/architecture.md, "Extension ↔ backend"):
//   popup "Analitza" → inject content.js → collect FormField[] → POST /api/forms/map → FillPlan
//   popup shows the plan, user approves → POST /api/forms/consent → token
//   → POST /api/extension/fill-values (X-Extension-Token) → values → content.js writes the DOM.
import "./frame-bridge.js"; // the Workspace web view's form, in a plain browser (#179)

const API = "http://localhost:8000/api";

async function token() {
  return (await chrome.storage.local.get("extensionToken")).extensionToken;
}

async function call(path, body) {
  const res = await fetch(`${API}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Extension-Token": (await token()) ?? "" },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`${res.status} ${await res.text()}`);
  return res.json();
}

chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
  if (msg?.aina) return false; // frame-bridge.js answers those
  // TODO(extension issue): handle "pair", "analyse", "approve" messages from the popup.
  (async () => {
    switch (msg.type) {
      case "map":
        return call("/forms/map", { form: { kind: "web", ref: msg.url }, fields: msg.fields });
      default:
        throw new Error(`Unknown message ${msg.type}`);
    }
  })().then((data) => reply({ ok: true, data }), (e) => reply({ ok: false, error: String(e) }));
  return true;
});
