// Keeps the open form (any FormHost: PDF, web page, Word, #104) and the fill store (#71) in step,
// on the trusted side only:
// - answers given in the chat card are written into the PDF as they arrive;
// - values the user types into the PDF by hand are recorded as answers too.
// Neither ever reaches the agent: it only sees the resulting statuses (D7).
import { useEffect, useRef } from "react";
import type { FormHost } from "../../../../shared/form-host";
import { useWorkspace } from "../../state/workspace";

export function useFillSync(host: FormHost | null) {
  const answers = useWorkspace((s) => s.fill?.answers);
  const applied = useRef(new Map<string, string>());

  // A new document or form starts with nothing applied.
  useEffect(() => {
    applied.current = new Map();
  }, [host]);

  // Write new or changed card answers, merging into the current fill.
  useEffect(() => {
    if (!host || !answers) return;
    const delta = Object.fromEntries(
      Object.entries(answers).filter(([id, v]) => applied.current.get(id) !== v),
    );
    if (!Object.keys(delta).length) return;
    // Mark them applied right away (async hosts answer later), then forget the ones that failed.
    for (const id of Object.keys(delta)) applied.current.set(id, delta[id]);
    void Promise.resolve(host.applyValues(delta, { merge: true })).then(
      ({ applied: ok }) => {
        for (const id of Object.keys(delta)) if (!ok.includes(id)) applied.current.delete(id);
      },
      () => Object.keys(delta).forEach((id) => applied.current.delete(id)),
    );
  }, [host, answers]);

  // The agent's "Ves al camp" (#69/#79): show the first highlighted field in the PDF.
  const highlighted = useWorkspace((s) => s.highlighted);
  useEffect(() => {
    if (host && highlighted.length) void host.focusField(highlighted[0], { focus: false });
  }, [host, highlighted]);

  // A field focused in the PDF selects its row in the fill panel (#79).
  useEffect(() => host?.onUserFocus((id) => useWorkspace.getState().setActiveField(id)), [host]);

  // Record hand edits of fields the vault cannot fill (autofill fields are the vault's job).
  useEffect(() => {
    if (!host) return;
    const pending = new Set<string>();
    let timer: ReturnType<typeof setTimeout> | undefined;
    const flush = async () => {
      const { fill } = useWorkspace.getState();
      const ids = [...pending].filter((id) => fill && fill.base[id] && fill.base[id] !== "autofill");
      pending.clear();
      if (!ids.length) return;
      const values = await host.readValues(ids);
      const { fill: now, setTyped } = useWorkspace.getState();
      if (!now) return;
      // An edit equal to the panel's answer is not a new value (it is the panel's own write echoing).
      const own = ids.filter((id) => now.answers[id] !== values[id]);
      if (own.length) setTyped(values, own);
    };
    const off = host.onUserInput((id) => {
      pending.add(id);
      clearTimeout(timer);
      timer = setTimeout(() => void flush().catch(() => undefined), 300);
    });
    return () => {
      off();
      clearTimeout(timer);
    };
  }, [host]);
}
