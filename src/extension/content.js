// Injected into the active tab on demand (never automatically), e.g. with
// chrome.scripting.executeScript({ files: ["content.js"] }). Safe to inject more than once.
//
// Messages (chrome.tabs.sendMessage(tabId, msg) → reply):
//   { type: "collect" }         → { ok, data: FormField[] }   (app/schemas.py FormField)
//   { type: "apply", values }   → { ok, data: { applied: [id], missing: [id], invalid: [{ id, reason }] } }
//                                  values: { field_id: string }; checkbox values are truthy strings
//   { type: "undo" }            → { ok, data: { restored: n } }
//
// collectFields() only describes the controls (labels, names, nearby text as raw `context`).
// It NEVER reads what the user typed: working out what each field needs is the mapping LLM's job.
// applyValues() remembers the previous state so undo can restore it. That snapshot stays in the page.
//
// Outside an extension (plain page with <script src="content.js">) the same functions are
// exposed as window.__aina for manual testing.

(() => {
  if (window.__aina) return;

  const SKIP_TYPES = new Set(["hidden", "submit", "button", "reset", "image", "file", "password"]);
  const TRUTHY = new Set(["true", "1", "yes", "y", "on", "sí", "si", "x", "checked"]);
  const CONTEXT_MAX = 200;
  const HIGHLIGHT = { backgroundColor: "#fff7c2", outline: "2px solid #f0c000" };

  let controls = new Map(); // field_id → { type, els, options }
  let snapshot = null; // [{ el, value?, checked?, style }] from the last apply
  let autoId = 0;

  const clean = (s) => (s || "").replace(/\s+/g, " ").trim();

  function visible(el) {
    return !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length);
  }

  function labelOf(el) {
    if (el.id) {
      const l = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (l) return clean(l.innerText);
    }
    const wrap = el.closest("label");
    if (wrap) return clean(wrap.innerText);
    const by = el.getAttribute("aria-labelledby");
    if (by) {
      return clean(by.split(/\s+/).map((id) => document.getElementById(id)?.innerText).join(" "));
    }
    return clean(el.getAttribute("aria-label") || el.placeholder || el.title || el.name || el.id);
  }

  // Label for a radio group: the text just before the smallest element holding all its radios.
  function groupLabel(radios) {
    let box = radios[0].parentElement;
    while (box && !radios.every((r) => box.contains(r))) box = box.parentElement;
    const prev = box?.previousElementSibling;
    return (
      clean(prev?.innerText) ||
      clean(box?.closest("fieldset")?.querySelector("legend")?.innerText) ||
      radios[0].name
    );
  }

  function precedingHeading(el) {
    const xp = "preceding::*[self::h1 or self::h2 or self::h3 or self::h4 or self::h5 or self::h6][1]";
    return document.evaluate(xp, el, null, XPathResult.FIRST_ORDERED_NODE_TYPE, null).singleNodeValue;
  }

  // Raw surrounding text for the mapping LLM: section legend, nearest heading, help text.
  function contextOf(el, label) {
    const parts = [];
    const legend = el.closest("fieldset")?.querySelector("legend");
    if (legend) parts.push(clean(legend.innerText));
    const heading = precedingHeading(el);
    if (heading) parts.push(clean(heading.innerText));
    const described = el.getAttribute("aria-describedby");
    if (described) {
      for (const id of described.split(/\s+/)) parts.push(clean(document.getElementById(id)?.innerText));
    }
    if (el.placeholder && el.placeholder !== label) parts.push(clean(el.placeholder));
    const unique = [...new Set(parts.filter((p) => p && p !== label))];
    return unique.join(" · ").slice(0, CONTEXT_MAX);
  }

  // Stable id: element id, else name, else a generated id stored on the element.
  function baseId(el) {
    if (el.id || el.name) return el.id || el.name;
    if (!el.dataset.ainaId) el.dataset.ainaId = `aina-${++autoId}`;
    return el.dataset.ainaId;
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
    return "text"; // text, email, tel, url, search, textarea…
  }

  function collectFields() {
    controls = new Map();
    const fields = [];
    const used = new Set();
    const radios = new Map(); // group name → elements, in document order
    for (const el of document.querySelectorAll("input, select, textarea")) {
      const type = (el.type || "").toLowerCase();
      if (SKIP_TYPES.has(type) || el.disabled || !visible(el)) continue;
      if (type === "radio") {
        const key = el.name || `__radio_${radios.size}`;
        if (!radios.has(key)) {
          radios.set(key, []);
          fields.push({ __radio: key }); // placeholder keeps document order
        }
        radios.get(key).push(el);
        continue;
      }
      const id = unique(baseId(el), used);
      const label = labelOf(el);
      const field = { field_id: id, label, field_type: fieldType(el), context: contextOf(el, label), options: null };
      let options = null;
      if (field.field_type === "select") {
        options = [...el.options].filter((o) => o.value !== "").map((o) => ({ value: o.value, label: clean(o.text) }));
        field.options = options.map((o) => o.label || o.value);
      }
      fields.push(field);
      controls.set(id, { type: field.field_type, els: [el], options });
    }
    return fields.map((f) => {
      if (!f.__radio) return f;
      const els = radios.get(f.__radio);
      const id = unique(els[0].name || baseId(els[0]), used); // a radio group is named by `name`
      const label = groupLabel(els);
      const options = els.map((r) => ({ value: r.value, label: labelOf(r) }));
      controls.set(id, { type: "radio", els, options });
      return {
        field_id: id,
        label,
        field_type: "radio",
        context: contextOf(els[0], label),
        options: options.map((o) => o.label || o.value),
      };
    });
  }

  // Set a value the way a user would, so frameworks (React, Angular…) notice it.
  function fire(el) {
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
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

  // Match a value to an option by value or visible label, ignoring case and spacing.
  function matchOption(options, value) {
    const v = clean(String(value)).toLowerCase();
    return options.find((o) => o.value.toLowerCase() === v || o.label.toLowerCase() === v);
  }

  function remember(entries, el, target) {
    entries.push({
      el,
      target,
      value: el.type === "checkbox" || el.type === "radio" ? undefined : el.value,
      checked: el.type === "checkbox" || el.type === "radio" ? el.checked : undefined,
      style: { backgroundColor: target.style.backgroundColor, outline: target.style.outline },
    });
  }

  function applyValues(values) {
    if (!controls.size) collectFields();
    if (snapshot) undo(); // one level of undo: a new apply starts from the original page
    const result = { applied: [], missing: [], invalid: [] };
    const entries = [];
    for (const [id, value] of Object.entries(values || {})) {
      const c = controls.get(id);
      if (!c || !c.els.every((el) => el.isConnected)) {
        result.missing.push(id);
        continue;
      }
      if ((c.type === "radio" || c.type === "select") && value === "") {
        // An empty value clears the choice (#72): no radio checked, no option selected.
        for (const el of c.els) {
          remember(entries, el, el);
          if (c.type === "radio") setChecked(el, false);
          else setValue(el, "");
        }
      } else if (c.type === "radio" || c.type === "select") {
        const opt = matchOption(c.options, value);
        if (!opt) {
          result.invalid.push({ id, reason: `not one of: ${c.options.map((o) => o.label || o.value).join(", ")}` });
          continue;
        }
        if (c.type === "radio") {
          for (const r of c.els) {
            const target = r.closest("label") || r;
            remember(entries, r, target);
            setChecked(r, r.value === opt.value);
            Object.assign(target.style, HIGHLIGHT);
          }
        } else {
          remember(entries, c.els[0], c.els[0]);
          setValue(c.els[0], opt.value);
          Object.assign(c.els[0].style, HIGHLIGHT);
        }
      } else if (c.type === "checkbox") {
        const el = c.els[0];
        const target = el.closest("label") || el;
        remember(entries, el, target);
        setChecked(el, TRUTHY.has(clean(String(value)).toLowerCase()));
        Object.assign(target.style, HIGHLIGHT);
      } else {
        remember(entries, c.els[0], c.els[0]);
        setValue(c.els[0], String(value ?? ""));
        Object.assign(c.els[0].style, HIGHLIGHT);
      }
      result.applied.push(id);
    }
    snapshot = entries;
    return result;
  }

  function undo() {
    if (!snapshot) return { restored: 0 };
    // Restore in reverse so an element touched twice ends in its original state.
    for (const e of [...snapshot].reverse()) {
      if (e.checked !== undefined) setChecked(e.el, e.checked);
      else setValue(e.el, e.value);
      Object.assign(e.target.style, e.style);
    }
    const restored = new Set(snapshot.map((e) => e.el)).size;
    snapshot = null;
    return { restored };
  }

  window.__aina = { collectFields, applyValues, undo };

  if (globalThis.chrome?.runtime?.onMessage) {
    chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
      try {
        switch (msg?.type) {
          case "collect":
            return reply({ ok: true, data: collectFields() });
          case "apply":
            return reply({ ok: true, data: applyValues(msg.values) });
          case "undo":
            return reply({ ok: true, data: undo() });
          default:
            return false; // not for us: let other listeners answer
        }
      } catch (e) {
        reply({ ok: false, error: String(e) });
      }
    });
  }
})();
