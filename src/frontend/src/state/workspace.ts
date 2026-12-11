// Single source of truth shared by the Workspace, the Vault tab and the chat (D10).
// The chat sends `context()` with every message and applies the returned UI actions here,
// so the chat can drive the UI and the UI always tells the chat where the user is.
import { create } from "zustand";
import type { ChatMessage, FormField, FormRef, StepStatus, UIAction, WorkspaceContext } from "../api/types";
import type { PdfForm } from "../../../shared/pdf-fill/pdf-fill";

/** A PDF shown in the Workspace viewer: a URL the browser can fetch, or a local file. */
export type PdfSource = { title: string } & ({ url: string } | { file: File });

type Tab = WorkspaceContext["tab"];

/** A non-PDF form whose fields were inspected by the backend, shown as a field → key plan (#64). */
export interface FormMapping { title: string; form: FormRef; fields: FormField[] }

interface WorkspaceState {
  tab: Tab;
  procedureId: string | null;
  modalityId: string | null;
  stepId: string | null;
  caseId: number | null;
  filters: Record<string, unknown>;
  messages: ChatMessage[];
  pendingFill: Record<string, unknown> | null; // payload of open_fill / request_missing_value
  pdf: PdfSource | null; // PDF open in the Workspace viewer (#47)
  pdfForm: PdfForm | null; // its live form: collectFields / applyValues / undo, for the fill dialog (#26)
  mapping: FormMapping | null; // DOCX (or other server-inspected) form shown as a mapping plan

  setTab: (tab: Tab) => void;
  selectProcedure: (id: string | null, modalityId?: string | null) => void;
  selectStep: (id: string | null) => void;
  setFilters: (f: Record<string, unknown>) => void;
  setCase: (id: number | null) => void;
  addMessage: (m: ChatMessage) => void;
  setPendingFill: (p: Record<string, unknown> | null) => void;
  openPdf: (source: PdfSource) => void;
  closePdf: () => void;
  setPdfForm: (form: PdfForm | null) => void;
  openMapping: (m: FormMapping) => void;
  closeMapping: () => void;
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
  pendingFill: null,
  pdf: null,
  pdfForm: null,
  mapping: null,

  setTab: (tab) => set({ tab }),
  selectProcedure: (procedureId, modalityId = null) =>
    set({ procedureId, modalityId, stepId: null, caseId: null, tab: "workspace" }),
  selectStep: (stepId) => set({ stepId }),
  setFilters: (filters) => set({ filters }),
  setCase: (caseId) => set({ caseId }),
  addMessage: (m) => set((s) => ({ messages: [...s.messages, m] })),
  setPendingFill: (pendingFill) => set({ pendingFill }),
  openPdf: (pdf) => set({ pdf, pdfForm: null, mapping: null, tab: "workspace" }),
  closePdf: () => set({ pdf: null, pdfForm: null }),
  setPdfForm: (pdfForm) => set({ pdfForm }),
  openMapping: (mapping) => set({ mapping, pdf: null, pdfForm: null, tab: "workspace" }),
  closeMapping: () => set({ mapping: null }),

  context: () => {
    const s = get();
    return {
      tab: s.tab,
      procedure_id: s.procedureId,
      modality_id: s.modalityId,
      step_id: s.stepId,
      case_id: s.caseId,
      filters: s.filters,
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
        case "request_missing_value":
          s.setPendingFill({ type: a.type, ...p });
          break;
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
