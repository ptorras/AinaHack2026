// Shared pdf.js form filling for the Workspace (#47) and the extension viewer (#48).
// Framework-free. pdf.js is passed in, so the frontend can use `pdfjs-dist` and the extension its
// vendored copy.
//
//   const form = await openPdfForm({ pdfjsLib, viewerLib, container, source });
//   form.kind                 "acroform" | "xfa" | "flat"
//   form.collectFields()      FormField[] (app/schemas.py): never current values
//   form.applyValues(values)  { field_id: string } → { applied, missing, invalid: [{ id, reason }] }
//   form.applyValues(values, { merge: true })  add to the current fill instead of replacing it
//                             An empty value ("") clears the field, whatever its type.
//   form.undo()               → { restored }  (state before the last applyValues, merges included)
//   form.readValues(ids?)     { field_id: string } of non-empty current values (trusted side only:
//                             the fill store and saving to the vault, never the agent; #71)
//   form.onUserInput(cb)      cb(field_id) when the user edits a field by hand → unsubscribe()
//   form.onUserFocus(cb)      cb(field_id) when the user focuses a field in the PDF → unsubscribe()
//   form.pageOf(id)           1-based page number of a field (null if unknown)
//   await form.focusField(id) scroll to the field, highlight it and put the cursor in it → found?
//                             ({ focus: false }: scroll and highlight only, e.g. while typing in a panel)
//   form.markFields(marks)    persistent marks { field id: "missing" | "optional" | "done" } (replaces the last set)
//   await form.save()         → Uint8Array of the filled PDF
//   form.destroy()
//
// Works for AcroForm (annotation layer) and XFA (pdf.js `enableXfa`), which covers most GenCat
// PDFs. Deciding which value goes in which field is the mapping LLM's job (#21), not this module's.
//
// `viewerLib` is pdf.js' pdf_viewer.mjs ({ PDFViewer, EventBus, PDFLinkService }); include
// pdf_viewer.css. `container` is an absolutely positioned element holding a `.pdfViewer` div.
// `source` is { url } or { data: Uint8Array }. `assetsBase` is the URL of pdf.js' cmaps/ and
// standard_fonts/ folders.

const TRUTHY = new Set(["true", "1", "yes", "y", "on", "sí", "si", "x", "checked"]);
const clean = (s) => String(s ?? "").replace(/\s+/g, " ").trim();
const CONTROLS = ["input", "textarea", "select"];

export async function openPdfForm({ pdfjsLib, viewerLib, container, source, assetsBase = "" }) {
  const pdf = await pdfjsLib.getDocument({
    ...source,
    enableXfa: true,
    cMapUrl: assetsBase && `${assetsBase}cmaps/`,
    cMapPacked: true,
    standardFontDataUrl: assetsBase && `${assetsBase}standard_fonts/`,
  }).promise;

  const eventBus = new viewerLib.EventBus();
  const linkService = new viewerLib.PDFLinkService({ eventBus });
  const viewer = new viewerLib.PDFViewer({
    container,
    viewer: container.querySelector(".pdfViewer"),
    eventBus,
    linkService,
  });
  linkService.setViewer(viewer);
  eventBus.on("pagesinit", () => {
    viewer.currentScaleValue = "page-width";
  });
  // Pages render lazily: show the stored values on inputs as they appear.
  const refresh = () => {
    for (const f of fields) showOnScreen(f);
  };
  eventBus.on("annotationlayerrendered", refresh);
  eventBus.on("xfalayerrendered", refresh);
  viewer.setDocument(pdf);
  linkService.setDocument(pdf, null);

  const fields = pdf.isPureXfa ? extractXfa(pdf) : await extractAcroForm(pdf);
  const byId = new Map(fields.map((f) => [f.id, f]));
  const kind = !fields.length ? "flat" : pdf.isPureXfa ? "xfa" : "acroform";
  const storage = pdf.annotationStorage;
  let snapshot = null; // [{ key, value }] storage values before the last apply
  const filled = new Set();
  let marked = new Map(); // field id → "missing" | "optional" | "done" (markFields)
  const MARKS = ["missing", "optional", "done"];

  // ------------------------------------------------------------------ writing

  // Storage keys and values for one field, given its logical value.
  function writes(f, value) {
    if (f.source === "acro") {
      return f.widgets.map((w) => [
        w.id,
        f.type === "checkbox" ? !!value : f.type === "radio" ? w.buttonValue === value : value,
      ]);
    }
    if (f.type === "checkbox") return [[f.id, value ? f.on : f.off]];
    return [[f.id, value]];
  }

  function current(key, f) {
    const initial = f.source === "acro" ? f.initial.get(key) : f.initial;
    return storage.getValue(key, { value: initial }).value;
  }

  function domFor(f) {
    if (f.source === "acro") {
      return f.widgets.flatMap((w) =>
        [...container.querySelectorAll(`[data-element-id="${CSS.escape(String(w.id))}"]`)].map((el) => [w, el]),
      );
    }
    return f.domIds.flatMap((id) =>
      [...container.querySelectorAll(`[fieldid="${CSS.escape(String(id))}"]`)].map((el) => [null, el]),
    );
  }

  function showOnScreen(f) {
    for (const [w, el] of domFor(f)) {
      const key = w ? w.id : f.id;
      const v = current(key, f);
      if (f.type === "checkbox") el.checked = f.source === "acro" ? !!v : v === f.on;
      else if (f.type === "radio") el.checked = f.source === "acro" ? !!v : el.getAttribute("xfaOn") === v;
      else if ("value" in el) el.value = v ?? "";
      el.classList.toggle("aina-filled", filled.has(f.id));
      paintMark(el, marked.get(f.id));
    }
  }

  function paintMark(el, mark) {
    for (const m of MARKS) el.classList.toggle(`aina-${m}`, m === mark);
  }

  function markFields(marks) {
    const before = marked;
    marked = new Map(Object.entries(marks || {}).filter(([id, m]) => byId.has(id) && MARKS.includes(m)));
    for (const id of new Set([...before.keys(), ...marked.keys()])) {
      if (before.get(id) === marked.get(id)) continue;
      for (const [, el] of domFor(byId.get(id))) paintMark(el, marked.get(id));
    }
  }

  function applyValues(values, { merge = false } = {}) {
    // One level of undo: a new apply starts from the original document, unless it merges into
    // the current fill (answers given one at a time, #71), in which case undo reverts them all.
    if (snapshot && !merge) undo();
    const result = { applied: [], missing: [], invalid: [] };
    const saved = merge && snapshot ? snapshot : [];
    for (const [id, raw] of Object.entries(values || {})) {
      const f = byId.get(id);
      if (!f) {
        result.missing.push(id);
        continue;
      }
      let value = String(raw ?? "");
      const clearing = value === ""; // no box ticked, no option chosen, no text
      if (f.type === "checkbox") {
        value = TRUTHY.has(clean(value).toLowerCase());
      } else if (!clearing && (f.type === "radio" || f.type === "select")) {
        const v = clean(value).toLowerCase();
        const opt = f.options.find((o) => o.value.toLowerCase() === v || o.label.toLowerCase() === v);
        if (!opt) {
          result.invalid.push({ id, reason: `not one of: ${f.options.map((o) => o.label).join(", ")}` });
          continue;
        }
        value = opt.value;
      }
      for (const [key, v] of writes(f, value)) {
        saved.push({ key, field: f, value: current(key, f) });
        storage.setValue(key, { value: v });
      }
      if (clearing) filled.delete(id);
      else filled.add(id);
      showOnScreen(f);
      result.applied.push(id);
    }
    snapshot = saved;
    return result;
  }

  function undo() {
    if (!snapshot) return { restored: 0 };
    for (const s of [...snapshot].reverse()) storage.setValue(s.key, { value: s.value });
    const touched = new Set(snapshot.map((s) => s.field));
    snapshot = null;
    for (const f of touched) {
      filled.delete(f.id);
      showOnScreen(f);
    }
    return { restored: touched.size };
  }

  // Logical value of a field as text: checkboxes "true" or "", radios and selects their label.
  function readOne(f) {
    const label = (v) => f.options?.find((o) => o.value === String(v))?.label || String(v ?? "");
    if (f.source === "acro") {
      if (f.type === "checkbox") return f.widgets.some((w) => current(w.id, f)) ? "true" : "";
      if (f.type === "radio") {
        const on = f.widgets.find((w) => current(w.id, f) === true);
        return on ? label(on.buttonValue) : "";
      }
      const v = current(f.widgets[0].id, f);
      return f.type === "select" ? label(Array.isArray(v) ? v[0] : v) : String(v ?? "");
    }
    const v = current(f.id, f);
    if (f.type === "checkbox") return v === f.on ? "true" : "";
    if (f.type === "radio" || f.type === "select") return v == null || v === "" ? "" : label(v);
    return String(v ?? "");
  }

  function readValues(ids) {
    const out = {};
    for (const id of ids ?? byId.keys()) {
      const f = byId.get(id);
      const v = f ? clean(readOne(f)) : "";
      if (v) out[id] = v;
    }
    return out;
  }

  // Map a DOM control back to its field: AcroForm widgets carry data-element-id, XFA fieldid.
  const byWidget = new Map();
  const byDom = new Map();
  for (const f of fields) {
    if (f.source === "acro") for (const w of f.widgets) byWidget.set(String(w.id), f.id);
    else for (const d of f.domIds) byDom.set(String(d), f.id);
  }
  function fieldOf(target) {
    const el = target?.closest?.("[data-element-id], [fieldid]");
    if (!el) return null;
    return byWidget.get(el.getAttribute("data-element-id")) ?? byDom.get(el.getAttribute("fieldid")) ?? null;
  }

  function listen(events, cb) {
    const handler = (e) => {
      const id = fieldOf(e.target);
      if (id) cb(id);
    };
    for (const ev of events) container.addEventListener(ev, handler);
    return () => {
      for (const ev of events) container.removeEventListener(ev, handler);
    };
  }

  // pdf.js writes the value into its storage in the control's own listener, which runs before
  // this bubbling one, so readValues() already sees it.
  const onUserInput = (cb) => listen(["input", "change"], cb);
  const onUserFocus = (cb) => listen(["focusin"], cb);

  function pageOf(id) {
    const f = byId.get(id);
    if (!f) return null;
    if (f.source === "acro") return Math.min(...f.widgets.map((w) => w.page)) || null;
    return f.page || null;
  }

  let focusTimer = null;
  async function focusField(id, { timeout = 3000, focus = true } = {}) {
    const f = byId.get(id);
    if (!f) return false;
    const page = pageOf(id);
    // Bring the page into view first: pages render lazily, so the field's control may not exist yet.
    if (page && !domFor(f).length) viewer.scrollPageIntoView({ pageNumber: page });
    const start = Date.now();
    let el = null;
    while (!(el = domFor(f)[0]?.[1]) && Date.now() - start < timeout) {
      await new Promise((r) => setTimeout(r, 50));
    }
    if (!el) return false;
    el.scrollIntoView({ block: "center", behavior: "smooth" });
    if (focus) el.focus({ preventScroll: true });
    for (const [, e] of domFor(f)) e.classList.add("aina-focus");
    clearTimeout(focusTimer);
    focusTimer = setTimeout(() => {
      for (const [, e] of domFor(f)) e.classList.remove("aina-focus");
    }, 1600);
    return true;
  }

  return {
    kind,
    collectFields: () =>
      fields.map((f) => ({
        field_id: f.id,
        label: f.label,
        field_type: f.type,
        context: f.context || "",
        options: f.options ? f.options.map((o) => o.label || o.value) : null,
        required: !!f.required,
      })),
    applyValues,
    undo,
    readValues,
    onUserInput,
    onUserFocus,
    pageOf,
    focusField,
    markFields,
    save: () => pdf.saveDocument(),
    destroy: () => {
      viewer.setDocument(null);
      return pdf.destroy();
    },
  };
}

// ---------------------------------------------------------------- extraction

async function extractAcroForm(pdf) {
  const byName = new Map();
  for (let p = 1; p <= pdf.numPages; p++) {
    const page = await pdf.getPage(p);
    for (const a of await page.getAnnotations()) {
      if (a.subtype !== "Widget" || !a.fieldName || a.pushButton || a.readOnly) continue;
      let f = byName.get(a.fieldName);
      if (!f) {
        let type;
        if (a.fieldType === "Tx") type = "text";
        else if (a.fieldType === "Ch") type = "select";
        else if (a.checkBox) type = "checkbox";
        else if (a.radioButton) type = "radio";
        else continue; // signatures, push buttons
        f = {
          id: a.fieldName,
          label: clean(a.alternativeText) || a.fieldName,
          type,
          source: "acro",
          widgets: [],
          initial: new Map(), // widget id → value in the file (used only to undo; never exported)
          options:
            type === "select"
              ? (a.options || []).map((o) => ({ value: String(o.exportValue), label: clean(o.displayValue) }))
              : type === "radio" ? [] : null,
        };
        byName.set(a.fieldName, f);
      }
      if (a.required) f.required = true;
      f.widgets.push({ id: a.id, buttonValue: a.buttonValue, page: p });
      f.initial.set(a.id, f.type === "radio" ? a.fieldValue === a.buttonValue
        : f.type === "checkbox" ? a.fieldValue === a.exportValue : a.fieldValue);
      if (f.type === "radio" && a.buttonValue && !f.options.some((o) => o.value === a.buttonValue)) {
        f.options.push({ value: String(a.buttonValue), label: String(a.buttonValue) });
      }
    }
  }
  return [...byName.values()];
}

// Text of an XFA HTML subtree, skipping the form controls themselves.
function xfaText(node) {
  if (!node || typeof node !== "object" || CONTROLS.includes(node.name)) return "";
  const own = typeof node.value === "string" ? node.value : "";
  return clean([own, ...(node.children || []).map(xfaText)].join(" "));
}

function extractXfa(pdf) {
  const byKey = new Map();
  const walk = (node, parent, page) => {
    if (!node || typeof node !== "object") return;
    const attrs = node.attributes || {};
    if (CONTROLS.includes(node.name) && (attrs.dataId || attrs.fieldId)) {
      const key = attrs.dataId || attrs.fieldId;
      const type =
        node.name === "select" ? "select"
          : attrs.type === "checkbox" ? "checkbox"
            : attrs.type === "radio" ? "radio" : "text";
      // The caption is the text of the <label> that wraps the control.
      const caption = parent?.name === "label" ? xfaText(parent) : "";
      let f = byKey.get(key);
      if (!f) {
        f = {
          id: key,
          type,
          label: (type === "radio" ? attrs["aria-label"] : caption || attrs["aria-label"]) || attrs.title || key,
          source: "xfa",
          page,
          domIds: [],
          // Multi-line fields (textarea) carry their value in textContent.
          initial: attrs.value ?? attrs.textContent ?? (typeof node.value === "string" ? node.value : undefined),
          options:
            type === "select"
              ? (node.children || []).filter((c) => c.name === "option").map((c) => ({
                  value: String(c.attributes?.value ?? c.value),
                  label: clean(c.value ?? c.attributes?.value),
                }))
              : type === "radio" ? [] : null,
        };
        if (type === "checkbox") Object.assign(f, { on: attrs.xfaOn, off: attrs.xfaOff });
        byKey.set(key, f);
      }
      if (attrs.fieldId) f.domIds.push(attrs.fieldId);
      if (attrs.required) f.required = true;
      if (type === "radio" && attrs.xfaOn) {
        f.options.push({ value: String(attrs.xfaOn), label: caption || String(attrs.xfaOn) });
      }
    }
    for (const c of node.children || []) walk(c, node, page);
  };
  // The root's children are the pages, in order.
  (pdf.allXfaHtml?.children || []).forEach((pageNode, i) => walk(pageNode, pdf.allXfaHtml, i + 1));
  return [...byKey.values()];
}
