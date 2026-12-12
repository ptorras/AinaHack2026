// "Llegeix les dades del document": the data in a stored document, as answers that can be saved to
// the vault. Two ways in, one way out:
// - a PDF with filled form fields (#155) is opened with pdf.js in the browser (the trusted side),
//   off screen, and its values read here;
// - anything else with text (a certificate, a flat PDF, a Word file; #157) is read by the backend,
//   which anonymises the text before its model names each value (placeholders only).
// Either way the result is fields + values; only the fields' wording goes to the mapping agent,
// as for any form (D6, D7), and the values only leave the browser to the vault API.
import { openPdfForm, type PdfForm } from "../../../../shared/pdf-fill/pdf-fill";
import { api } from "../../api/client";
import type { FillPlan, FormField, VaultDocumentMeta } from "../../api/types";
import { templateParts } from "../fill/template";
import type { SaveCandidate } from "../fill/vaultSave";
import { PDFJS_ASSETS, loadPdfjs } from "../workspace/pdfjs";

export interface DocumentData {
  /** How it was read: a PDF's form fields, or the document's text. */
  kind: PdfForm["kind"] | "text";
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

/** Documents "Llegeix les dades" can read: PDFs and Word files. */
export const canReadData = (d: VaultDocumentMeta) =>
  d.mime_type === "application/pdf" || d.mime_type === "application/vnd.openxmlformats-officedocument.wordprocessingml.document";

/** The document's data: a PDF's filled form fields when it has any, its text otherwise. */
export async function readDocumentData(doc: VaultDocumentMeta): Promise<DocumentData> {
  if (doc.mime_type === "application/pdf") {
    const form = await readFormFields(doc.id);
    if (form.fields.length) return { kind: form.kind, ...(await mapped(doc.id, form.kind, form.fields, form.values)) };
  }
  const { fields, values } = await api.vault.documents.readText(doc.id);
  if (!fields.length) return { kind: "text", candidates: [], skipped: 0 };
  return { kind: "text", ...(await mapped(doc.id, "flat", fields, values)) };
}

/** Only the fields' wording goes to the mapping agent, never a value. */
async function mapped(id: number, kind: PdfForm["kind"], fields: FormField[], values: Record<string, string>) {
  const plan = await api.forms.map({ kind: "pdf", ref: `vault-document:${id}`, pdf_kind: kind }, fields);
  return documentCandidates(fields, values, plan);
}

/** Open the stored PDF off screen and read its filled fields and their values. */
async function readFormFields(documentId: number): Promise<{ kind: PdfForm["kind"]; fields: FormField[]; values: Record<string, string> }> {
  const { blob } = await api.vault.documents.download(documentId, "read-data");
  return withPdf(new Uint8Array(await blob.arrayBuffer()), (form) => {
    const fields: FormField[] = form.kind === "flat" ? [] : form.collectFields();
    const values = fields.length ? form.readValues() : {};
    // Only the fields that hold data are mapped.
    return { kind: form.kind, fields: fields.filter((f) => values[f.field_id]?.trim()), values };
  });
}
