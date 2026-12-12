// The official site's form inside the Workspace web view (#116), as the fill panel's form handle.
// Only in the desktop app: Electron's preload gives window.ainaDesktop.frameCall, which runs
// src/desktop/frame-form.js in the site's frame. Calls cross processes and are asynchronous, while
// the fill panel (on main) expects PdfForm's synchronous methods, so this keeps the fields and the
// current values in memory and sends writes without waiting. When #104's FormHost (which allows
// promises) lands, this becomes a FormHost with the same methods.
// Values read here stay on the trusted side: the agent only ever sees statuses (D7).
import type { ApplyResult, PdfForm, PdfFormField } from "../../../../shared/pdf-fill/pdf-fill";

type FrameReply<T> = { data: T; fresh: boolean; url?: string };
interface Desktop {
  frameCall<T>(method: string, args?: unknown[]): Promise<FrameReply<T>>;
}
// "page": the site swapped its step in place (same document): the fields are stale (#194).
type FrameEvent = { event: "input" | "focus" | "page"; fieldId: string };

export const desktop = (window as { ainaDesktop?: Desktop }).ainaDesktop ?? null;

const POLL_MS = 600;

export interface WebFrameForm extends PdfForm {
  url: string;
  /** Called when the site moved to another page or step: the fields are stale, collect again. */
  onPageChange(callback: () => void): () => void;
  /** The real undo result (undo() itself can only answer after the round trip). */
  undoAsync(): Promise<{ restored: number }>;
}

/** Collect the fields of the official site open in the web view. Throws outside the desktop app. */
export async function openWebFrameForm(): Promise<{ form: WebFrameForm; fields: PdfFormField[] }> {
  if (!desktop) throw new Error("desktop app only");
  const first = await desktop.frameCall<PdfFormField[]>("collectFields");
  const fields = first.data;
  const ids = new Set(fields.map((f) => f.field_id));
  const values: Record<string, string> = {};
  const inputs = new Set<(id: string) => void>();
  const focuses = new Set<(id: string) => void>();
  const changes = new Set<() => void>();
  let stopped = false;

  const call = async <T>(method: string, args: unknown[] = []): Promise<T | null> => {
    const r = await desktop.frameCall<T>(method, args);
    if (r.fresh) changes.forEach((cb) => cb());
    return r.fresh && method !== "applyValues" ? null : r.data;
  };

  Object.assign(values, (await call<Record<string, string>>("readValues")) ?? {});

  // Pull the user's own edits and focus moves from the page.
  async function poll() {
    if (stopped) return;
    try {
      const events = (await call<FrameEvent[]>("drain")) ?? [];
      if (events.some((e) => e.event === "page")) {
        changes.forEach((cb) => cb());
        return; // the caller collects again and replaces this handle
      }
      const edited = [...new Set(events.filter((e) => e.event === "input").map((e) => e.fieldId))];
      if (edited.length) {
        const now = (await call<Record<string, string>>("readValues", [edited])) ?? {};
        for (const id of edited) {
          if (now[id]) values[id] = now[id];
          else delete values[id];
        }
        edited.forEach((id) => inputs.forEach((cb) => cb(id)));
      }
      const focus = events.filter((e) => e.event === "focus").pop();
      if (focus) focuses.forEach((cb) => cb(focus.fieldId));
    } catch {
      // The frame is reloading or gone: try again on the next tick.
    }
    if (!stopped) setTimeout(poll, POLL_MS);
  }
  setTimeout(poll, POLL_MS);

  const subscribe = <T>(set: Set<T>, cb: T) => {
    set.add(cb);
    return () => void set.delete(cb);
  };

  const form: WebFrameForm = {
    // PdfForm needs a kind; nothing reads it for web forms (FormRef.kind is "web").
    kind: "acroform",
    url: first.url ?? "",
    collectFields: () => fields,
    applyValues(next, options) {
      const known = Object.keys(next).filter((id) => ids.has(id));
      if (!options?.merge) for (const id of Object.keys(values)) delete values[id];
      for (const id of known) {
        if (next[id]) values[id] = next[id];
        else delete values[id]; // "" clears the field (#72)
      }
      call("applyValues", [Object.fromEntries(known.map((id) => [id, next[id]])), options ?? {}]).catch(() => {});
      return { applied: known, missing: Object.keys(next).filter((id) => !ids.has(id)), invalid: [] } as ApplyResult;
    },
    undo() {
      void form.undoAsync();
      return { restored: 0 };
    },
    async undoAsync() {
      const r = (await call<{ restored: number }>("undo")) ?? { restored: 0 };
      Object.keys(values).forEach((id) => delete values[id]);
      Object.assign(values, (await call<Record<string, string>>("readValues")) ?? {});
      return r;
    },
    readValues(fieldIds) {
      const want = fieldIds ?? Object.keys(values);
      return Object.fromEntries(want.filter((id) => values[id]).map((id) => [id, values[id]]));
    },
    onUserInput: (cb) => subscribe(inputs, cb),
    onUserFocus: (cb) => subscribe(focuses, cb),
    onPageChange: (cb) => subscribe(changes, cb),
    pageOf: () => null,
    async focusField(fieldId, options) {
      return (await call<boolean>("focusField", [fieldId, { focus: options?.focus ?? false }])) ?? false;
    },
    markFields(marks) {
      call("markFields", [Object.fromEntries(Object.entries(marks).filter(([id]) => ids.has(id)))]).catch(() => {});
    },
    save: () => Promise.reject(new Error("A web form is submitted on the site itself")),
    async destroy() {
      stopped = true;
    },
  };
  return { form, fields };
}

/**
 * The fill session's ref for a step. Sites that swap steps in place keep one address, so each step
 * gets its own ref (#194): the known step sharing the most field ids (the same step with a
 * conditional field more or less, or one the user went back to), else a new "#pas-N" one. The
 * first step keeps the bare address. Records the step's fields in `steps`.
 */
export function stepRef(steps: Map<string, Set<string>>, base: string, fields: PdfFormField[]): string {
  const ids = new Set(fields.map((f) => f.field_id));
  const mine = [...steps.keys()].filter((r) => r === base || r.startsWith(`${base}#pas-`));
  let best: string | null = null;
  let bestShared = 0;
  for (const r of mine) {
    const shared = [...ids].filter((id) => steps.get(r)!.has(id)).length;
    if (shared > bestShared) [best, bestShared] = [r, shared];
  }
  const ref = best ?? (mine.length ? `${base}#pas-${mine.length + 1}` : base);
  steps.set(ref, ids);
  return ref;
}
