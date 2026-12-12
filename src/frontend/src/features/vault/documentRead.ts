// "Llegeix les dades del document" (#155): the data in a stored PDF's form fields, as answers that
// can be saved to the vault. The PDF is opened with pdf.js in the browser (the trusted side), off
// screen; its values are read here and never leave the browser except to the vault API. Only the
// fields' wording (label, context, options) goes to the mapping agent, as for any form (D6, D7).
import { openPdfForm, type PdfForm } from "../../../../shared/pdf-fill/pdf-fill";
import { api } from "../../api/client";
import type { FillPlan, FormField } from "../../api/types";
import { templateParts } from "../fill/template";
import type { SaveCandidate } from "../fill/vaultSave";
import { PDFJS_ASSETS, loadPdfjs } from "../workspace/pdfjs";

export interface DocumentData {
  kind: PdfForm["kind"];
  /** Fields with a value that could be saved, in document order. */
  candidates: SaveCandidate[];
  /** Fields with a value that can't be saved as one key (a template, a tick box). */
  skipped: number;
}

/** Field types whose value is text the vault can hold as it is. */
const SAVEABLE: FormField["field_type"][] = ["text", "date", "number", "select"];

/** The key a plan item fills on its own (`{key}` or a plain vault_key), or null. */
function plainKey(plan: FillPlan, fieldId: string): string | null | undefined {
  const item = plan.items.find((i) => i.field_id === fieldId);
  if (!item) return undefined; // unmapped
  if (!item.template) return item.vault_key && item.vault_key !== "today" ? item.vault_key : null;
  const parts = templateParts(item.template);
  const only = parts.length === 1 && "key" in parts[0] && !parts[0].filters.length ? parts[0].key : null;
  return only && only !== "today" ? only : null;
}

/** Candidates from the fields, their values and the mapping agent's plan. A mapped field goes to
 * its key; an unmapped one to the key-naming agent; a template (several keys, or a formatted
 * one) is skipped, since its value can't be split back into keys. */
export function documentCandidates(fields: FormField[], values: Record<string, string>, plan: FillPlan) {
  const candidates: SaveCandidate[] = [];
  let skipped = 0;
  for (const f of fields) {
    const value = values[f.field_id]?.trim();
    if (!value) continue;
    const key = plainKey(plan, f.field_id);
    if (!SAVEABLE.includes(f.field_type) || key === null) skipped++;
    else candidates.push({ field: f, value, key: key ?? null });
  }
  return { candidates, skipped };
}

/** Open a stored PDF off screen and read its filled fields' values (#158 copies them). */
export async function readStoredValues(documentId: number): Promise<Record<string, string>> {
  const { blob } = await api.vault.documents.download(documentId, "copy-version");
  return withPdf(new Uint8Array(await blob.arrayBuffer()), (form) => (form.kind === "flat" ? {} : form.readValues()));
}

/** Open PDF bytes off screen with pdf.js, run `use`, and close it. */
async function withPdf<T>(data: Uint8Array, use: (form: PdfForm) => T): Promise<T> {
  const libs = await loadPdfjs();
  // pdf.js needs a viewer container even when nothing is shown.
  const container = document.createElement("div");
  container.className = "pdf-container pdf-offscreen";
  container.innerHTML = '<div class="pdfViewer"></div>';
  document.body.append(container);
  let form: PdfForm | null = null;
  try {
    form = await openPdfForm({ ...libs, container, source: { data }, assetsBase: PDFJS_ASSETS });
    return use(form);
  } finally {
    await form?.destroy();
    container.remove();
  }
}

/** Open the stored PDF off screen, read its fields and values, map the fields. */
export async function readDocumentData(documentId: number): Promise<DocumentData> {
  const { blob } = await api.vault.documents.download(documentId, "read-data");
  const data = new Uint8Array(await blob.arrayBuffer());
  const libs = await loadPdfjs();
  // pdf.js needs a viewer container even when nothing is shown.
  const container = document.createElement("div");
  container.className = "pdf-container pdf-offscreen";
  container.innerHTML = '<div class="pdfViewer"></div>';
  document.body.append(container);
  let form: PdfForm | null = null;
  try {
    form = await openPdfForm({ ...libs, container, source: { data }, assetsBase: PDFJS_ASSETS });
    const kind = form.kind;
    const fields: FormField[] = kind === "flat" ? [] : form.collectFields();
    const values = fields.length ? form.readValues() : {};
    const withValue = fields.filter((f) => values[f.field_id]?.trim());
    if (!withValue.length) return { kind, candidates: [], skipped: 0 };
    // Only the fields that hold data are mapped; the agent sees their wording, never a value.
    const plan = await api.forms.map({ kind: "pdf", ref: `vault-document:${documentId}`, pdf_kind: kind }, withValue);
    return { kind, ...documentCandidates(withValue, values, plan) };
  } finally {
    await form?.destroy();
    container.remove();
  }
}
