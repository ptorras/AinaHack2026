// A form the assistant can work on (#104): a PDF in pdf.js, a web page through the extension's
// content script (#105), or a Word document through Office.js (#106). The fill panel and the chat
// only talk to this interface, so the same UI runs in the Workspace, the extension and Word.
//
// Every call may answer synchronously (pdf.js) or with a promise (hosts across postMessage or
// Office.js). Values read from the host stay on the trusted side: never send them to the agent.

import type { ApplyResult, PdfFormField } from "./pdf-fill/pdf-fill";

export type FormHostField = PdfFormField;
type MaybePromise<T> = T | Promise<T>;

export interface FormHostInfo {
  /** What the user sees as the document's name: page title, file name. */
  title: string;
  /** FormRef for the backend (`/forms/map`, `/forms/explain`, `/forms/ask`). */
  kind: "pdf" | "web" | "docx";
  ref: string;
}

export interface FormHost {
  /** Optional: hosts outside the Workspace describe their document (the Workspace knows it already). */
  info?(): MaybePromise<FormHostInfo>;
  collectFields(): MaybePromise<FormHostField[]>;
  /** `merge`: add to the current values instead of undoing the previous apply first. */
  applyValues(values: Record<string, string>, options?: { merge?: boolean }): MaybePromise<ApplyResult>;
  undo(): MaybePromise<{ restored: number }>;
  /** Non-empty current values, as text. Trusted side only. */
  readValues(fieldIds?: string[]): MaybePromise<Record<string, string>>;
  /** Show the field to the user (scroll, highlight, select); `focus` also puts the cursor in it. */
  focusField(fieldId: string, options?: { focus?: boolean }): MaybePromise<boolean>;
  /** Called with the field_id whenever the user edits a field by hand. Returns unsubscribe. */
  onUserInput(callback: (fieldId: string) => void): () => void;
  /** Called with the field_id whenever the user moves into a field. Returns unsubscribe. */
  onUserFocus(callback: (fieldId: string) => void): () => void;
  /** 1-based page of a field (PDFs), for grouping the panel's rows. */
  pageOf?(fieldId: string): number | null;
}

// postMessage bridge between the embedded assistant (/embed?host=parent) and the page that hosts
// it (the extension's side panel). The embed only accepts messages from its parent window, and
// only after the parent says hello from an extension origin (or the app's own origin, for the test
// page); from then on it posts only to that origin, so a site framing the embed receives nothing.
//   embed  → parent: { aina: "embed-ready" }               (no data; posted to "*")
//   parent → embed:  { aina: "host-hello" }                 (fixes the parent's origin)
//   embed  → parent: { aina: "host-call", id, method, args }
//   parent → embed:  { aina: "host-result", id, ok, data?, error? }
//   parent → embed:  { aina: "host-event", event: "input" | "focus" | "changed", fieldId? }
//                    "changed": the page or document changed; the embed collects the fields again.
export type BridgeMessage =
  | { aina: "embed-ready" }
  | { aina: "host-hello" }
  | { aina: "host-call"; id: number; method: keyof FormHost; args: unknown[] }
  | { aina: "host-result"; id: number; ok: boolean; data?: unknown; error?: string }
  | { aina: "host-event"; event: "input" | "focus" | "changed"; fieldId?: string };
