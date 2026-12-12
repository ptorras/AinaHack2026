// Runs in the app's own page only (not in the official sites' frames: nodeIntegrationInSubFrames
// is off). Gives the Workspace one door to the embedded form; main.js decides which frame it opens.
const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("ainaDesktop", {
  /** Call a frame-form.js method in the official site's frame. Resolves to { data, fresh }. */
  frameCall: (method, args = []) => ipcRenderer.invoke("aina:frame", method, args),
});
