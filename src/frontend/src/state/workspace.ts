// Single source of truth shared by the Workspace, the Vault tab and the chat (D10).
// The chat sends `context()` with every message and applies the returned UI actions here,
// so the chat can drive the UI and the UI always tells the chat where the user is.
import { create } from "zustand";
import type { ChatMessage, StepStatus, UIAction, WorkspaceContext } from "../api/types";

type Tab = WorkspaceContext["tab"];

interface WorkspaceState {
  tab: Tab;
  procedureId: string | null;
  modalityId: string | null;
  stepId: string | null;
  caseId: number | null;
  filters: Record<string, unknown>;
  messages: ChatMessage[];
  pendingFill: Record<string, unknown> | null; // payload of open_fill / request_missing_value

  setTab: (tab: Tab) => void;
  selectProcedure: (id: string | null, modalityId?: string | null) => void;
  selectStep: (id: string | null) => void;
  setFilters: (f: Record<string, unknown>) => void;
  setCase: (id: number | null) => void;
  addMessage: (m: ChatMessage) => void;
  setPendingFill: (p: Record<string, unknown> | null) => void;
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

  setTab: (tab) => set({ tab }),
  selectProcedure: (procedureId, modalityId = null) =>
    set({ procedureId, modalityId, stepId: null, caseId: null, tab: "workspace" }),
  selectStep: (stepId) => set({ stepId }),
  setFilters: (filters) => set({ filters }),
  setCase: (caseId) => set({ caseId }),
  addMessage: (m) => set((s) => ({ messages: [...s.messages, m] })),
  setPendingFill: (pendingFill) => set({ pendingFill }),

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
