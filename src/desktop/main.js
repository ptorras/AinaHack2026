// Electron shell for the Aina app (#116).
// Loads the frontend (APP_URL, default the Vite dev server) and lets official administration sites
// open inside its Workspace web view. A plain browser can't do that: GenCat and VÀLid forbid being
// framed (X-Frame-Options / CSP frame-ancestors). Here we own the browser, so for those hosts only,
// and only when they load as a frame inside our app, we drop the framing headers and relax their
// cookies so the login session survives in the frame. Everything else keeps the site's own rules.
const { app, BrowserWindow, session, shell } = require("electron");
const path = require("path");
const fs = require("fs");
const { allowEmbedding } = require("./embed");
const { registerFrameBridge } = require("./frame-bridge");

const APP_URL = process.env.APP_URL || "http://localhost:5173";
const APP_ORIGIN = new URL(APP_URL).origin;

// idCAT and other personal certificates: Chromium reads them from the macOS Keychain (not from
// Firefox's store). Prefer one issued by the AOC (idCAT); otherwise let Chromium use the first.
app.on("select-client-certificate", (event, _webContents, url, list, callback) => {
  console.log(`[cert] ${url} asks for a client certificate; ${list.length} available:`);
  list.forEach((c) => console.log(`  - ${c.subjectName} (issuer: ${c.issuerName})`));
  if (!list.length) return;
  event.preventDefault();
  const idcat = list.find((c) => /idcat|aoc|consorci administraci/i.test(`${c.issuerName} ${c.issuer?.commonName ?? ""}`));
  callback(idcat || list[0]);
});

function createWindow() {
  const win = new BrowserWindow({
    width: 1440,
    height: 900,
    title: "Aina",
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
      nodeIntegrationInSubFrames: false,
      sandbox: true,
    },
  });
  // Links that leave the app (target=_blank, "Obre en una pestanya nova") go to the default browser.
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (!url.startsWith(APP_ORIGIN)) shell.openExternal(url);
    return { action: "deny" };
  });
  win.loadURL(APP_URL);
}

// "Obre a Word" (#106): the app's own tagged Word forms are saved to Downloads and opened in Word
// right away, where the add-in carries on with the tràmit. Other downloads keep the usual dialog.
function openWordDownloads(ses) {
  ses.on("will-download", (_event, item) => {
    let url;
    try {
      url = new URL(item.getURL());
    } catch {
      return;
    }
    if (url.origin !== APP_ORIGIN || !/^\/api\/forms\/files\/[^/]+\/word$/.test(url.pathname)) return;
    const dir = app.getPath("downloads");
    const { name, ext } = path.parse(path.basename(item.getFilename()) || "formulari.docx");
    let target = path.join(dir, `${name}${ext}`);
    for (let n = 2; fs.existsSync(target); n++) target = path.join(dir, `${name} (${n})${ext}`);
    item.setSavePath(target);
    item.once("done", (_e, state) => {
      if (state === "completed") shell.openPath(target).then((err) => err && console.warn(`[word] ${err}`));
    });
  });
}

app.whenReady().then(() => {
  allowEmbedding(session.defaultSession);
  openWordDownloads(session.defaultSession);
  registerFrameBridge(APP_ORIGIN);
  createWindow();
  app.on("activate", () => BrowserWindow.getAllWindows().length === 0 && createWindow());
});
app.on("window-all-closed", () => process.platform !== "darwin" && app.quit());
