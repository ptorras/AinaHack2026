// Types for pdf-fill.js (used by the TypeScript frontend).

export type FieldMark = "missing" | "optional" | "done";

export interface PdfFormField {
  field_id: string;
  label: string;
  field_type: "text" | "date" | "number" | "checkbox" | "radio" | "select" | "file";
  context: string;
  options: string[] | null;
  /** The form itself marks the field as required. */
  required?: boolean;
}

export interface ApplyResult {
  applied: string[];
  missing: string[];
  invalid: { id: string; reason: string }[];
}

export interface PdfForm {
  kind: "acroform" | "xfa" | "flat";
  collectFields(): PdfFormField[];
  /** `merge`: add to the current fill instead of undoing the previous apply first. */
  applyValues(values: Record<string, string>, options?: { merge?: boolean }): ApplyResult;
  undo(): { restored: number };
  /** Non-empty current values, as text. Trusted side only: never send them to the agent. */
  readValues(fieldIds?: string[]): Record<string, string>;
  /** Called with the field_id whenever the user edits a field by hand. Returns unsubscribe. */
  onUserInput(callback: (fieldId: string) => void): () => void;
  /** Called with the field_id whenever the user focuses a field in the PDF. Returns unsubscribe. */
  onUserFocus(callback: (fieldId: string) => void): () => void;
  /** 1-based page of a field, or null. */
  pageOf(fieldId: string): number | null;
  /** Scroll to the field, highlight it and focus it. Resolves to false if it never rendered. */
  focusField(fieldId: string, options?: { timeout?: number; focus?: boolean }): Promise<boolean>;
  /** Persistent marks: filled, required and empty, optional and empty. Replaces the previous set ({} clears). */
  markFields(marks: Record<string, FieldMark>): void;
  save(): Promise<Uint8Array>;
  destroy(): Promise<void>;
}

export function openPdfForm(options: {
  pdfjsLib: unknown;
  viewerLib: unknown;
  container: HTMLElement;
  source: { url: string } | { data: Uint8Array };
  assetsBase?: string;
}): Promise<PdfForm>;

/** The fields of a pdf.js document opened with `enableXfa: true`, without a viewer (tests). Each
 * field's `context` is the heading of its section (#129, #136). */
export function describeFields(pdf: unknown): Promise<PdfFormField[]>;
