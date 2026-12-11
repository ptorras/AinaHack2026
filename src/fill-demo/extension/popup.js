const APP = 'http://127.0.0.1:3001';
const $ = (id) => document.getElementById(id);

function openViewer(url) {
  chrome.tabs.create({ url: chrome.runtime.getURL(`viewer.html?file=${encodeURIComponent(url)}`) });
  window.close();
}

async function activeTab() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  return tab;
}

fetch(`${APP}/api/forms`)
  .then((r) => r.json())
  .then((forms) => { $('conn').textContent = `Connected to the app · ${forms.length} forms`; $('conn').className = 'ok'; })
  .catch(() => { $('conn').textContent = `App not reachable at ${APP}. Is server.py running?`; $('conn').className = 'err'; });

$('fillPage').onclick = async () => {
  const tab = await activeTab();
  try {
    await chrome.scripting.executeScript({ target: { tabId: tab.id }, files: ['content.js'] });
    window.close();
  } catch (e) {
    $('conn').textContent = `Cannot run on this page: ${e.message}`;
    $('conn').className = 'err';
  }
};

$('openPdf').onclick = async () => {
  const tab = await activeTab();
  // Firefox shows PDFs in its own viewer but keeps the PDF's URL on the tab.
  if (tab?.url && /^(https?|file):/.test(tab.url)) openViewer(tab.url);
  else { $('conn').textContent = 'This tab is not a web PDF. Paste its URL below.'; $('conn').className = 'err'; }
};

// The file picker lives in the viewer page (a popup closes as soon as a file dialog opens).
$('openLocal').onclick = () => { chrome.tabs.create({ url: chrome.runtime.getURL('viewer.html') }); window.close(); };

$('openUrl').onclick = () => { if ($('pdfUrl').value.trim()) openViewer($('pdfUrl').value.trim()); };
$('pdfUrl').onkeydown = (e) => { if (e.key === 'Enter') $('openUrl').click(); };
$('testPdf').onclick = (e) => { e.preventDefault(); openViewer(`${APP}/test/test-form.pdf`); };
