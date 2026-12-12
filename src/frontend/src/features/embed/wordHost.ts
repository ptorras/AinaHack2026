// Word host (#106): the open .docx's content controls as a FormHost, through Office.js. The task
// pane is /embed?host=word (#104) loaded by the add-in (src/word-addin/manifest.xml).
//
// - collect: one field per content control. Label: its title, tag or placeholder, else the text
//   before it in its paragraph, else the previous paragraph (in a table: the label cell). Context:
//   the surrounding text, raw, for the LLM (like the web content script).
// - apply / undo: insertText(…, "Replace"); the previous text is kept for one level of undo.
// - read: current text, ignoring the placeholder Word shows in an empty control.
// - edits: Word has no reliable "user typed" event on every platform, so the controls' text is
//   polled every 1.5 s; our own writes are recorded first, so they never count as the user's.
// - focus: the selection moving into a control selects its row; focusField selects the control.
// Values stay in the pane (trusted side). Saving is done in Word.
import type { FormHost, FormHostField, FormHostInfo } from "../../../../shared/form-host";
import type { ApplyResult } from "../../../../shared/pdf-fill/pdf-fill";

/* eslint-disable @typescript-eslint/no-explicit-any */
type OfficeApi = any;
declare global {
  interface Window {
    Office?: OfficeApi;
    Word?: OfficeApi;
  }
}

const OFFICE_JS = "https://appsforoffice.microsoft.com/lib/1/hosted/office.js";
const POLL_MS = 1500;
const CONTEXT_MAX = 200;
const TRUTHY = new Set(["true", "1", "yes", "y", "on", "sí", "si", "x", "checked"]);

const clean = (s: string | null | undefined) => (s || "").replace(/\s+/g, " ").trim();
// Word's default prompt in an empty control ("Feu clic o toqueu aquí per escriure text.",
// "Click or tap here to enter text."): never a label.
const GENERIC_PROMPT = /^(feu|fes|haga|haz|click|tap|toqueu|pulse|pulsa|cliqueu)\b|aqu[íi] per (escriure|introduir)|here to enter/i;
const promptLabel = (s: string) => (GENERIC_PROMPT.test(s) ? "" : s);
const FILLER = /^[\s._…\-–—]*$/; // "...", "____": an empty control in many GenCat forms
const LOOK_BACK = 3; // paragraphs to look back for a label (forms often leave a blank line)
export const fieldIdOf = (ccId: number) => `cc-${ccId}`;
const ccIdOf = (fieldId: string) => Number(fieldId.slice(3));

function loadOffice(): Promise<void> {
  if (window.Office) return Promise.resolve();
  return new Promise((resolve, reject) => {
    const s = document.createElement("script");
    s.src = OFFICE_JS;
    s.onload = () => resolve();
    s.onerror = () => reject(new Error("No s'ha pogut carregar Office.js"));
    document.head.appendChild(s);
  });
}

export async function connectWordHost(): Promise<FormHost & { close(): void }> {
  await loadOffice();
  const info = await window.Office.onReady();
  if (info.host !== window.Office.HostType.Word) {
    throw new Error("Aquesta pàgina és el complement de Word: obre-la des de Word (Inici → Complements).");
  }
  return createWordHost(window.Word, window.Office);
}

/** The host over a Word API object (the real `Word`, or a fake in tests). */
export function createWordHost(Word: OfficeApi, Office?: OfficeApi): FormHost & { close(): void } {
  const known = new Map<number, string>(); // control id → last text seen or written by us
  let types = new Map<number, string>(); // control id → field_type
  let lastApply: Map<number, string> | null = null; // control id → text before the last apply
  const inputCbs = new Set<(id: string) => void>();
  const focusCbs = new Set<(id: string) => void>();
  let timer: ReturnType<typeof setInterval> | null = null;
  let selectionHandler: ((e: unknown) => void) | null = null;

  // An empty control shows its placeholder, or a filler the form's author typed ("...", "____").
  const textOf = (cc: OfficeApi) => {
    const t = cc.text ?? "";
    if (cc.placeholderText && t === cc.placeholderText) return "";
    return FILLER.test(t) ? "" : t;
  };

  async function controls(ctx: OfficeApi, props = "items/id,items/text,items/placeholderText,items/type") {
    const ccs = ctx.document.contentControls;
    ccs.load(props);
    await ctx.sync();
    return ccs.items as OfficeApi[];
  }

  async function collectFields(): Promise<FormHostField[]> {
    return Word.run(async (ctx: OfficeApi) => {
      const items = await controls(ctx, "items/id,items/title,items/tag,items/placeholderText,items/type,items/text");
      const around = items.map((cc) => {
        const para = cc.getRange("Whole").paragraphs.getFirst();
        para.load("text");
        const prevs: OfficeApi[] = [];
        let p = para;
        for (let k = 0; k < LOOK_BACK; k++) {
          p = p.getPreviousOrNullObject();
          p.load("text");
          prevs.push(p);
        }
        return { para, prevs };
      });
      await ctx.sync();
      types = new Map();
      const fields: FormHostField[] = items.map((cc, i) => {
        const own = textOf(cc);
        const paraText = clean(around[i].para.text);
        const before = clean(own ? paraText.split(own)[0] : paraText.replace(clean(cc.text), "").replace(clean(cc.placeholderText), ""));
        const prevText = clean(around[i].prevs.find((q) => !q.isNullObject && clean(q.text) && !FILLER.test(q.text))?.text);
        const label =
          clean(cc.title) || clean(cc.tag) || before || prevText || promptLabel(clean(cc.placeholderText)) || `Camp ${i + 1}`;
        const type = String(cc.type || "");
        const field_type: FormHostField["field_type"] =
          type === "CheckBox" ? "checkbox" : type === "DatePicker" ? "date" : type === "DropDownList" || type === "ComboBox" ? "select" : "text";
        types.set(cc.id, field_type);
        known.set(cc.id, own);
        const context = [...new Set([prevText, paraText, clean(cc.placeholderText)].filter((p) => p && p !== label))]
          .join(" · ")
          .slice(0, CONTEXT_MAX);
        return { field_id: fieldIdOf(cc.id), label, field_type, context, options: null };
      });
      startWatching();
      return fields;
    });
  }

  async function write(values: Map<number, string>, keepUndo: boolean): Promise<ApplyResult> {
    return Word.run(async (ctx: OfficeApi) => {
      const items = await controls(ctx);
      const byId = new Map(items.map((cc) => [cc.id, cc]));
      const res: ApplyResult = { applied: [], missing: [], invalid: [] };
      const before = new Map<number, string>();
      for (const [id, value] of values) {
        const cc = byId.get(id);
        if (!cc) {
          res.missing.push(fieldIdOf(id));
          continue;
        }
        before.set(id, textOf(cc));
        try {
          if (types.get(id) === "checkbox" && cc.checkboxContentControl) {
            cc.checkboxContentControl.isChecked = TRUTHY.has(clean(value).toLowerCase());
          } else {
            cc.insertText(value, "Replace");
          }
          known.set(id, value); // our own write: not a user edit
          res.applied.push(fieldIdOf(id));
        } catch (e) {
          res.invalid.push({ id: fieldIdOf(id), reason: String(e) });
        }
      }
      await ctx.sync();
      if (keepUndo) lastApply = lastApply ? new Map([...before, ...lastApply]) : before;
      return res;
    });
  }

  async function poll() {
    if (!inputCbs.size) return;
    const changed: number[] = await Word.run(async (ctx: OfficeApi) => {
      const out: number[] = [];
      for (const cc of await controls(ctx)) {
        const t = textOf(cc);
        if (known.has(cc.id) && known.get(cc.id) !== t) out.push(cc.id);
        known.set(cc.id, t);
      }
      return out;
    });
    for (const id of changed) inputCbs.forEach((cb) => cb(fieldIdOf(id)));
  }

  function startWatching() {
    if (!timer) timer = setInterval(() => void poll().catch(() => undefined), POLL_MS);
    const doc = Office?.context?.document;
    if (!selectionHandler && doc?.addHandlerAsync) {
      selectionHandler = () =>
        void Word.run(async (ctx: OfficeApi) => {
          const cc = ctx.document.getSelection().parentContentControlOrNullObject;
          cc.load("id");
          await ctx.sync();
          if (!cc.isNullObject) focusCbs.forEach((cb) => cb(fieldIdOf(cc.id)));
        }).catch(() => undefined);
      doc.addHandlerAsync(Office.EventType.DocumentSelectionChanged, selectionHandler);
    }
  }

  return {
    info(): FormHostInfo {
      const url: string = Office?.context?.document?.url || "";
      const title = decodeURIComponent(url.split(/[\\/]/).pop() || "") || "Document de Word";
      return { title, kind: "docx", ref: url || `word:${title}` };
    },
    collectFields,
    applyValues: (values, options) => {
      const vals = new Map(Object.entries(values).map(([fid, v]) => [ccIdOf(fid), String(v ?? "")]));
      if (!options?.merge && lastApply) {
        // A fresh apply starts from the document as it was before the previous one.
        const restore = lastApply;
        lastApply = null;
        return write(restore, false).then(() => write(vals, true));
      }
      return write(vals, true);
    },
    async undo() {
      if (!lastApply) return { restored: 0 };
      const restore = lastApply;
      lastApply = null;
      const res = await write(restore, false);
      return { restored: res.applied.length };
    },
    readValues: (ids) =>
      Word.run(async (ctx: OfficeApi) => {
        const out: Record<string, string> = {};
        for (const cc of await controls(ctx)) {
          const fid = fieldIdOf(cc.id);
          const t = textOf(cc);
          if (t && (!ids || ids.includes(fid))) out[fid] = t;
        }
        return out;
      }),
    focusField: (fid) =>
      Word.run(async (ctx: OfficeApi) => {
        const cc = ctx.document.contentControls.getByIdOrNullObject(ccIdOf(fid));
        cc.load("id");
        await ctx.sync();
        if (cc.isNullObject) return false;
        cc.select("Select");
        await ctx.sync();
        return true;
      }),
    onUserInput(cb) {
      inputCbs.add(cb);
      return () => void inputCbs.delete(cb);
    },
    onUserFocus(cb) {
      focusCbs.add(cb);
      return () => void focusCbs.delete(cb);
    },
    close() {
      if (timer) clearInterval(timer);
      timer = null;
      if (selectionHandler) Office?.context?.document?.removeHandlerAsync?.(Office.EventType.DocumentSelectionChanged, { handler: selectionHandler });
    },
  };
}
