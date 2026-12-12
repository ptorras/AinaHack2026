// Electron shell for the Aina app (#116).
// Loads the frontend (APP_URL, default the Vite dev server) and lets official administration sites
// open inside its Workspace web view. A plain browser can't do that: GenCat and VÀLid forbid being
// framed (X-Frame-Options / CSP frame-ancestors). Here we own the browser, so for those hosts only,
// and only when they load as a frame inside our app, we drop the framing headers and relax their
// cookies so the login session survives in the frame. Everything else keeps the site's own rules.
const { app, BrowserWindow, Menu, MenuItem, session, shell } = require("electron");
const path = require("path");
const fs = require("fs");
const { allowEmbedding, isEmbedHost } = require("./embed");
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
  // Links that leave the app (target=_blank, "Obre en una pestanya nova"): official sites open in an
  // app window, which shares this session (the login done in the frame, the idCAT certificate), so
  // e.g. eSocial's own area with the saved drafts can be reached. Anything else goes to the default
  // browser.
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (isEmbedHost(url)) {
      return {
        action: "allow",
        overrideBrowserWindowOptions: {
          width: 1200,
          height: 860,
          webPreferences: { contextIsolation: true, nodeIntegration: false, sandbox: true },
        },
      };
    }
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

// `FRESH=1 make desktop` (AINA_FRESH): start from a clean browser profile, as for a demo take. Wipes
// what earlier runs left in the web view: cookies and logins of the official sites, their
// localStorage and form state, the app's own open tabs and the HTTP cache.
async function wipeProfile(ses) {
  await ses.clearStorageData();
  await ses.clearCache();
  await ses.clearAuthCache();
  console.log("[fresh] browser profile cleared");
}

// A window of its own on an official site, on the app's session (its logins, the idCAT certificate).
function openSiteWindow(url) {
  const win = new BrowserWindow({
    width: 1200,
    height: 860,
    webPreferences: { contextIsolation: true, nodeIntegration: false, sandbox: true },
  });
  win.loadURL(url);
}

// Debug menu in the menu bar (not in the page, so it never shows in a recording): opens eSocial's
// login, e.g. to reach the drafts it keeps for the signed-in person.
function addDebugMenu() {
  const menu = Menu.getApplicationMenu() || new Menu();
  menu.append(
    new MenuItem({
      label: "Debug",
      submenu: [
        {
          label: "Obre eSocial (login)",
          accelerator: "CmdOrCtrl+Shift+E",
          click: () => openSiteWindow("https://ciutada.esocial.gencat.cat/login"),
        },
      ],
    }),
  );
  Menu.setApplicationMenu(menu);
}

app.whenReady().then(async () => {
  if (process.env.AINA_FRESH) await wipeProfile(session.defaultSession);
  allowEmbedding(session.defaultSession);
  openWordDownloads(session.defaultSession);
  registerFrameBridge(APP_ORIGIN);
  addDebugMenu();
  createWindow();
  app.on("activate", () => BrowserWindow.getAllWindows().length === 0 && createWindow());
});
// `make desktop-full` sets AINA_QUIT_ON_CLOSE so closing the window also stops the backend and frontend.
app.on("window-all-closed", () => (process.platform !== "darwin" || process.env.AINA_QUIT_ON_CLOSE) && app.quit());
