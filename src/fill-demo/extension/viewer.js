// PDF form viewer: renders the PDF with pdf.js (fields become real inputs),
// registers its fields with the local app and fills them with the app's values.
// Supports normal fillable PDFs (AcroForm) and XFA forms (common at GenCat).

import * as pdfjsLib from './vendor/pdf.min.mjs';

globalThis.pdfjsLib = pdfjsLib; // pdf_viewer.mjs reads the library from here
const { PDFViewer, EventBus, PDFLinkService } = await import('./vendor/pdf_viewer.mjs');
pdfjsLib.GlobalWorkerOptions.workerSrc = new URL('vendor/pdf.worker.min.mjs', location.href).href;

const APP = 'http://127.0.0.1:3001';
const POLL_MS = 1500;

const $ = (id) => document.getElementById(id);
const params = new URLSearchParams(location.search);
const basename = (url) => decodeURIComponent(new URL(url).pathname.split('/').pop() || 'form.pdf');
// The PDF being shown: a web URL (?file=…) or a local file picked by the user.
let fileUrl = params.get('file');
let docName = fileUrl ? basename(fileUrl) : null;
let formId = fileUrl ? `pdf:${fileUrl}` : null;

let pdf;              // PDFDocumentProxy
let fields = [];      // schema sent to the app, plus how to reach each field
let values = new Map();
let lastVersion = null;

function status(text, error = false) {
  $('status').textContent = text;
  $('status').className = error ? 'error' : '';
}

async function app(path, body) {
  const res = await fetch(APP + path, body === undefined ? {} : {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

function log(msg) {
  console.log('[form filler]', msg);
  app('/api/log', { source: 'pdf-viewer', msg }).catch(() => {});
}

// Local files load directly; anything else goes through the app, which avoids
// needing host permissions for every site.
function sourceUrl(url) {
  const u = new URL(url);
  if (['127.0.0.1', 'localhost'].includes(u.hostname)) return url;
  return `${APP}/api/proxy?url=${encodeURIComponent(url)}`;
}

// ------------------------------------------------------------------ extraction

async function extractAcroForm() {
  const byName = new Map();
  for (let p = 1; p <= pdf.numPages; p++) {
    const page = await pdf.getPage(p);
    for (const a of await page.getAnnotations()) {
      if (a.subtype !== 'Widget' || !a.fieldName || a.pushButton) continue;
      let f = byName.get(a.fieldName);
      if (!f) {
        f = { id: a.fieldName, label: a.alternativeText || a.fieldName, widgets: [], source: 'acro' };
        if (a.fieldType === 'Tx') f.type = a.multiLine ? 'textarea' : 'text';
        else if (a.fieldType === 'Ch') {
          f.type = 'select';
          f.options = (a.options || []).map((o) => ({ value: o.exportValue, label: o.displayValue }));
        } else if (a.checkBox) f.type = 'checkbox';
        else if (a.radioButton) { f.type = 'radio'; f.options = []; }
        else continue;
        byName.set(a.fieldName, f);
      }
      f.widgets.push({ id: a.id, buttonValue: a.buttonValue });
      if (f.type === 'radio' && a.buttonValue) f.options.push({ value: a.buttonValue, label: a.buttonValue });
    }
  }
  return [...byName.values()];
}

// Text content of an XFA HTML subtree, skipping the form controls themselves.
function xfaText(node) {
  if (!node || typeof node !== 'object' || ['input', 'textarea', 'select'].includes(node.name)) return '';
  const own = typeof node.value === 'string' ? node.value : '';
  return [own, ...(node.children || []).map(xfaText)].join(' ').replace(/\s+/g, ' ').trim();
}

function extractXfa() {
  const byKey = new Map();
  const walk = (node, parent) => {
    if (!node || typeof node !== 'object') return;
    const attrs = node.attributes || {};
    if (['input', 'textarea', 'select'].includes(node.name) && (attrs.dataId || attrs.fieldId)) {
      const key = attrs.dataId || attrs.fieldId;
      const type = node.name === 'textarea' ? 'textarea'
        : node.name === 'select' ? 'select'
          : attrs.type === 'checkbox' ? 'checkbox'
            : attrs.type === 'radio' ? 'radio' : 'text';
      // The caption is the text of the <label> that wraps the control.
      const caption = parent?.name === 'label' ? xfaText(parent) : '';
      let f = byKey.get(key);
      if (!f) {
        f = { id: key, type, label: caption || attrs['aria-label'] || attrs.title || key, domIds: [], source: 'xfa' };
        if (type === 'select') {
          f.options = (node.children || []).filter((c) => c.name === 'option')
            .map((c) => ({ value: c.attributes?.value ?? c.value, label: c.value ?? c.attributes?.value }));
        }
        if (type === 'radio') { f.options = []; f.label = attrs['aria-label'] || key; }
        if (type === 'checkbox') { f.on = attrs.xfaOn; f.off = attrs.xfaOff; }
        f.initial = attrs.value ?? (typeof node.value === 'string' ? node.value : undefined);
        byKey.set(key, f);
      }
      if (attrs.fieldId) f.domIds.push(attrs.fieldId);
      if (type === 'radio' && attrs.xfaOn) f.options.push({ value: attrs.xfaOn, label: caption || attrs.xfaOn });
    }
    for (const c of node.children || []) walk(c, node);
  };
  walk(pdf.allXfaHtml, null);
  return [...byKey.values()];
}

// ---------------------------------------------------------------------- filling

// AcroForm widgets carry data-element-id; XFA controls carry fieldid.
const domOf = (id) => document.querySelectorAll(`[data-element-id="${CSS.escape(String(id))}"]`);
const xfaDomOf = (fieldId) => document.querySelectorAll(`[fieldid="${CSS.escape(String(fieldId))}"]`);

// Write a value into pdf.js' form storage (used for saving and for pages rendered later).
function store(f, value) {
  const storage = pdf.annotationStorage;
  if (f.source === 'acro') {
    for (const w of f.widgets) {
      if (f.type === 'checkbox') storage.setValue(w.id, { value: !!value });
      else if (f.type === 'radio') storage.setValue(w.id, { value: w.buttonValue === value });
      else storage.setValue(w.id, { value: value ?? '' });
    }
  } else if (f.type === 'checkbox') {
    storage.setValue(f.id, { value: value ? f.on : f.off });
  } else {
    storage.setValue(f.id, { value: value ?? '' });
  }
}

// Update the inputs already on screen.
function showOnScreen(f, value) {
  const targets = f.source === 'acro'
    ? f.widgets.map((w) => [w, domOf(w.id)])
    : f.domIds.map((id) => [null, xfaDomOf(id)]);
  for (const [w, els] of targets) {
    for (const el of els) {
      if (f.type === 'checkbox') el.checked = !!value;
      else if (f.type === 'radio') el.checked = w ? w.buttonValue === value : el.getAttribute('xfaOn') === value;
      else if ('value' in el) el.value = value ?? '';
      el.classList.add('filled');
    }
  }
}

function applyValues() {
  for (const f of fields) if (values.has(f.id)) showOnScreen(f, values.get(f.id));
}

function fill(form) {
  values = new Map(form.fields.map((f) => [f.id, f.value]));
  let n = 0;
  for (const f of fields) {
    if (!values.has(f.id)) continue;
    store(f, values.get(f.id));
    n++;
  }
  applyValues();
  lastVersion = form.version;
  status(`${n}/${fields.length} fields filled · v${form.version}`);
}

async function poll() {
  try {
    const form = await app(`/api/form?id=${encodeURIComponent(formId)}`);
    if (form.version !== lastVersion && $('auto').checked) fill(form);
  } catch (e) {
    status(`cannot reach the app: ${e.message}`, true);
  }
}

async function download() {
  const bytes = await pdf.saveDocument();
  const name = docName.replace(/\.pdf$/i, '') + '_filled.pdf';
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([bytes], { type: 'application/pdf' }));
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 10_000);
  log(`downloaded ${name} (${bytes.length} bytes)`);
}

// ------------------------------------------------------------------------- main

// Local files: chosen with the picker or dropped on the page (extensions can't read file:// URLs).
async function openLocal(file) {
  if (!file) return;
  if (pdf) {
    // One PDF per tab: open another viewer tab for the next file.
    window.open(location.pathname, '_blank');
    return;
  }
  fileUrl = `local:${file.name}`;
  docName = file.name;
  formId = `pdf:local:${file.name}`;
  await openPdf({ data: new Uint8Array(await file.arrayBuffer()) });
}

function setUpLocalPicking() {
  $('openLocal').onclick = () => (pdf ? window.open(location.pathname, '_blank') : $('pick').click());
  $('pick').onchange = () => openLocal($('pick').files[0]).catch(fail);
  document.addEventListener('dragover', (e) => e.preventDefault());
  document.addEventListener('drop', (e) => {
    e.preventDefault();
    const file = [...e.dataTransfer.files].find((f) => /\.pdf$/i.test(f.name) || f.type === 'application/pdf');
    if (file) openLocal(file).catch(fail);
  });
}

async function main() {
  setUpLocalPicking();
  if (params.has('localtest')) {
    // Self-test of the local-file path: load bytes as if the user had picked the file.
    const url = params.get('localtest');
    const blob = await (await fetch(url)).blob();
    return openLocal(new File([blob], basename(url), { type: 'application/pdf' }));
  }
  if (!fileUrl) {
    $('hint').hidden = false;
    return status('Choose a PDF');
  }
  if (new URL(fileUrl).protocol === 'file:') {
    $('hint').hidden = false;
    fileUrl = null;
    return status('This is a file on your computer: click “Open local PDF…” or drop it here', true);
  }
  await openPdf({ url: sourceUrl(fileUrl) });
}

async function openPdf(source) {
  $('hint').hidden = true;
  $('title').textContent = docName;
  status('Loading…');
  pdf = await pdfjsLib.getDocument({
    ...source,
    enableXfa: true,
    cMapUrl: 'vendor/cmaps/',
    cMapPacked: true,
    standardFontDataUrl: 'vendor/standard_fonts/',
  }).promise;

  const eventBus = new EventBus();
  const linkService = new PDFLinkService({ eventBus });
  const viewer = new PDFViewer({ container: $('viewerContainer'), viewer: $('viewer'), eventBus, linkService });
  linkService.setViewer(viewer);
  eventBus.on('pagesinit', () => { viewer.currentScaleValue = 'page-width'; });
  // Pages render lazily; style and sync their inputs as they appear.
  eventBus.on('annotationlayerrendered', applyValues);
  eventBus.on('xfalayerrendered', applyValues);
  viewer.setDocument(pdf);
  linkService.setDocument(pdf, null);

  fields = pdf.isPureXfa ? extractXfa() : await extractAcroForm();
  const kind = pdf.isPureXfa ? 'XFA' : 'AcroForm';
  log(`opened ${fileUrl}: ${kind}, ${fields.length} fields`);
  if (params.has('selftest')) {
    log(`selftest: values in file ${fields.slice(0, 4).map((f) => `${f.id}=${JSON.stringify(f.initial)}`).join(' ')}`);
  }
  if (!fields.length) return status(`No fillable fields found (${kind})`, true);

  const schema = fields.map(({ id, type, label, options }) => ({ id, type, label, options }));
  const title = (await pdf.getMetadata().catch(() => null))?.info?.Title || $('title').textContent;
  fill(await app(`/api/form/schema?id=${encodeURIComponent(formId)}`, { kind: 'pdf', title, url: fileUrl, fields: schema }));

  $('fill').disabled = false;
  $('download').disabled = false;
  $('fill').onclick = async () => fill(await app(`/api/form?id=${encodeURIComponent(formId)}`));
  $('download').onclick = () => download().catch((e) => status(`save failed: ${e.message}`, true));
  setInterval(poll, POLL_MS);
  if (params.has('selftest')) selftest().catch((e) => log(`selftest error: ${e.stack || e}`));
}

// Self-test (open viewer.html?file=…&selftest): checks rendering, live update and saving.
async function selftest() {
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  await wait(2500);
  const onScreen = document.querySelectorAll('.filled').length;
  const layer = document.querySelector('.xfaLayer');
  if (layer) {
    const inputs = layer.querySelectorAll('input, textarea, select');
    log(`selftest xfa: layers=${document.querySelectorAll('.xfaLayer').length} inputs=${inputs.length} `
      + `withElementId=${layer.querySelectorAll('[data-element-id]').length}`);
    log(`selftest xfa: first input ${inputs[0]?.outerHTML.slice(0, 300)} parent ${inputs[0]?.parentElement?.outerHTML.slice(0, 200)}`);
    log(`selftest xfa: labels ${fields.slice(0, 8).map((f) => `${f.id}→"${f.label}"`).join(' | ')}`);
  }
  log(`selftest: ${fields.length} fields, ${onScreen} inputs highlighted on screen, types=${fields.map((f) => f.type).join(',')}`);
  const sample = fields.slice(0, 3).map((f) => `${f.id}=${JSON.stringify(values.get(f.id))}`).join(' ');
  log(`selftest: initial values ${sample}`);
  // Change one text value in the app and check the viewer picks it up by polling.
  const text = fields.find((f) => f.type === 'text' || f.type === 'textarea');
  if (text) {
    await app(`/api/form/values?id=${encodeURIComponent(formId)}`, { values: { [text.id]: 'SELFTEST VALUE' } });
    await wait(POLL_MS * 2.5);
    const shown = text.source === 'acro'
      ? [...domOf(text.widgets[0].id)].map((e) => e.value) : [...xfaDomOf(text.domIds[0])].map((e) => e.value);
    log(`selftest: after app change, ${text.id} on screen = ${JSON.stringify(shown)}`);
  }
  const bytes = await pdf.saveDocument();
  let bin = '';
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  const name = docName.replace(/\.pdf$/i, '') + '_filled.pdf';
  await app('/api/selftest', { name, data: btoa(bin) });
  log('selftest: done');
}

function fail(e) {
  status(e.message, true);
  log(`error: ${e.stack || e}`);
}

main().catch(fail);
