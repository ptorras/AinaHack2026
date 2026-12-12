// Display side of composite-field templates (#74). The backend parses, validates and renders
// templates (app/forms/template.py); here we only split one into text and key slots to show it
// as key chips. Never renders values.

export type TemplatePart =
  | { text: string }
  | { key: string; optional: boolean; filters: string[] };

const SLOT = /\{\{|\}\}|\{([^{}]*)\}/g;

export function templateParts(template: string): TemplatePart[] {
  const parts: TemplatePart[] = [];
  let last = 0;
  const pushText = (s: string) => {
    if (!s) return;
    const prev = parts[parts.length - 1];
    if (prev && "text" in prev) prev.text += s;
    else parts.push({ text: s });
  };
  for (const m of template.matchAll(SLOT)) {
    pushText(template.slice(last, m.index));
    last = m.index! + m[0].length;
    if (m[1] === undefined) {
      pushText(m[0][0]); // "{{" or "}}": a literal brace
      continue;
    }
    const [head, ...filters] = m[1].split("|").map((s) => s.trim());
    const optional = head.endsWith("?");
    parts.push({ key: optional ? head.slice(0, -1).trim() : head, optional, filters });
  }
  pushText(template.slice(last));
  return parts;
}

/** Short Catalan name of what a filter takes from the value, for the chip. */
const FILTER_LABEL: Record<string, string> = {
  day: "dia",
  month: "mes",
  year: "any",
  age: "edat",
  is_adult: "major d'edat?",
  doc_type: "tipus de document",
  "iban:country": "país",
  "iban:check": "control IBAN",
  "iban:entity": "entitat",
  "iban:office": "oficina",
  "iban:dc": "DC",
  "iban:account": "compte",
  "pis_porta:pis": "pis",
  "pis_porta:porta": "porta",
  upper: "majúscules",
  digits: "només xifres",
};

export function filterLabel(filters: string[]): string | null {
  const shown = filters
    .map((f) => FILTER_LABEL[f] ?? FILTER_LABEL[f.split(":")[0]] ?? (f.startsWith("date:") ? f.slice(5) : null))
    .filter(Boolean);
  return shown.length ? shown.join(", ") : null;
}
