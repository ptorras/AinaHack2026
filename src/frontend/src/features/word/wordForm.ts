// The open Word document as the fill panel's form handle (#106), through Office.js. Same shape as
// the PDF viewer's PdfForm and the web frame's WebFrameForm (#116), so the side panel, the chat
// card, the vault fill (consent bar) and useFillSync work unchanged.
//
// - Fields: one per content control (w:sdt), as GenCat builds its Word forms. Label: the control's
//   title or tag, else the text before it in its paragraph (in a table: the label cell), else the
//   previous paragraph. Context: the section heading before it, then that paragraph (the fields
//   view groups rows by the first part). Documents without controls can get them from their blanks
//   ("____", "......", empty cells beside a label): prepareBlanks().
// - Value-free descriptions (D6): label and context go to the LLM, so the text of every control is
//   removed from the paragraphs they are taken from.
// - Office.js is asynchronous and the panel expects PdfForm's synchronous methods: the values are
//   kept here (trusted side only), writes are queued without waiting, and every Word call runs in
//   one queue, so a poll never reads the document ahead of our own pending writes.
// - The user's own typing: Word has no reliable per-control input event on every platform, so the
//   controls are polled. A focus moving into a control selects its row.
import type { ApplyResult, PdfForm, PdfFormField } from "../../../../shared/pdf-fill/pdf-fill";
import type { OfficeApi } from "./office";

const POLL_MS = 1000;
const LOOK_BACK = 12; // paragraphs looked at before a control, for its label and section
const LABEL_MAX = 300;
const CONTEXT_MAX = 200;
const OWN_TAG = "aina"; // controls created by prepareBlanks()
const SKIP_TYPES = new Set(["Picture", "Group", "RepeatingSection", "RepeatingSectionItem", "BuildingBlockGallery"]);
const TRUTHY = new Set(["true", "1", "yes", "y", "on", "sí", "si", "x", "checked"]);
const CHECKED = /[☒☑✔✓]/;

const clean = (s: string | null | undefined) => (s || "").replace(/\s+/g, " ").trim();
/** Line endings as Word stores them ("\r", vertical tab) compared as plain text. */
const norm = (s: string) => s.replace(/\r\n?|\v/g, "\n").trim();
// Word's default prompt in an empty control ("Feu clic o toqueu aquí per escriure text.",
// "Click or tap here to enter text."): never a label.
const GENERIC_PROMPT = /^(feu|fes|haga|haz|click|tap|toqueu|pulse|pulsa|cliqueu)\b|aqu[íi] per (escriure|introduir)|here to enter/i;
const FILLER = /^[\s._…\-–—]*$/; // "...", "____": an empty control in many GenCat forms
const isLabel = (s: string) => !!clean(s) && !FILLER.test(s);
const HEADING = /^(Heading\d|Title|Subtitle)$/;
const HEADING_NAME = /heading|t[ií]tol|t[ií]tulo|encap/i;

export const fieldIdOf = (ccId: number) => `cc-${ccId}`;
const ccIdOf = (fieldId: string) => Number(fieldId.slice(3));

type Cc = OfficeApi; // a loaded Word.ContentControl

/** The control's value as text: "" for its placeholder or a filler; checkboxes as "true" / "". */
function valueOf(cc: Cc): string {
  const text: string = cc.text ?? "";
  if (cc.type === "CheckBox") return CHECKED.test(text) ? "true" : "";
  if (cc.placeholderText && text === cc.placeholderText) return "";
  return FILLER.test(text) ? "" : text;
}

const fieldType = (type: string): PdfFormField["field_type"] =>
  type === "CheckBox" ? "checkbox" : type === "DatePicker" ? "date" : type === "DropDownList" || type === "ComboBox" ? "select" : "text";

async function loadControls(ctx: OfficeApi, props = "items/id,items/text,items/placeholderText,items/type"): Promise<Cc[]> {
  const ccs = ctx.document.contentControls;
  ccs.load(props);
  await ctx.sync();
  return (ccs.items as Cc[]).filter((cc) => !SKIP_TYPES.has(cc.type));
}

/** One field per content control, value-free. `values`: the current ones (trusted side only);
 * `blanks`: the filler a control showed ("....."), written back when the field is emptied. */
async function collect(
  Word: OfficeApi,
): Promise<{ fields: PdfFormField[]; values: Map<string, string>; blanks: Map<string, string> }> {
  const blanks = new Map<string, string>();
  return Word.run(async (ctx: OfficeApi) => {
    const items = await loadControls(ctx, "items/id,items/title,items/tag,items/placeholderText,items/type,items/text");
    const around = items.map((cc) => {
      const para = cc.getRange("Whole").paragraphs.getFirst();
      para.load("text");
      const prevs: OfficeApi[] = [];
      let p = para;
      for (let k = 0; k < LOOK_BACK; k++) {
        p = p.getPreviousOrNullObject();
        p.load("text,styleBuiltIn,style");
        prevs.push(p);
      }
      return { para, prevs };
    });
    await ctx.sync();

    // Every control's text is a value (or could be), or its placeholder: never part of a
    // description.
    const texts = [...new Set(items.map((cc) => clean(cc.text)).filter((v) => v.length > 1 && !FILLER.test(v)))]
      .sort((a, b) => b.length - a.length);
    const scrub = (s: string) => clean(texts.reduce((acc, v) => acc.split(v).join(" "), clean(s)));

    // The text before each control in its own paragraph, after the previous control there (in
    // "Telèfon: [ ] Correu: [ ]" the second one's is "Correu:"). Controls of one paragraph come
    // one after another with the same paragraph text; each is found from the end of the last.
    const befores: string[] = [];
    for (let i = 0, from = 0; i < items.length; i++) {
      const paraRaw = clean(around[i].para.text);
      if (i === 0 || paraRaw !== clean(around[i - 1].para.text)) from = 0;
      const own = clean(items[i].text);
      const at = own ? paraRaw.indexOf(own, from) : -1;
      befores.push(at >= 0 ? paraRaw.slice(from, at) : paraRaw.slice(from));
      from = at >= 0 ? at + own.length : from;
    }

    const values = new Map<string, string>();
    const fields = items.map((cc, i): PdfFormField => {
      const id = fieldIdOf(cc.id);
      values.set(id, valueOf(cc));
      if (FILLER.test(cc.text ?? "") && cc.text) blanks.set(id, cc.text);
      const before = scrub(befores[i]);
      const prevs = (around[i].prevs as OfficeApi[])
        .filter((q) => !q.isNullObject)
        .map((q) => ({ text: scrub(q.text), heading: HEADING.test(q.styleBuiltIn) || HEADING_NAME.test(q.style || "") }))
        .filter((q) => isLabel(q.text));
      const tag = clean(cc.tag) === OWN_TAG ? "" : clean(cc.tag);
      const prompt = GENERIC_PROMPT.test(clean(cc.placeholderText)) ? "" : clean(cc.placeholderText);
      const fromPrev = !clean(cc.title) && !tag && !isLabel(before) && prevs.length > 0;
      const label = clean(cc.title) || tag || (isLabel(before) ? before : "") || (fromPrev ? prevs[0].text : "") || prompt || `Camp ${i + 1}`;
      // Section: the nearest heading before it; then the paragraph before the label (as the
      // backend's DOCX adapter does), unless that is the label itself.
      const rest = fromPrev ? prevs.slice(1) : prevs;
      const heading = rest.find((q) => q.heading)?.text;
      const context = [...new Set([heading, rest[0]?.text].filter((x): x is string => !!x && x !== label))]
        .join(" · ")
        .slice(0, CONTEXT_MAX);
      return { field_id: id, label: label.slice(0, LABEL_MAX), field_type: fieldType(cc.type), context, options: null };
    });

    // Dropdown choices (WordApi 1.9): optional, the field works as text without them.
    const selects = items.filter((cc) => cc.type === "DropDownList" || cc.type === "ComboBox");
    if (selects.length && window.Office?.context?.requirements?.isSetSupported?.("WordApi", "1.9")) {
      try {
        const lists = selects.map((cc) => {
          const l = (cc.type === "ComboBox" ? cc.comboBoxContentControl : cc.dropDownListContentControl).listItems;
          l.load("items/displayText");
          return l;
        });
        await ctx.sync();
        selects.forEach((cc, k) => {
          const f = fields.find((x) => x.field_id === fieldIdOf(cc.id));
          if (f) f.options = lists[k].items.map((it: OfficeApi) => it.displayText);
        });
      } catch {
        // older Word: no options
      }
    }
    return { fields, values, blanks };
  });
}

export interface WordForm extends PdfForm {
  /** The real undo result (undo() itself can only answer after the round trip). */
  undoAsync(): Promise<{ restored: number }>;
}

/** Collect the open document's fields and return its form handle. */
export async function openWordForm(Word: OfficeApi, Office: OfficeApi): Promise<{ form: WordForm; fields: PdfFormField[] }> {
  const { fields, values, blanks } = await collect(Word);
  const ids = new Set(fields.map((f) => f.field_id));
  const types = new Map(fields.map((f) => [f.field_id, f.field_type]));
  const known = values; // field_id → value in the document, as last read or written
  let lastApply: Map<string, string> | null = null; // field_id → value before the last apply
  const inputs = new Set<(id: string) => void>();
  const focuses = new Set<(id: string) => void>();
  let stopped = false;

  // One queue for every Word call: writes, reads and polls run in order.
  let queue: Promise<unknown> = Promise.resolve();
  const enqueue = <T>(job: () => Promise<T>): Promise<T> => {
    const run = queue.then(job, job);
    queue = run.catch(() => undefined);
    return run;
  };

  const write = (next: Map<string, string>) =>
    enqueue(() =>
      Word.run(async (ctx: OfficeApi) => {
        const byId = new Map((await loadControls(ctx)).map((cc) => [fieldIdOf(cc.id), cc]));
        const checkboxApi = Office?.context?.requirements?.isSetSupported?.("WordApi", "1.9");
        const done: string[] = [];
        for (const [id, value] of next) {
          const cc = byId.get(id);
          if (!cc) continue;
          if (types.get(id) === "checkbox") {
            if (!checkboxApi) continue;
            cc.checkboxContentControl.isChecked = TRUTHY.has(clean(value).toLowerCase());
          } else cc.insertText(value || blanks.get(id) || "", "Replace"); // emptied: the form's own blank again
          done.push(id);
        }
        await ctx.sync();
        for (const id of done) known.set(id, types.get(id) === "checkbox" ? (TRUTHY.has(clean(next.get(id)).toLowerCase()) ? "true" : "") : next.get(id)!);
      }),
    ).catch(() => undefined); // a protected document or a deleted control: the next poll tells

  // The user's own edits: compare every control with what we last saw or wrote.
  let polling = false;
  async function poll() {
    if (stopped) return;
    if (!polling && inputs.size) {
      polling = true;
      try {
        const changed = await enqueue<string[]>(() =>
          Word.run(async (ctx: OfficeApi) => {
            const out: string[] = [];
            for (const cc of await loadControls(ctx)) {
              const id = fieldIdOf(cc.id);
              if (!ids.has(id)) continue;
              const v = valueOf(cc);
              if (norm(v) === norm(known.get(id) ?? "")) continue; // Word's own rewrite of our text
              known.set(id, v);
              out.push(id);
            }
            return out;
          }),
        );
        changed.forEach((id) => inputs.forEach((cb) => cb(id)));
      } catch {
        // the document is busy (a dialog, editing a header): try again next tick
      } finally {
        polling = false;
      }
    }
    if (!stopped) setTimeout(poll, POLL_MS);
  }
  setTimeout(poll, POLL_MS);

  // The selection moving into a control selects its row.
  const doc = Office?.context?.document;
  const onSelection = () =>
    void enqueue<string | null>(() =>
      Word.run(async (ctx: OfficeApi) => {
        const cc = ctx.document.getSelection().parentContentControlOrNullObject;
        cc.load("id");
        await ctx.sync();
        return cc.isNullObject ? null : fieldIdOf(cc.id);
      }),
    ).then((id) => id && ids.has(id) && focuses.forEach((cb) => cb(id)), () => undefined);
  doc?.addHandlerAsync?.(Office.EventType.DocumentSelectionChanged, onSelection);

  const subscribe = <T>(set: Set<T>, cb: T) => {
    set.add(cb);
    return () => void set.delete(cb);
  };

  const form: WordForm = {
    // PdfForm needs a kind; nothing reads it for Word forms (FormRef.kind is "docx").
    kind: "acroform",
    collectFields: () => fields,
    // The guide's outlines (#166) would have to be drawn into the document itself, and saved with
    // it: in Word, the pane's field list shows what is still missing instead.
    markFields: () => {},
    applyValues(next, options) {
      const known_ = Object.keys(next).filter((id) => ids.has(id));
      const res: ApplyResult = { applied: known_, missing: Object.keys(next).filter((id) => !ids.has(id)), invalid: [] };
      const merge = !!options?.merge;
      const prev = lastApply;
      const writes = new Map<string, string>();
      // A fresh apply starts from the document as it was before the previous one.
      if (!merge && prev) for (const [id, v] of prev) writes.set(id, v);
      const before = merge && prev ? prev : new Map<string, string>();
      for (const id of known_) {
        if (!before.has(id)) before.set(id, !merge && prev?.has(id) ? prev.get(id)! : (known.get(id) ?? ""));
        writes.set(id, String(next[id] ?? ""));
      }
      lastApply = before;
      void write(writes);
      return res;
    },
    undo() {
      void form.undoAsync();
      return { restored: 0 };
    },
    async undoAsync() {
      if (!lastApply) return { restored: 0 };
      const restore = lastApply;
      lastApply = null;
      await write(restore);
      return { restored: restore.size };
    },
    readValues(fieldIds) {
      const want = fieldIds ?? [...known.keys()];
      return Object.fromEntries(want.filter((id) => known.get(id)).map((id) => [id, known.get(id)!]));
    },
    onUserInput: (cb) => subscribe(inputs, cb),
    onUserFocus: (cb) => subscribe(focuses, cb),
    pageOf: () => null,
    async focusField(fieldId) {
      if (!ids.has(fieldId)) return false;
      return enqueue<boolean>(() =>
        Word.run(async (ctx: OfficeApi) => {
          const cc = ctx.document.contentControls.getByIdOrNullObject(ccIdOf(fieldId));
          cc.load("id");
          await ctx.sync();
          if (cc.isNullObject) return false;
          cc.select("Select");
          await ctx.sync();
          return true;
        }),
      ).catch(() => false);
    },
    save: () => documentBytes(Office),
    async destroy() {
      stopped = true;
      doc?.removeHandlerAsync?.(Office.EventType.DocumentSelectionChanged, { handler: onSelection });
    },
  };
  return { form, fields };
}

/** The document as it is now, as .docx bytes (for "Desa al dipòsit"). */
export function documentBytes(Office: OfficeApi): Promise<Uint8Array> {
  return new Promise((resolve, reject) => {
    Office.context.document.getFileAsync(Office.FileType.Compressed, { sliceSize: 4 * 1024 * 1024 }, (r: OfficeApi) => {
      if (r.status !== Office.AsyncResultStatus.Succeeded) return reject(new Error(r.error?.message ?? "getFileAsync"));
      const file = r.value;
      const parts: Uint8Array[] = [];
      const next = (i: number) => {
        if (i >= file.sliceCount) {
          file.closeAsync();
          const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
          let at = 0;
          for (const p of parts) {
            out.set(p, at);
            at += p.length;
          }
          return resolve(out);
        }
        file.getSliceAsync(i, (s: OfficeApi) => {
          if (s.status !== Office.AsyncResultStatus.Succeeded) {
            file.closeAsync();
            return reject(new Error(s.error?.message ?? "getSliceAsync"));
          }
          parts.push(new Uint8Array(s.value.data));
          next(i + 1);
        });
      };
      next(0);
    });
  });
}

/** Turn the document's blanks into content controls, so forms built with "____", "......" or empty
 * table cells get fields too. The blank's text stays inside the control (it reads as empty), so
 * the document looks the same; Word's own undo takes it back. Returns how many were added. */
export async function prepareBlanks(Word: OfficeApi): Promise<number> {
  return Word.run(async (ctx: OfficeApi) => {
    const body = ctx.document.body;
    const searches = ["_{3,}", ".{5,}", "…{2,}"].map((p) => body.search(p, { matchWildcards: true }));
    searches.forEach((s) => s.load("items/text"));
    const tables = body.tables;
    tables.load("items/values,items/rowCount");
    await ctx.sync();

    const ranges: OfficeApi[] = searches.flatMap((s) => s.items);
    const parents = ranges.map((r) => {
      const p = r.parentContentControlOrNullObject;
      p.load("id");
      return p;
    });
    // Empty cells with a label to their left ("Nom | ____").
    const cells: OfficeApi[] = [];
    for (const table of tables.items) {
      const v: string[][] = table.values;
      v.forEach((row, r) =>
        row.forEach((text, c) => {
          if (c > 0 && FILLER.test(text ?? "") && isLabel(row[c - 1] ?? "")) {
            const cell = table.getCell(r, c);
            cell.body.contentControls.load("items/id");
            cells.push(cell);
          }
        }),
      );
    }
    await ctx.sync();

    let added = 0;
    ranges.forEach((r, i) => {
      if (!parents[i].isNullObject) return;
      const cc = r.insertContentControl();
      cc.tag = OWN_TAG;
      added++;
    });
    for (const cell of cells) {
      if (cell.body.contentControls.items.length) continue;
      const cc = cell.body.insertContentControl();
      cc.tag = OWN_TAG;
      added++;
    }
    await ctx.sync();
    return added;
  });
}

/** The tràmit the document was downloaded for from the app (custom properties, see the backend's
 * /forms/files/{ref}/word), and its name. */
export async function readTramit(Word: OfficeApi): Promise<{ procedureId: string | null; title: string | null }> {
  try {
    return await Word.run(async (ctx: OfficeApi) => {
      const props = ctx.document.properties.customProperties;
      props.load("items/key,items/value");
      await ctx.sync();
      const get = (k: string) => {
        const v = (props.items as OfficeApi[]).find((p) => p.key === k)?.value;
        return v ? String(v) : null;
      };
      return { procedureId: get("AinaProcedure"), title: get("AinaTitle") };
    });
  } catch {
    return { procedureId: null, title: null };
  }
}

/** The document's file name, without the extension ("" for a new, unsaved document). */
export function documentName(Office: OfficeApi): string {
  const url: string = Office?.context?.document?.url || "";
  const name = url.split(/[\\/]/).pop() || "";
  try {
    return decodeURIComponent(name).replace(/\.docx?$/i, "");
  } catch {
    return name.replace(/\.docx?$/i, "");
  }
}
