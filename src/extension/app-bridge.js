// Content script on the app's own page (the Workspace, #179). In Electron the preload gives the
// Workspace window.ainaDesktop.frameCall to reach the official site in its web view; in a plain
// browser that frame is cross-origin and out of the page's reach, so the extension does it:
//   page --postMessage {aina:"frame-call"}--> here --runtime message--> frame-bridge.js (background)
//   page <--postMessage {aina:"frame-result", ok, data, fresh, url}-- here
// Runs at document_start, before the app's scripts, so the flag below is there when they load.
(() => {
  // Same list as frame-bridge.js: the background answers only these origins anyway.
  const APPS = ["http://localhost:5173", "http://127.0.0.1:5173", "http://localhost:4173", "http://127.0.0.1:4173"];
  if (!APPS.includes(location.origin)) return;

  document.documentElement.dataset.ainaExtension = "frames";

  window.addEventListener("message", async (e) => {
    if (e.source !== window || e.origin !== location.origin) return;
    const m = e.data;
    if (m?.aina !== "frame-call") return;
    let reply;
    try {
      reply = await chrome.runtime.sendMessage({ aina: "frame-call", method: m.method, args: m.args ?? [] });
    } catch (err) {
      reply = { ok: false, error: String(err?.message || err) };
    }
    reply ??= { ok: false, error: "L'extensió no respon" };
    window.postMessage(
      { aina: "frame-result", id: m.id, ok: reply.ok, data: reply.data, fresh: reply.fresh, url: reply.url, error: reply.error },
      location.origin,
    );
  });
})();
