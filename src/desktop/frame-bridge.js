// Main-process side of window.ainaDesktop.frameCall (#116): finds the official site's frame inside
// the app's window, injects frame-form.js and runs one of its methods there. Only the app's own
// top-level page may call it, and only frames of the embeddable hosts are ever touched.
const fs = require("fs");
const path = require("path");
const { ipcMain } = require("electron");
const { isEmbedHost } = require("./embed");

// Shared with the browser extension, which injects the same file into the web view's frame (#179).
const SCRIPT = fs.readFileSync(path.join(__dirname, "..", "extension", "frame-form.js"), "utf8");
const METHODS = new Set(["collectFields", "applyValues", "undo", "readValues", "focusField", "markFields", "drain"]);

function embedFrames(webContents) {
  return webContents.mainFrame.framesInSubtree.filter((f) => f !== webContents.mainFrame && isEmbedHost(f.url));
}

/** Inject when the frame's document doesn't have the script yet. True if it was (re)injected. */
async function ensureScript(frame) {
  const present = await frame.executeJavaScript("!!window.__ainaDesktopForm");
  if (!present) await frame.executeJavaScript(SCRIPT);
  return !present;
}

function registerFrameBridge(appOrigin) {
  const targets = new WeakMap(); // webContents → frame chosen by the last collectFields

  ipcMain.handle("aina:frame", async (event, method, args) => {
    const sender = event.senderFrame;
    if (!sender || sender.parent || new URL(sender.url).origin !== appOrigin) throw new Error("Not allowed");
    if (!METHODS.has(method)) throw new Error(`Unknown method ${method}`);
    const wc = event.sender;
    const call = (frame) =>
      frame.executeJavaScript(`window.__ainaDesktopForm.${method}(...${JSON.stringify(args ?? [])})`);

    if (method === "collectFields") {
      // Pick the frame with the most fields (a site can nest frames of its own).
      let best = null;
      for (const frame of embedFrames(wc)) {
        try {
          await ensureScript(frame);
          const fields = await call(frame);
          if (!best || fields.length > best.fields.length) best = { frame, fields };
        } catch (e) {
          console.warn(`[frame] ${frame.url}: ${e.message}`);
        }
      }
      if (!best) throw new Error("No official site is open in the app");
      targets.set(wc, best.frame);
      return { data: best.fields, fresh: false, url: best.frame.url };
    }

    const frame = targets.get(wc);
    if (!frame || frame.detached || !embedFrames(wc).includes(frame)) return { data: null, fresh: true };
    // A new document in the same frame (the site moved to its next step): the caller re-collects.
    const fresh = await ensureScript(frame);
    return { data: fresh && method === "drain" ? [] : await call(frame), fresh, url: frame.url };
  });
}

module.exports = { registerFrameBridge };
