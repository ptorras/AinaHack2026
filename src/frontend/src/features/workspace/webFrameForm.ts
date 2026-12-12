// The official site's form inside the Workspace web view (#116), as the fill panel's form handle.
// In the desktop app Electron's preload gives window.ainaDesktop.frameCall, which runs
// src/extension/frame-form.js in the site's frame; in a plain browser the extension offers the same
// call (#179). Calls cross processes and are asynchronous, while
// the fill panel (on main) expects PdfForm's synchronous methods, so this keeps the fields and the
// current values in memory and sends writes without waiting. When #104's FormHost (which allows
// promises) lands, this becomes a FormHost with the same methods.
// Values read here stay on the trusted side: the agent only ever sees statuses (D7).
import type { ApplyResult, PdfForm, PdfFormField } from "../../../../shared/pdf-fill/pdf-fill";

type FrameReply<T> = { data: T; fresh: boolean; url?: string };
interface Desktop {
  frameCall<T>(method: string, args?: unknown[]): Promise<FrameReply<T>>;
}
type FrameEvent = { event: "input" | "focus"; fieldId: string };

/** Electron's preload bridge: there official sites that refuse framing still load (#116). */
export const electron = (window as { ainaDesktop?: Desktop }).ainaDesktop ?? null;

const CALL_TIMEOUT_MS = 20_000;

/**
 * The browser extension's bridge (#179): same calls and replies as Electron's, relayed over
 * postMessage to src/extension/app-bridge.js, which flags the page before the app's scripts run.
 * Only sites that allow framing show up in a plain browser.
 */
function extensionBridge(): Desktop | null {
  if (!document.documentElement.dataset.ainaExtension) return null;
  type Pending = { resolve: (r: FrameReply<unknown>) => void; reject: (e: Error) => void };
  const pending = new Map<number, Pending>();
  let next = 0;
  window.addEventListener("message", (e) => {
    if (e.source !== window || e.origin !== location.origin) return;
    const m = e.data as { aina?: string; id: number; ok: boolean; data: unknown; fresh: boolean; url?: string; error?: string };
    if (m?.aina !== "frame-result") return;
    const p = pending.get(m.id);
    if (!p) return;
    pending.delete(m.id);
    if (m.ok) p.resolve({ data: m.data, fresh: !!m.fresh, url: m.url });
    else p.reject(new Error(m.error || "L'extensió no respon"));
  });
  return {
    frameCall<T>(method: string, args: unknown[] = []) {
      return new Promise<FrameReply<T>>((resolve, reject) => {
        const id = ++next;
        pending.set(id, { resolve: resolve as Pending["resolve"], reject });
        setTimeout(() => {
          if (pending.delete(id)) reject(new Error("L'extensió no respon"));
        }, CALL_TIMEOUT_MS);
        window.postMessage({ aina: "frame-call", id, method, args }, location.origin);
      });
    },
  };
}

/** How the app reaches the site in its web view: the desktop app, else the extension, else none. */
export const desktop = electron ?? extensionBridge();

const POLL_MS = 600;

export interface WebFrameForm extends PdfForm {
  url: string;
  /** Called when the site moved to another page: the fields are stale, collect again. */
  onPageChange(callback: () => void): () => void;
  /** The real undo result (undo() itself can only answer after the round trip). */
  undoAsync(): Promise<{ restored: number }>;
}

/** Collect the fields of the site open in the web view. Throws without the desktop app or the extension. */
export async function openWebFrameForm(): Promise<{ form: WebFrameForm; fields: PdfFormField[] }> {
  if (!desktop) throw new Error("Needs the desktop app or the browser extension");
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
