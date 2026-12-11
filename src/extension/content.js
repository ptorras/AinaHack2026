// Injected into the active tab on demand (never automatically).
// collectFields(): FormField[] from inputs/selects/textareas — labels, name, id, aria-label,
//   placeholder and nearby headings as `context`. NEVER read or send current input values.
// applyValues(values): write field_id → value, dispatch input/change events, highlight filled
//   fields, and support undo (the "erasure" in the overview).
// TODO(extension issue): implement both and wire them to chrome.runtime messages.
