// Browser-side copy of the backend's redaction (src/backend/app/agents/redaction.py, D7), applied
// to chat input before it is shown, stored or sent (#25): the identifiers never leave the browser
// and never stay in the chat history. The backend still redacts as a second check. Keep the two
// pattern lists in step: src/backend/tests/test_redaction_parity.py runs both on the same
// examples. Word boundaries are written as Unicode-aware lookarounds, as Python's \b and \w are
// Unicode by default and JavaScript's are ASCII only.

const W = String.raw`[\p{L}\p{N}_]`;
const START = `(?<!${W})`;
const END = `(?!${W})`;

const PATTERNS: [string, RegExp][] = [
  // As written on paper too: 12345678Z, 12345678-Z, 12.345.678 Z.
  ["NIF", new RegExp(String.raw`${START}\d{2}\.?\d{3}\.?\d{3}[\s.-]?[A-HJ-NP-TV-Z]${END}`, "giu")],
  ["NIE", new RegExp(String.raw`${START}[XYZ][\s.-]?\d{7}[\s.-]?[A-HJ-NP-TV-Z]${END}`, "giu")],
  ["IBAN", new RegExp(String.raw`${START}[A-Z]{2}\d{2}(?:\s?[A-Z0-9]{4}){4,7}${END}`, "giu")],
  // Python's \b at both ends: the address starts and ends on a word character ("…org." keeps its dot).
  ["EMAIL", new RegExp(String.raw`${START}${W}[\p{L}\p{N}_.+-]*@[\p{L}\p{N}_-]+\.[\p{L}\p{N}_.-]*${W}${END}`, "gu")],
  // Nine digits from 6-9 in any grouping (699 451 230, 699.45.12.30, 93 123 45 67), +34 optional.
  ["PHONE", new RegExp(String.raw`(?<![\p{L}\p{N}_+])(?<!\d[\s.-])(?:\+34[\s.-]?)?[6789](?:[\s.-]?\d){8}(?![\s.-]?\d)${END}`, "gu")],
];

/** The text with obvious personal identifiers replaced by [NIF], [EMAIL]…, and whether any was. */
export function redact(text: string): { text: string; redacted: boolean } {
  let redacted = false;
  for (const [label, pattern] of PATTERNS) {
    text = text.replace(pattern, () => {
      redacted = true;
      return `[${label}]`;
    });
  }
  return { text, redacted };
}
