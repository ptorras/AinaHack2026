// Background script (Chrome service worker / Firefox event page).
// - Relays API calls from content scripts to the local app, so web pages never
//   talk to 127.0.0.1 themselves (no mixed-content or private-network issues).
// - Adds a right-click menu to open a PDF link in the extension's form viewer.

const APP = 'http://127.0.0.1:3001';

async function callApp(path, body) {
  const init = body === undefined ? {} : {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
  };
  const res = await fetch(APP + path, init);
  if (!res.ok) throw new Error(`HTTP ${res.status} for ${path}`);
  return res.json();
}

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (msg?.type !== 'api') return false;
  callApp(msg.path, msg.body)
    .then((data) => sendResponse({ ok: true, data }))
    .catch((err) => sendResponse({ ok: false, error: String(err) }));
  return true; // keep the channel open for the async response
});

function openViewer(url) {
  chrome.tabs.create({ url: chrome.runtime.getURL(`viewer.html?file=${encodeURIComponent(url)}`) });
}

chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.create({
    id: 'open-pdf',
    title: 'Open PDF in Form filler',
    contexts: ['link', 'page'],
  });
});

chrome.contextMenus.onClicked.addListener((info) => {
  if (info.menuItemId === 'open-pdf') openViewer(info.linkUrl || info.pageUrl);
});
