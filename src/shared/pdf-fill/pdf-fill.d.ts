// Types for pdf-fill.js (used by the TypeScript frontend).

export interface PdfFormField {
  field_id: string;
  label: string;
  field_type: "text" | "date" | "number" | "checkbox" | "radio" | "select" | "file";
  context: string;
  options: string[] | null;
}

export interface ApplyResult {
  applied: string[];
  missing: string[];
  invalid: { id: string; reason: string }[];
}

export interface PdfForm {
  kind: "acroform" | "xfa" | "flat";
  collectFields(): PdfFormField[];
  applyValues(values: Record<string, string>): ApplyResult;
  undo(): { restored: number };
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
