// FormHost across postMessage (#104): the embedded assistant asks its parent page (the extension's
// side panel, #105) to collect, apply, read and focus; the parent forwards user edits and focus.
// Protocol and trust rules: src/shared/form-host.d.ts (BridgeMessage).
import type { BridgeMessage, FormHost, FormHostField, FormHostInfo } from "../../../../shared/form-host";
import type { ApplyResult } from "../../../../shared/pdf-fill/pdf-fill";

type Listener = (fieldId: string) => void;
export type ParentHost = FormHost & {
  /** The page or document changed: collect the fields again. */
  onChanged(cb: () => void): () => void;
  close(): void;
};

const TIMEOUT_MS = 15_000;

export function isTrustedParentOrigin(origin: string, self = location.origin): boolean {
  return /^(chrome|moz)-extension:\/\/[a-z0-9-]+$/i.test(origin) || origin === self;
}

export function connectParentHost(win: Window = window): ParentHost {
  const parent = win.parent;
  if (!parent || parent === win) throw new Error("no parent window");
  let origin: string | null = null; // set by the parent's hello
  let seq = 0;
  const pending = new Map<number, { resolve: (v: unknown) => void; reject: (e: Error) => void; timer: ReturnType<typeof setTimeout> }>();
  const queued: BridgeMessage[] = [];
  const listeners = { input: new Set<Listener>(), focus: new Set<Listener>(), changed: new Set<Listener>() };

  function post(m: BridgeMessage) {
    if (origin) parent.postMessage(m, origin);
    else queued.push(m); // nothing leaves before the hello
  }

  function onMessage(e: MessageEvent) {
    if (e.source !== parent || !isTrustedParentOrigin(e.origin, win.location.origin)) return;
    const m = e.data as BridgeMessage;
    if (!m || typeof m !== "object" || !("aina" in m)) return;
    if (m.aina === "host-hello") {
      if (origin && origin !== e.origin) return; // the first trusted parent wins
      origin = e.origin;
      queued.splice(0).forEach(post);
    } else if (origin !== e.origin) {
      return;
    } else if (m.aina === "host-result") {
      const p = pending.get(m.id);
      if (!p) return;
      pending.delete(m.id);
      clearTimeout(p.timer);
      if (m.ok) p.resolve(m.data);
      else p.reject(new Error(m.error || "host error"));
    } else if (m.aina === "host-event") {
      listeners[m.event]?.forEach((cb) => cb(m.fieldId ?? ""));
    }
  }
  win.addEventListener("message", onMessage);
  parent.postMessage({ aina: "embed-ready" } satisfies BridgeMessage, "*"); // carries no data

  function call<T>(method: keyof FormHost, ...args: unknown[]): Promise<T> {
    const id = ++seq;
    return new Promise<T>((resolve, reject) => {
      const timer = setTimeout(() => {
        pending.delete(id);
        reject(new Error(`${String(method)}: el formulari no respon`));
      }, TIMEOUT_MS);
      pending.set(id, { resolve: resolve as (v: unknown) => void, reject, timer });
      post({ aina: "host-call", id, method, args });
    });
  }
  const on = (set: Set<Listener>, cb: Listener) => {
    set.add(cb);
    return () => void set.delete(cb);
  };

  return {
    info: () => call<FormHostInfo>("info"),
    collectFields: () => call<FormHostField[]>("collectFields"),
    applyValues: (values, options) => call<ApplyResult>("applyValues", values, options ?? {}),
    undo: () => call<{ restored: number }>("undo"),
    readValues: (ids) => call<Record<string, string>>("readValues", ids ?? null),
    focusField: (id, options) => call<boolean>("focusField", id, options ?? {}),
    onUserInput: (cb) => on(listeners.input, cb),
    onUserFocus: (cb) => on(listeners.focus, cb),
    onChanged: (cb) => on(listeners.changed, () => cb()),
    close() {
      win.removeEventListener("message", onMessage);
      pending.forEach((p) => clearTimeout(p.timer));
      pending.clear();
    },
  };
}
