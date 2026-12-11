// Content script, injected on demand from the popup ("Fill the form on this page").
// Scans the page's form controls, registers them with the local app as a form
// schema, then keeps the page filled with the app's values. It never submits.

(() => {
  if (window.__formFiller) {
    window.__formFiller.rescan();
    return;
  }

  const POLL_MS = 1500;
  const SKIP_TYPES = new Set(['hidden', 'submit', 'button', 'reset', 'image', 'file', 'password']);
  const formId = `web:${location.origin}${location.pathname}`;
  let controls = new Map(); // field id -> { type, els: [...] }
  let lastVersion = null;
  let timer = null;

  function api(path, body) {
    if (!globalThis.chrome?.runtime?.sendMessage) {
      // Not running as an extension (self-test page served by the app): call the app directly.
      return fetch(path, body === undefined ? {} : {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
      }).then((r) => r.json());
    }
    return new Promise((resolve, reject) => {
      chrome.runtime.sendMessage({ type: 'api', path, body }, (res) => {
        if (chrome.runtime.lastError) return reject(new Error(chrome.runtime.lastError.message));
        if (!res?.ok) return reject(new Error(res?.error || 'no response from extension'));
        resolve(res.data);
      });
    });
  }

  const clean = (s) => (s || '').replace(/\s+/g, ' ').trim();

  function labelOf(el) {
    if (el.id) {
      const l = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (l) return clean(l.innerText);
    }
    const wrap = el.closest('label');
    if (wrap) return clean(wrap.innerText);
    const by = el.getAttribute('aria-labelledby');
    if (by) return clean(by.split(/\s+/).map((id) => document.getElementById(id)?.innerText).join(' '));
    return clean(el.getAttribute('aria-label') || el.placeholder || el.title || el.name || el.id);
  }

  // Label for a radio group: the text just before the smallest element holding all its radios.
  function groupLabel(radios) {
    let box = radios[0].parentElement;
    while (box && !radios.every((r) => box.contains(r))) box = box.parentElement;
    const prev = box?.previousElementSibling;
    return clean(prev?.innerText) || clean(box?.closest('fieldset')?.querySelector('legend')?.innerText) || radios[0].name;
  }

  function visible(el) {
    return !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length);
  }

  function scan() {
    controls = new Map();
    const fields = [];
    const radios = new Map();
    let n = 0;
    for (const el of document.querySelectorAll('input, select, textarea')) {
      const type = (el.type || '').toLowerCase();
      if (SKIP_TYPES.has(type) || el.disabled || !visible(el)) continue;
      n++;
      if (type === 'radio') {
        const key = `radio:${el.name || n}`;
        if (!radios.has(key)) radios.set(key, []);
        radios.get(key).push(el);
        continue;
      }
      const id = el.name || el.id || `field${n}`;
      let field;
      if (el.tagName === 'SELECT') {
        const options = [...el.options].filter((o) => o.value !== '').map((o) => ({ value: o.value, label: clean(o.text) }));
        field = { id, type: 'select', options };
      } else if (el.tagName === 'TEXTAREA') {
        field = { id, type: 'textarea' };
      } else if (type === 'checkbox') {
        field = { id, type: 'checkbox' };
      } else if (['date', 'email', 'tel', 'number'].includes(type)) {
        field = { id, type };
      } else {
        field = { id, type: 'text' };
      }
      field.label = labelOf(el);
      field.required = el.required;
      fields.push(field);
      controls.set(id, { type: field.type, els: [el] });
    }
    for (const [key, els] of radios) {
      const id = key.slice('radio:'.length);
      fields.push({
        id, type: 'radio', label: groupLabel(els), required: els.some((e) => e.required),
        options: els.map((r) => ({ value: r.value, label: labelOf(r) })),
      });
      controls.set(id, { type: 'radio', els });
    }
    return fields;
  }

  // Set a value the way a user would, so frameworks (React, Angular…) notice it.
  function setValue(el, value) {
    const setter = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el), 'value')?.set;
    if (setter) setter.call(el, value); else el.value = value;
    el.dispatchEvent(new Event('input', { bubbles: true }));
    el.dispatchEvent(new Event('change', { bubbles: true }));
  }

  function setChecked(el, checked) {
    if (el.checked === checked) return;
    el.checked = checked;
    el.dispatchEvent(new Event('input', { bubbles: true }));
    el.dispatchEvent(new Event('change', { bubbles: true }));
  }

  function mark(el) {
    el.style.backgroundColor = '#fff7c2';
    el.style.outline = '2px solid #f0c000';
  }

  function fill(form) {
    let filled = 0;
    for (const f of form.fields) {
      const c = controls.get(f.id);
      if (!c) continue;
      if (c.type === 'checkbox') {
        setChecked(c.els[0], !!f.value);
        mark(c.els[0].closest('label') || c.els[0]);
      } else if (c.type === 'radio') {
        for (const r of c.els) setChecked(r, r.value === f.value);
        c.els.forEach((r) => mark(r.closest('label') || r));
      } else {
        setValue(c.els[0], f.value ?? '');
        mark(c.els[0]);
      }
      filled++;
    }
    lastVersion = form.version;
    badge(`${filled} fields filled · v${form.version}`);
    if (!globalThis.chrome?.runtime?.sendMessage) {
      // Self-test page: report what the page now shows.
      const shown = [...controls].map(([id, c]) => `${id}=${JSON.stringify(
        c.type === 'radio' ? c.els.find((r) => r.checked)?.value : c.type === 'checkbox' ? c.els[0].checked : c.els[0].value)}`);
      api('/api/log', { source: 'web-selftest', msg: `v${form.version} filled ${filled}: ${shown.join(' ')}` });
    }
  }

  let badgeEl;
  function badge(text, error = false) {
    if (!badgeEl) {
      badgeEl = document.createElement('div');
      badgeEl.style.cssText = 'position:fixed;right:16px;bottom:16px;z-index:2147483647;background:#1f5eaa;color:#fff;'
        + 'font:13px system-ui,sans-serif;padding:8px 12px;border-radius:6px;box-shadow:0 2px 8px #0004;';
      const stop = document.createElement('button');
      stop.textContent = '✕';
      stop.title = 'Stop syncing';
      stop.style.cssText = 'margin-left:10px;background:none;border:0;color:#fff;cursor:pointer;font:inherit;';
      stop.onclick = () => { clearInterval(timer); badgeEl.remove(); delete window.__formFiller; };
      badgeEl.append(document.createElement('span'), stop);
      document.body.append(badgeEl);
    }
    badgeEl.style.background = error ? '#b60205' : '#1f5eaa';
    badgeEl.firstChild.textContent = `Form filler: ${text}`;
  }

  async function register() {
    const fields = scan();
    if (!fields.length) return badge('no form fields found on this page', true);
    const form = await api(`/api/form/schema?id=${encodeURIComponent(formId)}`, {
      kind: 'web', title: document.title, url: location.href, fields,
    });
    fill(form);
  }

  async function poll() {
    try {
      const form = await api(`/api/form?id=${encodeURIComponent(formId)}`);
      if (form.version !== lastVersion) fill(form);
    } catch (e) {
      badge(`cannot reach the app (${e.message})`, true);
    }
  }

  window.__formFiller = { rescan: () => register().catch((e) => badge(e.message, true)) };
  window.__formFiller.rescan();
  timer = setInterval(poll, POLL_MS);
})();
