// Starts the fill session of the open form as soon as its fields are known (#126): maps them to
// vault keys (#21), asks for plain-language help (#78) and for the chat's overview (#69). The
// viewer that owns the fields calls it; the side panel shows the result from the store.
import { useEffect } from "react";
import { api } from "../../api/client";
import type { FormField, FormRef } from "../../api/types";
import { fillContext, useWorkspace } from "../../state/workspace";

// In-flight requests by key: the same request made twice while pending is sent once, so React's
// dev double-mount (StrictMode) or a quick re-render doesn't send each LLM call twice.
const inflight = new Map<string, Promise<unknown>>();
function shared<T>(key: string, make: () => Promise<T>): Promise<T> {
  let p = inflight.get(key) as Promise<T> | undefined;
  if (!p) {
    p = make().finally(() => setTimeout(() => inflight.delete(key), 1000));
    inflight.set(key, p);
  }
  return p;
}

export function useFillSession(title: string, form: FormRef | null, fields: FormField[]) {
  useEffect(() => {
    if (!form || !fields.length) return;
    const { startFill, setExplanations, setFillLoad, setGuiding } = useWorkspace.getState();
    let cancelled = false;
    const load = { ref: form.ref, title, mapping: true, explaining: false, error: null };
    setFillLoad(load);
    setGuiding(form.ref, true); // until the overview is posted, or known not to come
    // The explanations don't depend on the plan: both requests go out at once.
    const key = `${form.ref}|${fields.length}`;
    const plan = shared(`map|${key}`, () => api.forms.map(form, fields));
    const help = shared(`explain|${key}`, () => api.forms.explain({ form, fields, procedure_title: title }));
    plan
      .then((p) => {
        if (cancelled) return setGuiding(form.ref, false); // a newer run sets it again
        startFill(form, fields, p);
        setFillLoad({ ...load, mapping: false, explaining: true });
        guide(form, fields.length, title);
        // Explanations may have arrived first: apply them once the session exists. Without them
        // the rows only lack their help line.
        return help.then(({ explanations }) => !cancelled && setExplanations(explanations), () => {});
      })
      .then(
        () => !cancelled && setFillLoad({ ...load, mapping: false }),
        (e) => {
          setGuiding(form.ref, false);
          if (!cancelled) setFillLoad({ ...load, mapping: false, error: String(e?.message ?? e) });
        },
      );
    return () => {
      cancelled = true;
    };
  }, [form?.ref, fields]); // eslint-disable-line react-hooks/exhaustive-deps
}

/** The chat's opening guide to the blanks (#69), once per form. Value-free: statuses only. */
function guide(form: FormRef, n: number, title: string) {
  const s = useWorkspace.getState();
  if (!s.fill || s.fill.form.ref !== form.ref || s.fill.guided) return s.setGuiding(form.ref, false);
  s.setGuiding(form.ref, true);
  shared(`overview|${form.ref}|${n}`, () => api.forms.overview({ fill: fillContext(s.fill!), procedure_title: title }))
    .then(
      (ov) => useWorkspace.getState().guideFill(form.ref, ov),
      () => {}, // the fields view works without it
    )
    .finally(() => useWorkspace.getState().setGuiding(form.ref, false));
}
