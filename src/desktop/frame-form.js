// Injected by main.js into an official site's frame inside the app (#116), to read and fill its form.
// Same job and field shape as the extension's content.js (FormHost, src/shared/form-host.d.ts in
// #104), plus what GenCat's pages need: their forms are web components, so this walks shadow roots.
//
// It describes the controls (labels, names, nearby text) and NEVER reports their values to the
// agent: readValues() goes back to the app's trusted side only. Safe to inject more than once.
// Exposed as window.__ainaDesktopForm; main.js calls its methods with executeJavaScript.
(() => {
  if (window.__ainaDesktopForm) return;

  const SKIP_TYPES = new Set(["hidden", "submit", "button", "reset", "image", "file", "password"]);
  const TRUTHY = new Set(["true", "1", "yes", "y", "on", "sí", "si", "x", "checked"]);
  const CONTEXT_MAX = 200;
  const HIGHLIGHT = { backgroundColor: "#e8f6ec", outline: "2px solid #3c9a5f" };
  const MARK_SHADOW = {
    missing: "0 0 0 2px #d93025, 0 0 0 5px rgba(217,48,37,0.15)",
    optional: "0 0 0 2px rgba(224,123,0,0.6), 0 0 0 5px rgba(224,123,0,0.12)",
    done: "0 0 0 2px #3c9a5f, 0 0 0 5px rgba(60,154,95,0.15)",
  };

  let controls = new Map(); // field_id → { type, els, options }
  let byElement = new WeakMap(); // element → field_id (for the user's own input / focus events)
  let snapshot = []; // [{ el, target, value?, checked?, style }] since the last non-merge apply
  let events = []; // [{ event: "input" | "focus", fieldId }] until the app drains them
  let applying = false;
  let marked = new Map(); // field_id → [{ target, before }]: the persistent marks (markFields)
  let autoId = 0;
  let collected = null; // signature of the fields of the last collectFields (the current step)
  let pending = null; // a different signature seen once: reported if the next drain sees it too

  const clean = (s) => (s || "").replace(/\s+/g, " ").trim();
  const visible = (el) => !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length);
  const hostOf = (el) => el.getRootNode()?.host || null;

  // Every element, in document order, descending into open shadow roots.
  function* deep(root) {
    for (const el of root.querySelectorAll("*")) {
      yield el;
      if (el.shadowRoot) yield* deep(el.shadowRoot);
    }
  }

  function labelIn(el) {
    const root = el.getRootNode();
    if (el.id && root.querySelector) {
      const l = root.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (l) return clean(l.innerText);
    }
    const wrap = el.closest("label");
    if (wrap) return clean(wrap.innerText);
    const by = el.getAttribute("aria-labelledby");
    if (by && root.getElementById) {
      const text = clean(by.split(/\s+/).map((id) => root.getElementById(id)?.innerText).join(" "));
      if (text) return text;
    }
    return clean(el.getAttribute("aria-label") || el.getAttribute("label") || el.placeholder || el.title);
  }

  // A control inside a web component is often labelled on the component itself (<x-input label=…>).
  function labelOf(el) {
    for (let node = el; node; node = hostOf(node)) {
      const text = labelIn(node);
      if (text) return text;
    }
    return clean(el.name || el.id);
  }

  function groupLabel(radios) {
    let box = radios[0].parentElement;
    while (box && !radios.every((r) => box.contains(r))) box = box.parentElement;
    return (
      clean(box?.closest("fieldset")?.querySelector("legend")?.innerText) ||
      clean(box?.previousElementSibling?.innerText) ||
      labelOf(hostOf(radios[0]) || radios[0]) ||
      radios[0].name
    );
  }

  function precedingHeading(el) {
    let light = el;
    while (hostOf(light)) light = hostOf(light); // XPath only sees the light DOM
    const xp = "preceding::*[self::h1 or self::h2 or self::h3 or self::h4 or self::h5 or self::h6][1]";
    return document.evaluate(xp, light, null, XPathResult.FIRST_ORDERED_NODE_TYPE, null).singleNodeValue;
  }

  function contextOf(el, label) {
    const parts = [];
    for (let node = el; node; node = hostOf(node)) {
      const legend = node.closest("fieldset")?.querySelector("legend");
      if (legend) parts.push(clean(legend.innerText));
      for (const a of ["hint", "helper-text", "help", "description"]) parts.push(clean(node.getAttribute?.(a)));
    }
    const heading = precedingHeading(el);
    if (heading) parts.push(clean(heading.innerText));
    const described = el.getAttribute("aria-describedby");
    const root = el.getRootNode();
    if (described && root.getElementById) {
      for (const id of described.split(/\s+/)) parts.push(clean(root.getElementById(id)?.innerText));
    }
    if (el.placeholder && el.placeholder !== label) parts.push(clean(el.placeholder));
    return [...new Set(parts.filter((p) => p && p !== label))].join(" · ").slice(0, CONTEXT_MAX);
  }

  // Stable id: own id or name, prefixed by the shadow host's id when inside a component (inner
  // inputs are often all called "input"); else a generated id kept on the element.
  function ownId(el) {
    if (el.id || el.getAttribute?.("name")) return el.id || el.getAttribute("name");
    if (!el.dataset.ainaId) el.dataset.ainaId = `aina-${++autoId}`;
    return el.dataset.ainaId;
  }
  function baseId(el) {
    const host = hostOf(el);
    if (!host) return ownId(el);
    const own = el.id || el.getAttribute("name");
    return own ? `${baseId(host)}/${own}` : baseId(host);
  }

  function unique(id, used) {
    while (used.has(id)) id = `${id}~`;
    used.add(id);
    return id;
  }

  function fieldType(el) {
    const type = (el.type || "").toLowerCase();
    if (el.tagName === "SELECT") return "select";
    if (type === "checkbox") return "checkbox";
    if (type === "date" || type === "datetime-local") return "date";
    if (type === "number" || type === "range") return "number";
    return "text";
  }

  function eligible(el) {
    if (!/^(INPUT|SELECT|TEXTAREA)$/.test(el.tagName)) return false;
    return !SKIP_TYPES.has((el.type || "").toLowerCase()) && !el.disabled && visible(el);
  }

  // Which controls the page shows right now. Multi-step sites often swap steps in place (same
  // document, same address), so this is how the app notices "Següent" (#194).
  function signature() {
    const ids = [];
    for (const el of deep(document)) if (eligible(el)) ids.push(el.type === "radio" ? `r:${el.name}` : baseId(el));
    return [...new Set(ids)].join("|");
  }

  function collectFields() {
    collected = signature();
    pending = null;
    controls = new Map();
    byElement = new WeakMap();
    const fields = [];
    const used = new Set();
    const radios = new Map();
    for (const el of deep(document)) {
      if (!eligible(el)) continue;
      const type = (el.type || "").toLowerCase();
      if (type === "radio") {
        const key = `${baseId(hostOf(el) || document.body)}|${el.name || `__radio_${radios.size}`}`;
        if (!radios.has(key)) {
          radios.set(key, []);
          fields.push({ __radio: key });
        }
        radios.get(key).push(el);
        continue;
      }
      const id = unique(baseId(el), used);
      const label = labelOf(el);
      const field = { field_id: id, label, field_type: fieldType(el), context: contextOf(el, label), options: null, required: el.required || el.getAttribute("aria-required") === "true" };
      let options = null;
      if (field.field_type === "select") {
        options = [...el.options].filter((o) => o.value !== "").map((o) => ({ value: o.value, label: clean(o.text) }));
        field.options = options.map((o) => o.label || o.value);
      }
      fields.push(field);
      controls.set(id, { type: field.field_type, els: [el], options });
      byElement.set(el, id);
    }
    return fields.map((f) => {
      if (!f.__radio) return f;
      const els = radios.get(f.__radio);
      const id = unique(els[0].name || baseId(els[0]), used);
      const label = groupLabel(els);
      const options = els.map((r) => ({ value: r.value, label: labelIn(r) || r.value }));
      controls.set(id, { type: "radio", els, options });
      for (const r of els) byElement.set(r, id);
      return { field_id: id, label, field_type: "radio", context: contextOf(els[0], label), options: options.map((o) => o.label), required: els.some((el) => el.required) };
    });
  }

  function control(id) {
    if (!controls.has(id)) collectFields();
    const c = controls.get(id);
    return c && c.els.every((el) => el.isConnected) ? c : null;
  }

  // Set a value the way a user would, so the page's framework notices it.
  function fire(el) {
    el.dispatchEvent(new Event("input", { bubbles: true, composed: true }));
    el.dispatchEvent(new Event("change", { bubbles: true, composed: true }));
  }
  function setValue(el, value) {
    const setter = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el), "value")?.set;
    if (setter) setter.call(el, value);
    else el.value = value;
    fire(el);
  }
  function setChecked(el, checked) {
    if (el.checked === checked) return;
    el.checked = checked;
    fire(el);
  }
  function matchOption(options, value) {
    const v = clean(String(value)).toLowerCase();
    return options.find((o) => o.value.toLowerCase() === v || o.label.toLowerCase() === v);
  }

  // Keep each element's state from before our first write, so undo restores the original page.
  function remember(el, target) {
    if (snapshot.some((e) => e.el === el)) return;
    const box = el.type === "checkbox" || el.type === "radio";
    snapshot.push({
      el,
      target,
      value: box ? undefined : el.value,
      checked: box ? el.checked : undefined,
      style: { backgroundColor: target.style.backgroundColor, outline: target.style.outline },
    });
  }

  function applyValues(values, options = {}) {
    if (!options.merge) undo();
    const result = { applied: [], missing: [], invalid: [] };
    applying = true;
    try {
      for (const [id, value] of Object.entries(values || {})) {
        const c = control(id);
        if (!c) {
          result.missing.push(id);
          continue;
        }
        if (c.type === "radio" || c.type === "select") {
          const opt = matchOption(c.options, value);
          if (!opt) {
            result.invalid.push({ id, reason: `not one of: ${c.options.map((o) => o.label || o.value).join(", ")}` });
            continue;
          }
          if (c.type === "radio") {
            for (const r of c.els) {
              const target = r.closest("label") || r;
              remember(r, target);
              setChecked(r, r.value === opt.value);
              Object.assign(target.style, HIGHLIGHT);
            }
          } else {
            remember(c.els[0], c.els[0]);
            setValue(c.els[0], opt.value);
            Object.assign(c.els[0].style, HIGHLIGHT);
          }
        } else if (c.type === "checkbox") {
          const el = c.els[0];
          const target = el.closest("label") || el;
          remember(el, target);
          setChecked(el, TRUTHY.has(clean(String(value)).toLowerCase()));
          Object.assign(target.style, HIGHLIGHT);
        } else {
          remember(c.els[0], c.els[0]);
          setValue(c.els[0], String(value ?? ""));
          Object.assign(c.els[0].style, HIGHLIGHT);
        }
        result.applied.push(id);
      }
    } finally {
      applying = false;
    }
    return result;
  }

  function undo() {
    if (!snapshot.length) return { restored: 0 };
    applying = true;
    try {
      for (const e of [...snapshot].reverse()) {
        if (!e.el.isConnected) continue;
        if (e.checked !== undefined) setChecked(e.el, e.checked);
        else setValue(e.el, e.value);
        Object.assign(e.target.style, e.style);
      }
    } finally {
      applying = false;
    }
    const restored = new Set(snapshot.map((e) => e.el)).size;
    snapshot = [];
    return { restored };
  }

  function readValues(fieldIds) {
    if (!controls.size) collectFields();
    const out = {};
    for (const id of fieldIds || [...controls.keys()]) {
      const c = control(id);
      if (!c) continue;
      let v = "";
      if (c.type === "radio") v = c.options[c.els.findIndex((r) => r.checked)]?.label ?? "";
      else if (c.type === "checkbox") v = c.els[0].checked ? "true" : "";
      else if (c.type === "select") v = c.options.find((o) => o.value === c.els[0].value)?.label ?? c.els[0].value;
      else v = c.els[0].value;
      if (v) out[id] = v;
    }
    return out;
  }

  function focusField(id, options = {}) {
    const c = control(id);
    if (!c) return false;
    const el = c.els[0];
    el.scrollIntoView({ block: "center", behavior: "smooth" });
    const target = el.closest("label") || el;
    const before = target.style.outline;
    target.style.outline = "3px solid #2f6fdf";
    setTimeout(() => (target.style.outline = before), 1500);
    if (options.focus) el.focus({ preventScroll: true });
    return true;
  }

  // Persistent marks { field_id: "missing" | "optional" | "done" }, as a box-shadow so they never fight
  // the fill highlight or the focus outline. Replaces the previous set. (A box-shadow cannot be dashed:
  // optional is a fainter orange ring.)
  function markFields(byId) {
    for (const marks of marked.values()) for (const m of marks) m.target.style.boxShadow = m.before;
    marked = new Map();
    for (const [id, mark] of Object.entries(byId || {})) {
      const c = control(id);
      if (!c || !MARK_SHADOW[mark]) continue;
      const targets = c.type === "radio" || c.type === "checkbox" ? c.els.map((el) => el.closest("label") || el) : [c.els[0]];
      const marks = targets.map((target) => ({ target, before: target.style.boxShadow }));
      for (const m of marks) m.target.style.boxShadow = MARK_SHADOW[mark];
      marked.set(id, marks);
    }
    return marked.size;
  }

  // The user's own edits and focus, reported by field id only (values stay in the page).
  function track(type) {
    return (e) => {
      if (applying) return;
      const el = e.composedPath()[0];
      const id = el && byElement.get(el);
      if (!id) return;
      const last = events[events.length - 1];
      if (!last || last.event !== type || last.fieldId !== id) events.push({ event: type, fieldId: id });
      if (events.length > 200) events = events.slice(-100);
    };
  }
  document.addEventListener("input", track("input"), true);
  document.addEventListener("change", track("input"), true);
  document.addEventListener("focusin", track("focus"), true);

  // The user's events, plus { event: "page" } once the fields shown changed and stayed changed for
  // two drains in a row (a spinner between steps doesn't count). The app then collects again.
  function drain() {
    const out = events;
    events = [];
    if (collected !== null) {
      const now = signature();
      if (now === collected) pending = null;
      else if (now !== pending) pending = now;
      else {
        collected = now;
        pending = null;
        out.push({ event: "page", fieldId: "" });
      }
    }
    return out;
  }

  window.__ainaDesktopForm = { collectFields, applyValues, undo, readValues, focusField, markFields, drain };
})();
