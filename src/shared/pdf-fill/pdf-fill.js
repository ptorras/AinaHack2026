// Shared pdf.js form filling for the Workspace (#47) and the extension viewer (#48).
// Framework-free. pdf.js is passed in, so the frontend can use `pdfjs-dist` and the extension its
// vendored copy.
//
//   const form = await openPdfForm({ pdfjsLib, viewerLib, container, source });
//   form.kind                 "acroform" | "xfa" | "flat"
//   form.collectFields()      FormField[] (app/schemas.py): never current values
//   form.applyValues(values)  { field_id: string } → { applied, missing, invalid: [{ id, reason }] }
//   form.undo()               → { restored }  (state before the last applyValues)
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
    }
  }

  function applyValues(values) {
    if (snapshot) undo(); // one level of undo: a new apply starts from the original document
    const result = { applied: [], missing: [], invalid: [] };
    const saved = [];
    for (const [id, raw] of Object.entries(values || {})) {
      const f = byId.get(id);
      if (!f) {
        result.missing.push(id);
        continue;
      }
      let value = String(raw ?? "");
      if (f.type === "checkbox") {
        value = TRUTHY.has(clean(value).toLowerCase());
      } else if (f.type === "radio" || f.type === "select") {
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
      filled.add(id);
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

  return {
    kind,
    collectFields: () =>
      fields.map((f) => ({
        field_id: f.id,
        label: f.label,
        field_type: f.type,
        context: f.context || "",
        options: f.options ? f.options.map((o) => o.label || o.value) : null,
      })),
    applyValues,
    undo,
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
      f.widgets.push({ id: a.id, buttonValue: a.buttonValue });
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
  const walk = (node, parent) => {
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
          domIds: [],
          initial: attrs.value ?? (typeof node.value === "string" ? node.value : undefined),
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
      if (type === "radio" && attrs.xfaOn) {
        f.options.push({ value: String(attrs.xfaOn), label: caption || String(attrs.xfaOn) });
      }
    }
    for (const c of node.children || []) walk(c, node);
  };
  walk(pdf.allXfaHtml, null);
  return [...byKey.values()];
}
