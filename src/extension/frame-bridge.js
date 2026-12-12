// The extension's side of the Workspace web view (#179): what src/desktop/frame-bridge.js does in
// Electron, for a plain browser. app-bridge.js relays the app page's frameCall(method, args) here;
// this finds the site's frame inside that tab, injects frame-form.js (the same file Electron uses)
// and runs the method there. Replies { data, fresh, url } like Electron's bridge.
//
// Only the app's own top-level page may call it, and only frames inside that page's tab are
// touched. Values read from the page go back to the app's trusted side only, never to the agent.

const APPS = new Set(["http://localhost:5173", "http://127.0.0.1:5173", "http://localhost:4173", "http://127.0.0.1:4173"]);
const METHODS = new Set(["collectFields", "applyValues", "undo", "readValues", "focusField", "markFields", "drain"]);

const targets = new Map(); // tabId → frameId chosen by the last collectFields

// Runs inside the frame, in the extension's isolated world (where frame-form.js put its object).
async function callForm(method, args) {
  const form = window.__ainaDesktopForm;
  if (!form) return { missing: true };
  try {
    return { ok: true, data: await form[method](...args) };
  } catch (e) {
    return { ok: false, error: String(e?.message || e) };
  }
}

/** Run one method in one frame, injecting frame-form.js first if its document doesn't have it. */
async function run(tabId, frameId, method, args) {
  const exec = (details) => chrome.scripting.executeScript({ target: { tabId, frameIds: [frameId] }, ...details });
  let [r] = await exec({ func: callForm, args: [method, args] });
  let fresh = false;
  if (r?.result?.missing) {
    // A new document in that frame (first call, or the site moved to its next step).
    fresh = true;
    await exec({ files: ["frame-form.js"] });
    [r] = await exec({ func: callForm, args: [method, args] });
  }
  const out = r?.result;
  if (!out?.ok) throw new Error(out?.error || r?.error?.message || "La pàgina no respon");
  return { data: out.data, fresh };
}

const siteFrames = async (tabId) =>
  ((await chrome.webNavigation.getAllFrames({ tabId })) ?? []).filter(
    (f) => f.frameId !== 0 && /^https?:/.test(f.url),
  );

async function frameCall(tabId, method, args) {
  if (method === "collectFields") {
    // Pick the frame with the most fields (a site can nest frames of its own).
    let best = null;
    let lastError = null;
    for (const f of await siteFrames(tabId)) {
      try {
        const { data } = await run(tabId, f.frameId, method, args);
        if (!best || data.length > best.fields.length) best = { frameId: f.frameId, url: f.url, fields: data };
      } catch (e) {
        lastError = e;
        console.warn(`[aina frame] ${f.url}: ${e.message}`);
      }
    }
    if (!best) {
      throw new Error(
        lastError
          ? `L'extensió no pot llegir el web obert: ${lastError.message}`
          : "No hi ha cap web obert dins l'app (si surt un error al marc, aquest web no es deixa incrustar: fes servir l'app d'escriptori)",
      );
    }
    targets.set(tabId, best.frameId);
    return { data: best.fields, fresh: false, url: best.url };
  }

  const frameId = targets.get(tabId);
  const frame = frameId === undefined ? null : (await siteFrames(tabId)).find((f) => f.frameId === frameId);
  // The frame is gone (or the background restarted and forgot it): the app collects again.
  if (!frame) return { data: null, fresh: true };
  const { data, fresh } = await run(tabId, frameId, method, args);
  // On a new document the app collects again; its queued edits belong to the old one.
  return { data: fresh && method === "drain" ? [] : data, fresh, url: frame.url };
}

chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  if (msg?.aina !== "frame-call") return false;
  const tabId = sender.tab?.id;
  let origin = null;
  try {
    origin = new URL(sender.url).origin;
  } catch {
    // no url: refused below
  }
  if (tabId === undefined || sender.frameId !== 0 || !APPS.has(origin)) {
    reply({ ok: false, error: "Not allowed" });
    return false;
  }
  if (!METHODS.has(msg.method)) {
    reply({ ok: false, error: `Unknown method ${msg.method}` });
    return false;
  }
  frameCall(tabId, msg.method, Array.isArray(msg.args) ? msg.args : []).then(
    (r) => reply({ ok: true, ...r }),
    (e) => reply({ ok: false, error: String(e?.message || e) }),
  );
  return true; // reply comes asynchronously
});

chrome.tabs.onRemoved.addListener((tabId) => targets.delete(tabId));
