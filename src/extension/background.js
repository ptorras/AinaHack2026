// Background (service worker in Chrome, event page in Firefox): opens the assistant panel (#105).
// The panel itself (sidepanel.js) does the work: it embeds the app's /embed page and relays its
// calls to the content script on the active tab.
// The vault fill flow (popup, consent, fill-values, #29) is on hold until the RAG vault (#26).

// Chrome: the toolbar button opens the side panel.
chrome.sidePanel?.setPanelBehavior({ openPanelOnActionClick: true }).catch(() => undefined);

// Firefox: no side panel API; the toolbar button toggles the sidebar instead.
if (globalThis.browser?.sidebarAction) {
  chrome.action.onClicked.addListener(() => browser.sidebarAction.toggle());
}
