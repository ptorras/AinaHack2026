// Mirror of src/backend/app/schemas.py. Change both together (see design/architecture.md).

// ---------- catalogue
/** Application period (#139). Out-of-term procedures are shown, greyed out, but not started. */
export type TermStatus = "open" | "upcoming" | "closed" | "no_term";

export interface TermInfo {
  term_status: TermStatus;
  next_opening?: string | null; // ISO date, when the catalogue has it
  in_term: boolean; // open or no_term: can be applied for now
}

export interface ProcedureSummary extends TermInfo {
  id: string;
  title: string;
  summary: string;
  categories: string[][];
  profiles: string[];
  online: boolean;
  organism: string;
  score?: number | null;
}

export interface CategoryNode {
  name: string;
  path: string[];
  count: number;
  children: CategoryNode[];
}

/** Procedure finder (#93): POST /procedures/find. */
export interface FoundProcedure extends TermInfo {
  id: string;
  title: string;
  url: string | null;
  reason: string;
  organism: string;
}

export interface FinderSearch {
  query: string;
  tipus: string | null;
  profile: string | null;
  results: string[];
}

export interface FinderResult {
  procedures: FoundProcedure[];
  question: string | null;
  searches: FinderSearch[];
  fallback: "model_unavailable" | "no_answer" | null;
}

export type ChannelKind =
  | "internet" | "presencial" | "videoatencio" | "telefonic" | "email" | "postal" | "mobil";

export interface Channel {
  kind: ChannelKind;
  description: string;
  notice: string;
  url?: string | null;
  form_title?: string | null;
  form_url?: string | null;
}

export interface Step {
  id: string;
  title: string;
  description: string;
  notice: string;
  deadlines: [string | null, string | null][];
  channels: Channel[];
}

export interface Modality {
  id: string;
  title: string;
  deadlines: string;
  fees: string;
  documentation: string;
  other_documentation: string;
  requirements: string;
  plain_language: boolean;
  steps: Step[];
}

export interface ProcedureForm {
  title: string;
  url: string;
  format: "pdf" | "docx" | "xlsx";
  modality: string;
}

/** A procedure to do before or after (#23); ext:<slug> ids are outside the catalogue. */
export interface RelatedProcedure {
  id: string;
  title: string;
  url: string | null; // official page; for ext: ones, the curated source
  kind: "before" | "after";
  source: "curat" | "text";
  evidence: string;
  in_catalogue: boolean;
}

export interface ProcedureDetail extends ProcedureSummary {
  description: string;
  audience: string;
  source_urls: string[];
  modalities: Modality[];
  url: string | null;
  online_urls: string[];
  forms: ProcedureForm[];
  related: RelatedProcedure[];
}

export type RequirementKind = "form" | "document" | "in_person" | "payment" | "info";

export interface Requirement {
  id: string;
  kind: RequirementKind;
  title: string;
  description: string;
  form_url?: string | null;
  form_format?: "pdf" | "web" | "docx" | "xlsx" | "unknown" | null;
  submit_to?: string | null;
  regulation?: string | null;
}

export interface FlowNode {
  step_id: string;
  title: string;
  kind: RequirementKind;
  requirements: Requirement[];
  next: string[];
}

export interface ProcedureFlow {
  procedure_id: string;
  modality_id: string;
  nodes: FlowNode[];
  source: "curated" | "llm" | "raw";
  generated_at?: string | null;
}

// ---------- vault
export type ValueType = "string" | "date" | "number" | "boolean" | "file";

export interface VaultKeyMeta {
  id: number;
  key: string;
  value_type: ValueType;
  /** The key's label and description (vault_keys), not per entry. */
  label: string;
  description: string;
  created_at: string;
  expires_at?: string | null;
  source?: string | null;
  /** The stored document the value was read from, when source is "document" (#67). */
  source_document_id?: number | null;
  has_value: boolean;
}

export type EntrySource = "manual" | "snapshot" | "form" | "document";

/** A file kept in the vault (#67). Nothing here is secret: the bytes are encrypted on disk and
 * the title comes from public data, never from the user's file name. */
export type DocumentKind = "upload" | "filled_form";
export interface VaultDocumentMeta {
  id: number;
  kind: DocumentKind;
  mime_type: string;
  size: number;
  title: string;
  procedure_id?: string | null;
  created_at: string;
  download_name: string;
  /** #145: same kind, procedure and title = versions of one document, numbered by save order. */
  version: number;
  versions: number;
  /** #155: when "Llegeix les dades" last saved its data to the vault; null if never. */
  data_read_at?: string | null;
}
/** #157: the personal data read from a document's text. `field_id` is the value's placeholder. */
export interface DocumentReading { fields: FormField[]; values: Record<string, string> }
/** 409 body of POST /vault/documents: the same bytes are already stored. */
export interface DuplicateDocument { detail: string; document: VaultDocumentMeta }
export interface VaultDocumentUpload {
  kind?: DocumentKind;
  /** From public data (form title, key label): never the file name. */
  title?: string;
  procedure_id?: string | null;
}

export interface VaultEntryWrite {
  key: string;
  /** Defaults to the key's; must match it. */
  value_type?: ValueType | null;
  value: string;
  expires_at?: string | null;
  source?: EntrySource;
  /** Required when source is "document". */
  source_document_id?: number | null;
  /** Define the key in the same call when it does not exist yet. */
  define?: VaultKeyCreate | null;
}

export interface VaultEntryUpdate {
  value?: string | null;
  expires_at?: string | null;
  /** With a new value: where it came from (#155). Left out, the entry keeps its provenance. */
  source?: EntrySource;
  source_document_id?: number | null;
}

// Vault key catalogue (#84, design/backend/vault-keys.md). Metadata only.
export type KeyOrigin = "seed" | "user" | "snapshot";
/** `name` may be Catalan words: the id is namespace + transliterated name. */
export interface VaultKeyCreate {
  namespace: string;
  name: string;
  label: string;
  description?: string;
  value_type?: ValueType;
  aliases?: string[];
}
export interface VaultKeyPatch { label?: string | null; description?: string | null; value_type?: ValueType | null }
export interface VaultKeyMerge { into: string; keep?: "source" | "target" | null }
export interface VaultKeyDef {
  key: string;
  label: string;
  description: string;
  value_type: ValueType;
  origin: KeyOrigin;
  status: "active" | "merged";
  merged_into?: string | null;
  aliases: string[];
  has_entry: boolean;
}
/** A key found by the vault key search (#85). Metadata only. */
export interface KeyCandidate {
  key: string;
  label: string;
  description: string;
  value_type: ValueType;
  score: number;
  /** The query equals the key's label or an alias. */
  exact: boolean;
  signals: Record<string, number>;
}
/** POST /vault/catalog/suggest (#86): a Catalan description of the data, never its value. */
export interface KeySuggestRequest { description: string; value_type?: ValueType | null }
export interface KeySuggestion {
  decision: "reuse" | "new" | "ask";
  /** On reuse. */
  key?: string | null;
  /** On ask: the keys it may be; on reuse: the chosen one. */
  candidates: KeyCandidate[];
  /** On new and ask: the proposed definition, for the user to edit and confirm. */
  new?: VaultKeyCreate | null;
  probabilities: Record<string, number>;
  decided_by: "exact" | "decision_model" | "chat_model" | "fallback" | "empty";
  generated_by?: "chat_model" | "slug" | null;
}
/** 409 body of POST /vault/catalog when the id exists: ask the user (vault-keys.md §5). */
export interface KeyCollision { detail: string; candidates: string[] }

export interface RevealedValue { id: number; value: string }
export interface VaultStatus { initialised: boolean; unlocked: boolean; expires_at?: string | null }

// ---------- dev (src/backend/app/api/dev.py)
export interface VaultSnapshotInfo { name: string; description: string; password: string | null; entries: number }

// ---------- forms
export interface FormField {
  field_id: string;
  label: string;
  field_type: "text" | "date" | "number" | "checkbox" | "radio" | "select" | "file";
  context: string;
  options?: string[] | null;
  /** The form itself marks the field as required (PDF flag, HTML attribute). */
  required?: boolean;
}

/** pdf_kind (PDFs, set on upload/fetch): acroform → /forms/fill, xfa → browser viewer + /forms/fill-values, flat → by hand. */
export type PdfKind = "acroform" | "xfa" | "flat";
export interface FormRef { kind: "pdf" | "web" | "docx" | "xlsx"; ref: string; pdf_kind?: PdfKind | null }
/** A field mapped to a vault key, or to a template over keys (#74). `keys`: every key it uses;
 * `vault_key` is the template's first key. Names only, never values. */
export interface FillPlanItem {
  field_id: string;
  vault_key: string | null;
  template?: string | null;
  keys: string[];
  confidence: number;
}
/** `missing`: unmapped fields, plus mapped ones with a required key that has no usable value (also
 * in `items`). `missing_keys`: per field, its keys with no usable value, optional ones included. */
export interface FillPlan {
  form: FormRef;
  items: FillPlanItem[];
  missing: string[];
  missing_keys?: Record<string, string[]>;
}
export interface FillConsent { plan: FillPlan; approved_field_ids: string[] }
export interface ConsentToken { token: string; expires_at: string }
/** /forms/fill. `answers`: values the user typed for fields the vault could not fill (D7). */
export interface FormFillRequest { consent_token: string; answers: Record<string, string> }

// Fill state sent to the agent in WorkspaceContext.fill (#68). Value-free by contract.
export type FillFieldStatus = "autofill" | "missing_value" | "unmapped" | "answered" | "skipped" | "withheld";
export interface FillFieldState extends FormField {
  status: FillFieldStatus;
  vault_key?: string | null;
  template?: string | null; // composite field (#74): key names only
}
/** `focus_field_id`: the field the user is asking about (#80), so "this field" is unambiguous. */
export interface FillContext { form: FormRef; fields: FillFieldState[]; focus_field_id?: string | null }
/** /forms/explain (#78): plain-language Catalan help per field. Value-free. */
export interface ExplainRequest { form: FormRef; fields: FormField[]; procedure_title?: string | null }
export interface FieldExplanations { explanations: Record<string, string> }
/** /forms/overview (#69): the chat's opening guide to a form's blanks. Value-free. */
export interface FillOverviewRequest { fill: FillContext; procedure_title?: string | null }
export interface FillGroup { title: string; why: string; field_ids: string[] }
export interface FillOverview { message: string; groups: FillGroup[]; optional: string[] }
/** /forms/ask (#80): a question about one field. The backend redacts personal data first. */
export interface FieldTurn { role: "user" | "assistant"; content: string }
export interface FieldQuestion {
  form: FormRef;
  field: FormField;
  question: string;
  explanation?: string | null;
  procedure_title?: string | null;
  history: FieldTurn[];
}
export interface FieldAnswer { answer: string; redacted: boolean; error?: string | null }
/** Payload of the `request_missing_value` UI action: the fields to highlight in the fill panel (#79). */
export interface MissingValueRequest { form: FormRef; fields: FormField[]; reason?: string | null }
/** /forms/fill-values: values for the approved fields only. Single use per consent token. */
export interface FillValues { values: Record<string, string> }
/** /forms/fill only. answers: values the user typed (fill panel or the form); never sent to the agent. */
export interface FormFillRequest { consent_token: string; answers: Record<string, string> }

// ---------- cases
export type StepStatus = "pending" | "in_progress" | "done" | "skipped";

export interface Case {
  id: number;
  procedure_id: string;
  modality_id?: string | null;
  title: string;
  created_at: string;
  step_status: Record<string, StepStatus>;
  documents: string[];
  previous_case_id?: number | null;
}

export interface CaseCreate { procedure_id: string; modality_id?: string | null; previous_case_id?: number | null }
export interface CaseUpdate { modality_id?: string | null; step_status?: Record<string, StepStatus> | null }

// ---------- chat
export interface WorkspaceContext {
  tab: "workspace" | "vault";
  procedure_id?: string | null;
  modality_id?: string | null;
  step_id?: string | null;
  case_id?: number | null;
  filters: Record<string, unknown>;
  fill?: FillContext | null; // the form being filled (D7); never contains values
}

export type UIActionType =
  | "select_procedure" | "select_step" | "set_filters"
  | "set_step_status" | "open_fill" | "request_missing_value" | "leave_scope";

/** Conversation scope of a /chat request (#20), derived from the context; see threadKey(). */
export type ChatScope = "discovery" | "procedure" | "fill";

export interface UIAction { type: UIActionType; payload: Record<string, unknown> }

export interface ChatMessage {
  role: "user" | "assistant";
  content: string;
  procedure_id?: string | null;
  step_id?: string | null;
  thread?: string | null; // discovery | proc:<id> | fill:<ref> | field:<ref>#<field_id>
  procedures?: FoundProcedure[]; // procedures an assistant reply found (#110); sent back in history
}

export interface ChatRequest { message: string; context: WorkspaceContext; history: ChatMessage[] }
export interface ChatResponse { message: ChatMessage; ui_actions: UIAction[]; scope: ChatScope; redacted: boolean }
/** POST /chat/stream events (#112), in order: thinking/tool/delta/reset as the agent works, done last. */
export type ChatStreamEvent =
  | { type: "thinking" }
  | { type: "tool"; name: string }
  | { type: "delta"; text: string }
  | { type: "reset" }
  | { type: "done"; response: ChatResponse };
