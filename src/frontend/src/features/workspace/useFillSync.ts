// Keeps the open PDF and the fill store (#71) in step, on the trusted side only:
// - answers given in the chat card are written into the PDF as they arrive, and removed answers
//   (skipped, or deleted) are emptied there;
// - values the user types into the PDF by hand are recorded as answers too;
// - the fields still to fill are outlined in the form (#166), and lose the mark once dealt with.
// Neither ever reaches the agent: it only sees the resulting statuses (D7).
import { useEffect, useRef } from "react";
import type { PdfForm } from "../../../../shared/pdf-fill/pdf-fill";
import { todoFields, useWorkspace } from "../../state/workspace";

export function useFillSync(pdfForm: PdfForm | null) {
  const answers = useWorkspace((s) => s.fill?.answers);
  const applied = useRef(new Map<string, string>());

  // A new document or form starts with nothing applied.
  useEffect(() => {
    applied.current = new Map();
  }, [pdfForm]);

  // Write new or changed card answers, merging into the current fill.
  useEffect(() => {
    if (!pdfForm || !answers) return;
    const delta = Object.fromEntries(
      Object.entries(answers).filter(([id, v]) => applied.current.get(id) !== v),
    );
    if (!Object.keys(delta).length) return;
    const { applied: ok } = pdfForm.applyValues(delta, { merge: true });
    for (const id of ok) applied.current.set(id, delta[id]);
  }, [pdfForm, answers]);

  // A field that lost its own value (ticked "Omet", or its answer deleted in the panel) is emptied
  // in the form too, so the PDF never keeps a value the panel no longer shows (#72). Fields the
  // user already emptied by hand are left alone.
  useEffect(() => {
    if (!pdfForm) return;
    const own = (f: { answers: Record<string, string>; typed: Record<string, string> }) =>
      new Set([...Object.keys(f.answers), ...Object.keys(f.typed)]);
    return useWorkspace.subscribe((s, prev) => {
      if (!s.fill || !prev.fill || s.fill.form.ref !== prev.fill.form.ref) return;
      if (s.fill.answers === prev.fill.answers && s.fill.typed === prev.fill.typed) return;
      const now = own(s.fill);
      const gone = [...own(prev.fill)].filter((id) => !now.has(id));
      if (!gone.length) return;
      const still = pdfForm.readValues(gone);
      const clear = gone.filter((id) => still[id]);
      for (const id of gone) applied.current.delete(id);
      if (clear.length) pdfForm.applyValues(Object.fromEntries(clear.map((id) => [id, ""])), { merge: true });
    });
  }, [pdfForm]);

  // Outline the fields still to fill (#166). Only sent when the set changes: for a web form each call
  // crosses to the site's frame.
  const todoKey = useWorkspace((s) => (s.fill ? todoFields(s.fill).join("\n") : ""));
  useEffect(() => {
    if (!pdfForm) return;
    pdfForm.markFields(todoKey ? todoKey.split("\n") : []);
    return () => pdfForm.markFields([]);
  }, [pdfForm, todoKey]);

  // The agent's "Ves al camp" (#69/#79): show the first highlighted field in the PDF.
  const highlighted = useWorkspace((s) => s.highlighted);
  useEffect(() => {
    if (pdfForm && highlighted.length) pdfForm.focusField(highlighted[0], { focus: false });
  }, [pdfForm, highlighted]);

  // A field focused in the PDF selects its row in the fill panel (#79).
  useEffect(() => pdfForm?.onUserFocus((id) => useWorkspace.getState().setActiveField(id)), [pdfForm]);

  // Record hand edits of fields the vault does not fill (no value, or excluded by the user, #26),
  // and of fields it already filled: an edit there replaces the vault value with the user's own
  // (#72, which can then be saved). Clearing a filled field makes it fillable again.
  useEffect(() => {
    if (!pdfForm) return;
    const pending = new Set<string>();
    let timer: ReturnType<typeof setTimeout> | undefined;
    const flush = () => {
      const { fill, setTyped } = useWorkspace.getState();
      const ids = [...pending].filter(
        (id) =>
          fill && fill.base[id] &&
          (fill.base[id] !== "autofill" || fill.withheld.includes(id) || fill.filled.includes(id)),
      );
      pending.clear();
      if (!ids.length) return;
      const values = pdfForm.readValues(ids);
      // An edit equal to the card answer is not a new value (it is the card's own write echoing).
      const own = ids.filter((id) => fill!.answers[id] !== values[id]);
      if (own.length) setTyped(values, own);
      const cleared = ids.filter((id) => fill!.filled.includes(id) && !values[id]);
      if (cleared.length) useWorkspace.getState().setFilled(fill!.filled.filter((id) => !cleared.includes(id)), true);
    };
    const off = pdfForm.onUserInput((id) => {
      pending.add(id);
      clearTimeout(timer);
      timer = setTimeout(flush, 300);
    });
    return () => {
      off();
      clearTimeout(timer);
    };
  }, [pdfForm]);
}
