// Single source of truth shared by the Workspace, the Vault tab and the chat (D10).
// The chat sends `context()` with every message and applies the returned UI actions here,
// so the chat can drive the UI and the UI always tells the chat where the user is.
import { create } from "zustand";
import type {
  ChatMessage,
  FillContext,
  FillFieldStatus,
  FillPlan,
  FormField,
  FormRef,
  MissingValueRequest,
  StepStatus,
  UIAction,
  WorkspaceContext,
} from "../api/types";
import type { PdfForm } from "../../../shared/pdf-fill/pdf-fill";
import { t } from "../i18n/ca";

/** A PDF shown in the Workspace viewer: a URL the browser can fetch, or a local file. */
export type PdfSource = { title: string } & ({ url: string } | { file: File });

type Tab = WorkspaceContext["tab"];

/** A non-PDF form whose fields were inspected by the backend, shown as a field → key plan (#64). */
export interface FormMapping { title: string; form: FormRef; fields: FormField[] }

/**
 * The form being filled (#71). Holds personal values typed by the user, so it lives in memory only:
 * never persisted, cleared when the form closes, and never sent to the agent. `context()` exposes
 * only the derived statuses (D7).
 */
export interface FillSession {
  form: FormRef;
  fields: FormField[];
  plan: FillPlan;
  base: Record<string, FillFieldStatus>; // from the plan: autofill | missing_value | unmapped
  answers: Record<string, string>; // given in the chat answer card (#70)
  typed: Record<string, string>; // typed by hand into the form
  skipped: string[];
}

/**
 * A chat message that carries an answer card (#70). The card data stays in the browser: the chat
 * sends only `role` and `content` (the card's question text) as history, never `missing` or answers.
 */
export interface CardMessage extends ChatMessage {
  missing?: MissingValueRequest;
  cardId?: string;
}

/** What a submitted card shows instead of its inputs: counts only, no values. */
export interface CardResult { answered: number; skipped: number }

let cardSeq = 0;

/** Initial statuses from the mapping plan (mirrors FillContext.from_plan in schemas.py). */
export function baseStatuses(fields: FormField[], plan: FillPlan): Record<string, FillFieldStatus> {
  const keyed = new Set(plan.items.map((i) => i.field_id));
  const missing = new Set(plan.missing);
  return Object.fromEntries(
    fields.map((f) => [
      f.field_id,
      !keyed.has(f.field_id) ? "unmapped" : missing.has(f.field_id) ? "missing_value" : "autofill",
    ]),
  );
}

export function fieldStatus(s: FillSession, fieldId: string): FillFieldStatus {
  if (s.answers[fieldId] || s.typed[fieldId]) return "answered";
  if (s.skipped.includes(fieldId)) return "skipped";
  return s.base[fieldId] ?? "unmapped";
}

const ASKABLE: FillFieldStatus[] = ["missing_value", "unmapped", "skipped"];

/** Fields the user can still be asked for. */
export function pendingFields(s: FillSession): FormField[] {
  return s.fields.filter((f) => ASKABLE.includes(fieldStatus(s, f.field_id)));
}

/** The value-free view sent to the agent. Never includes answers or typed values. */
export function fillContext(s: FillSession): FillContext {
  const key = new Map(s.plan.items.map((i) => [i.field_id, i.vault_key]));
  return {
    form: s.form,
    fields: s.fields.map((f) => ({
      field_id: f.field_id,
      label: f.label,
      field_type: f.field_type,
      context: f.context,
      options: f.options ?? null,
      status: fieldStatus(s, f.field_id),
      vault_key: key.get(f.field_id) ?? null,
    })),
  };
}

interface WorkspaceState {
  tab: Tab;
  procedureId: string | null;
  modalityId: string | null;
  stepId: string | null;
  caseId: number | null;
  filters: Record<string, unknown>;
  messages: CardMessage[];
  cards: Record<string, CardResult>; // submitted answer cards (#70)
  pendingFill: Record<string, unknown> | null; // payload of open_fill / request_missing_value
  pdf: PdfSource | null; // PDF open in the Workspace viewer (#47)
  pdfForm: PdfForm | null; // its live form: collectFields / applyValues / undo, for the fill dialog (#26)
  mapping: FormMapping | null; // DOCX (or other server-inspected) form shown as a mapping plan
  fill: FillSession | null; // the form being filled: plan, statuses and in-memory answers (#71)

  setTab: (tab: Tab) => void;
  selectProcedure: (id: string | null, modalityId?: string | null) => void;
  selectStep: (id: string | null) => void;
  setFilters: (f: Record<string, unknown>) => void;
  setCase: (id: number | null) => void;
  addMessage: (m: CardMessage) => void;
  setPendingFill: (p: Record<string, unknown> | null) => void;
  openPdf: (source: PdfSource) => void;
  closePdf: () => void;
  setPdfForm: (form: PdfForm | null) => void;
  openMapping: (m: FormMapping) => void;
  closeMapping: () => void;
  startFill: (form: FormRef, fields: FormField[], plan: FillPlan) => void;
  /** Answers from the chat card: values for some fields, others skipped. */
  answerFields: (values: Record<string, string>, skipped: string[]) => void;
  /** Values the user typed into the form itself (replaces the previous set for these fields). */
  setTyped: (values: Record<string, string>, fieldIds: string[]) => void;
  clearFill: () => void;
  /** Show an answer card in the chat for these fields (default: every pending one), as the agent
   *  does with request_missing_values. Until #69, the mapping table's buttons call this. */
  askInChat: (fieldIds?: string[], reason?: string) => void;
  submitCard: (cardId: string, values: Record<string, string>, skipped: string[]) => void;
  context: () => WorkspaceContext;
  applyActions: (actions: UIAction[]) => void;
}

export const useWorkspace = create<WorkspaceState>((set, get) => ({
  tab: "workspace",
  procedureId: null,
  modalityId: null,
  stepId: null,
  caseId: null,
  filters: {},
  messages: [],
  cards: {},
  pendingFill: null,
  pdf: null,
  pdfForm: null,
  mapping: null,
  fill: null,

  setTab: (tab) => set({ tab }),
  selectProcedure: (procedureId, modalityId = null) =>
    set({ procedureId, modalityId, stepId: null, caseId: null, tab: "workspace" }),
  selectStep: (stepId) => set({ stepId }),
  setFilters: (filters) => set({ filters }),
  setCase: (caseId) => set({ caseId }),
  addMessage: (m) => set((s) => ({ messages: [...s.messages, m] })),
  setPendingFill: (pendingFill) => set({ pendingFill }),
  openPdf: (pdf) => set({ pdf, pdfForm: null, mapping: null, fill: null, tab: "workspace" }),
  closePdf: () => set({ pdf: null, pdfForm: null, fill: null }),
  setPdfForm: (pdfForm) => set({ pdfForm }),
  openMapping: (mapping) => set({ mapping, pdf: null, pdfForm: null, fill: null, tab: "workspace" }),
  closeMapping: () => set({ mapping: null, fill: null }),
  startFill: (form, fields, plan) =>
    set((s) => ({
      fill: {
        form,
        fields,
        plan,
        base: baseStatuses(fields, plan),
        // Keep what the user already gave if the same form is re-analysed.
        answers: s.fill?.form.ref === form.ref ? s.fill.answers : {},
        typed: s.fill?.form.ref === form.ref ? s.fill.typed : {},
        skipped: s.fill?.form.ref === form.ref ? s.fill.skipped : [],
      },
    })),
  answerFields: (values, skipped) =>
    set((s) => {
      if (!s.fill) return {};
      const answered = Object.keys(values).filter((id) => values[id]);
      const answers = { ...s.fill.answers };
      for (const id of answered) answers[id] = values[id];
      const done = new Set([...answered, ...skipped]);
      return {
        fill: {
          ...s.fill,
          answers,
          skipped: [...s.fill.skipped.filter((id) => !done.has(id)), ...skipped.filter((id) => !answered.includes(id))],
        },
      };
    }),
  setTyped: (values, fieldIds) =>
    set((s) => {
      if (!s.fill) return {};
      const typed = { ...s.fill.typed };
      const answers = { ...s.fill.answers };
      for (const id of fieldIds) {
        if (values[id]) typed[id] = values[id];
        else delete typed[id];
        delete answers[id]; // the user's own edit wins over an earlier card answer
      }
      return { fill: { ...s.fill, typed, answers } };
    }),
  clearFill: () => set({ fill: null }),
  askInChat: (fieldIds, reason) => {
    const { fill, applyActions } = get();
    if (!fill) return;
    const wanted = fieldIds ? new Set(fieldIds) : null;
    const fields = pendingFields(fill).filter((f) => !wanted || wanted.has(f.field_id));
    if (!fields.length) return;
    const payload: MissingValueRequest = { form: fill.form, fields, reason: reason ?? null };
    applyActions([{ type: "request_missing_value", payload: payload as unknown as Record<string, unknown> }]);
  },
  submitCard: (cardId, values, skipped) => {
    get().answerFields(values, skipped);
    const answered = Object.values(values).filter(Boolean).length;
    set((s) => ({ cards: { ...s.cards, [cardId]: { answered, skipped: skipped.length } } }));
  },

  context: () => {
    const s = get();
    return {
      tab: s.tab,
      procedure_id: s.procedureId,
      modality_id: s.modalityId,
      step_id: s.stepId,
      case_id: s.caseId,
      filters: s.filters,
      fill: s.fill ? fillContext(s.fill) : null,
    };
  },

  applyActions: (actions) => {
    const s = get();
    for (const a of actions) {
      const p = a.payload;
      switch (a.type) {
        case "select_procedure":
          s.selectProcedure(p.procedure_id as string, (p.modality_id as string) ?? null);
          break;
        case "select_step":
          s.selectStep(p.step_id as string);
          break;
        case "set_filters":
          s.setFilters(p);
          break;
        case "set_step_status":
          // TODO(cases issue): persist via api.cases.update, then refresh the flow view.
          console.info("set_step_status", p.step_id, p.status as StepStatus);
          break;
        case "open_fill":
          s.setPendingFill({ type: a.type, ...p });
          break;
        case "request_missing_value": {
          // Shown as an answer card in the chat (#70). Values typed there go to the fill store only.
          const req = p as unknown as MissingValueRequest;
          s.addMessage({
            role: "assistant",
            content: req.reason || t.fillAskDefault(req.fields.length),
            procedure_id: s.procedureId,
            step_id: s.stepId,
            missing: req,
            cardId: `card-${++cardSeq}`,
          });
          break;
        }
      }
    }
  },
}));

/** Messages shown in the chat: those of the current procedure/step, plus untagged ones. */
export function visibleMessages(s: Pick<WorkspaceState, "messages" | "procedureId" | "stepId">) {
  return s.messages.filter(
    (m) =>
      !m.procedure_id ||
      (m.procedure_id === s.procedureId && (!m.step_id || !s.stepId || m.step_id === s.stepId)),
  );
}
