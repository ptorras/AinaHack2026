// Single source of truth shared by the Workspace, the Vault tab and the chat (D10).
// The chat sends `context()` with every message and applies the returned UI actions here,
// so the chat can drive the UI and the UI always tells the chat where the user is.
import { create } from "zustand";
import type {
  ChatMessage,
  FillContext,
  FillFieldStatus,
  FillOverview,
  FillPlan,
  FormField,
  FormRef,
  FoundProcedure,
  MissingValueRequest,
  StepStatus,
  UIAction,
  WorkspaceContext,
} from "../api/types";
import type { FieldMark, PdfForm } from "../../../shared/pdf-fill/pdf-fill";
import { onVaultChange } from "../api/client";
import { templateParts } from "../features/fill/template";
import { t } from "../i18n/ca";

/** A PDF shown in the Workspace viewer: a URL the browser can fetch, or a local file. */
export type PdfSource = { title: string } & ({ url: string } | { file: File });
// External page shown in the Workspace web view (TEMPORARY test, #116).
export type WebSource = { url: string; title: string };
// The Word document the add-in's task pane sits beside (#106): Word itself is the form viewer.
// `procedureId` is the tràmit the document was downloaded for (its AinaProcedure property).
export type WordSource = { title: string; ref: string; procedureId: string | null };

/** Where a PDF or a page goes when the app has no viewer for it (#106: in the Word add-in they
 * open outside, so the Word document stays the open form). Return true when handled. */
type OutsideOpener = (what: { pdf: PdfSource } | { web: WebSource }) => boolean;
let outside: OutsideOpener | null = null;
export function setOutsideOpener(opener: OutsideOpener | null) {
  outside = opener;
}

type Tab = WorkspaceContext["tab"];

/** What the side panel shows: the chat, or the fields of the open form. */
export type SideView = "chat" | "fields";
/** Tab of the fields view: one overview section (its index), what is left, or every field. */
/** A block of the fill overview (#69): fields that belong together, and why the form asks them. */
export interface FillSection { title: string; why: string; ids: string[] }
/** Loading the open form's fill session (mapping + explanations), shown by the fields view. */
export interface FillLoad { ref: string; title: string; mapping: boolean; explaining: boolean; error: string | null }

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
  withheld: string[]; // vault fields the user excluded from the fill (#26): left empty, never re-asked
  filled: string[]; // vault fields written into the form after consent (#26); the values stay in pdf.js
  explanations: Record<string, string>; // plain-language help per field (#78), value-free
  optional: string[]; // fields the overview flagged as likely optional / not applicable (#69)
  sections: FillSection[]; // the overview's blocks (#69), the fields view's section tabs (#126)
  guided: boolean; // the chat already posted the overview for this form (#69)
  completed: boolean; // the chat already said the required fields are done (#69)
  saved: string[]; // answered fields whose current value is saved to the vault (#72)
  savedKeys: Record<string, string>; // field → key it was saved to: an edit is saved there again
  vaultDismissed: boolean; // the user said "Ara no" to the vault prompt (#166)
}

/**
 * A chat message that points at fields of the fill panel (#79): the agent's request_missing_value
 * becomes a question plus a "Ves al camp" button. The chat never has inputs (D7).
 */
export interface ChatEntry extends ChatMessage {
  goto?: string[];
  gotoGroups?: FillSection[]; // the fill overview: one card per block (#69, #126)
  field_id?: string; // a turn of the "?" question block about this field (#80)
  id?: string; // set on messages that are updated in place (the automatic help while it loads)
  pending?: boolean; // still waiting for the answer
  streaming?: boolean; // the answer is still arriving (#112)
  redacted?: boolean; // a user message whose personal data was masked (in the browser, or by the backend) (#25)
}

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

/**
 * The plan's `missing` and `missing_keys` again, for the keys that hold a value now (mirrors
 * propose_fill_plan in agents/mapping.py). Null when nothing changed.
 */
export function replan(s: FillSession, present: Set<string>): FillPlan | null {
  const missing: string[] = [];
  const missingKeys: Record<string, string[]> = {};
  const items = new Map(s.plan.items.map((i) => [i.field_id, i]));
  for (const f of s.fields) {
    const item = items.get(f.field_id);
    if (!item) {
      missing.push(f.field_id);
      continue;
    }
    const slots = templateParts(item.template ?? `{${item.vault_key}}`).flatMap((p) =>
      "key" in p && p.key !== "today" ? [p] : [],
    );
    const absent = [...new Set(slots.map((p) => p.key).filter((k) => !present.has(k)))];
    if (absent.length) missingKeys[f.field_id] = absent;
    if (slots.some((p) => !p.optional && !present.has(p.key))) missing.push(f.field_id);
  }
  const same =
    JSON.stringify([...missing].sort()) === JSON.stringify([...s.plan.missing].sort()) &&
    JSON.stringify(missingKeys) === JSON.stringify(s.plan.missing_keys ?? {});
  return same ? null : { ...s.plan, missing, missing_keys: missingKeys };
}

/** Saved fields whose value is unchanged by an edit: a changed one shows its save button again. */
function stillSaved(s: FillSession, answers: Record<string, string>, typed: Record<string, string>): string[] {
  return s.saved.filter((id) => (answers[id] ?? typed[id]) === (s.answers[id] ?? s.typed[id]));
}

export function fieldStatus(s: FillSession, fieldId: string): FillFieldStatus {
  if (s.answers[fieldId] || s.typed[fieldId]) return "answered";
  if (s.skipped.includes(fieldId)) return "skipped";
  if (s.withheld.includes(fieldId) && s.base[fieldId] === "autofill") return "withheld";
  return s.base[fieldId] ?? "unmapped";
}

const ASKABLE: FillFieldStatus[] = ["missing_value", "unmapped", "skipped"];

/** Fields the user can still be asked for. */
export function pendingFields(s: FillSession): FormField[] {
  return s.fields.filter((f) => ASKABLE.includes(fieldStatus(s, f.field_id)));
}

/**
 * The blanks the user still has to deal with for the form to be complete (#69): missing or unmapped
 * fields that are not answered, not skipped and not flagged as likely optional.
 */
export function requiredLeft(s: FillSession): string[] {
  const optional = optionalSet(s);
  return s.fields
    .map((f) => f.field_id)
    .filter((id) => !optional.has(id) && ["missing_value", "unmapped"].includes(fieldStatus(s, id)));
}

/**
 * The fields the user still has to fill by hand, in the order the guide walks them (#166): the
 * overview's sections first, in their order, then the rest in form order. Vault fields are not here
 * (the vault prompt fills them); likely-optional ones are, after the required ones of each block.
 */
/** Likely optional: flagged by the overview, or, when the form marks some fields as required, any
 *  field it does not mark. */
function optionalSet(s: FillSession): Set<string> {
  const out = new Set(s.optional);
  if (s.fields.some((f) => f.required)) for (const f of s.fields) if (!f.required) out.add(f.field_id);
  return out;
}

export function todoFields(s: FillSession): string[] {
  const open = new Set(s.fields.map((f) => f.field_id).filter((id) => ["missing_value", "unmapped"].includes(fieldStatus(s, id))));
  const order = [...new Set([...s.sections.flatMap((sec) => sec.ids), ...s.fields.map((f) => f.field_id)])];
  const optional = optionalSet(s);
  const todo = order.filter((id) => open.has(id));
  return [...todo.filter((id) => !optional.has(id)), ...todo.filter((id) => optional.has(id))];
}

/** The outline of each field in the form (#171): filled (vault or by hand), required and empty, optional
 *  and empty. Skipped, withheld and vault fields not filled yet get none. */
export function fieldMarks(s: FillSession): Record<string, FieldMark> {
  const optional = optionalSet(s);
  const marks: Record<string, FieldMark> = {};
  for (const f of s.fields) {
    const st = fieldStatus(s, f.field_id);
    if (st === "answered" || (st === "autofill" && s.filled.includes(f.field_id))) marks[f.field_id] = "done";
    else if (st === "missing_value" || st === "unmapped") marks[f.field_id] = optional.has(f.field_id) ? "optional" : "missing";
  }
  return marks;
}

/** Vault fields not written into the form yet (and not excluded): what the vault prompt offers. */
export function vaultPending(s: FillSession): string[] {
  return s.fields.map((f) => f.field_id).filter((id) => fieldStatus(s, id) === "autofill" && !s.filled.includes(id));
}

/** Fields of a section dealt with (anything but missing or unmapped), out of its total. */
export function sectionProgress(s: FillSession, ids: string[]): { done: number; total: number } {
  const done = ids.filter((id) => !["missing_value", "unmapped"].includes(fieldStatus(s, id))).length;
  return { done, total: ids.length };
}

/** The value-free view sent to the agent. Never includes answers or typed values. */
export function fillContext(s: FillSession, focus: string | null = null): FillContext {
  const item = new Map(s.plan.items.map((i) => [i.field_id, i]));
  return {
    form: s.form,
    fields: s.fields.map((f) => ({
      field_id: f.field_id,
      label: f.label,
      field_type: f.field_type,
      context: f.context,
      options: f.options ?? null,
      status: fieldStatus(s, f.field_id),
      vault_key: item.get(f.field_id)?.vault_key ?? null,
      template: item.get(f.field_id)?.template ?? null,
    })),
    focus_field_id: focus,
  };
}

interface WorkspaceState {
  tab: Tab;
  procedureId: string | null;
  modalityId: string | null;
  stepId: string | null;
  caseId: number | null;
  filters: Record<string, unknown>;
  messages: ChatEntry[];
  found: FoundProcedure[] | null; // the last finder reply's procedures, shown as cards (#131)
  pendingFill: Record<string, unknown> | null; // payload of open_fill / request_missing_value
  pdf: PdfSource | null; // PDF open in the Workspace viewer (#47)
  web: WebSource | null; // external page in the Workspace web view (#116)
  word: WordSource | null; // the Word document of the add-in (#106)
  pdfForm: PdfForm | null; // its live form: collectFields / applyValues / undo, for the fill dialog (#26)
  mapping: FormMapping | null; // DOCX (or other server-inspected) form shown as a mapping plan
  fill: FillSession | null; // the form being filled: plan, statuses and in-memory answers (#71)
  fillLoad: FillLoad | null; // the open form's session while it loads, or why it failed
  guiding: string | null; // ref of the form whose chat overview is being prepared (#126)
  sideView: SideView; // the side panel: chat or the form's fields (#126)
  activeField: string | null; // field selected in the panel or focused in the PDF
  highlighted: string[]; // fields the agent asked about ("Ves al camp")
  askField: string | null; // field of the open "?" question block in the chat (#80)
  /** A question the UI asks the chat on the user's behalf (a step's "?", #188); the chat panel sends it. */
  chatRequest: { id: number; text: string } | null;

  setTab: (tab: Tab) => void;
  selectProcedure: (id: string | null, modalityId?: string | null) => void;
  selectStep: (id: string | null) => void;
  setFilters: (f: Record<string, unknown>) => void;
  setCase: (id: number | null) => void;
  setFound: (found: FoundProcedure[] | null) => void;
  addMessage: (m: ChatEntry) => void;
  updateMessage: (id: string, patch: Partial<ChatEntry>) => void;
  setPendingFill: (p: Record<string, unknown> | null) => void;
  openPdf: (source: PdfSource) => void;
  openWeb: (source: WebSource) => void;
  setWord: (source: WordSource | null) => void;
  closeWeb: () => void;
  closePdf: () => void;
  setPdfForm: (form: PdfForm | null) => void;
  openMapping: (m: FormMapping) => void;
  closeMapping: () => void;
  startFill: (form: FormRef, fields: FormField[], plan: FillPlan) => void;
  guideFill: (ref: string, overview: FillOverview) => void;
  setFillLoad: (load: FillLoad | null) => void;
  /** Mark the overview of form `ref` as in preparation (true) or settled (false). */
  setGuiding: (ref: string, on: boolean) => void;
  /** Answers from the chat card: values for some fields, others skipped. */
  answerFields: (values: Record<string, string>, skipped: string[]) => void;
  /** Values the user typed into the form itself (replaces the previous set for these fields). */
  setTyped: (values: Record<string, string>, fieldIds: string[]) => void;
  clearFill: () => void;
  setAnswer: (fieldId: string, value: string) => void; // "" removes the answer
  setSkipped: (fieldId: string, skipped: boolean) => void;
  /** Exclude a vault field from the fill, or include it again (#26). */
  setWithheld: (fieldId: string, withheld: boolean) => void;
  /** Vault fields written into the form after consent (#26); `replace` after an undo. */
  setFilled: (fieldIds: string[], replace?: boolean) => void;
  /** Answered fields now stored in the vault (#72). */
  setSaved: (fieldIds: string[], keys: Record<string, string>) => void;
  /** Bumped on every vault write (api/client onVaultChange): views of the vault refresh on it. */
  vaultVersion: number;
  /** The vault changed: recompute which plan fields the vault can fill, from the keys that hold a
   * value now. Statuses, the consent bar and the agent's context follow. */
  syncFillWithVault: (present: string[]) => void;
  setExplanations: (e: Record<string, string>) => void;
  setSideView: (view: SideView) => void;
  /** "Ara no" on the vault prompt (true), or bring it back (false). */
  dismissVault: (dismissed: boolean) => void;
  /** Select a field (a row click, a focus in the form, the guide); the panel scrolls to its row. */
  setActiveField: (fieldId: string | null) => void;
  /** Show these fields in the side panel (a section card or the agent's request, #69), the first
   * one selected; fields that are not a whole section are highlighted too. */
  showFields: (fieldIds: string[]) => void;
  /** Open the "?" question block about a field (#80) in the chat; null closes it. */
  askAbout: (fieldId: string | null) => void;
  /** Ask the chat this question as if the user typed it (#188): the side panel shows the chat. */
  askChat: (text: string) => void;
  /** The chat panel took the request (it is sent once). */
  takeChatRequest: () => void;
  context: () => WorkspaceContext;
  applyActions: (actions: UIAction[]) => void;
}

const NO_FILL = {
  fill: null,
  fillLoad: null,
  sideView: "chat" as SideView,
  guiding: null as string | null,
  activeField: null,
  highlighted: [] as string[],
  askField: null,
};

/** A tràmit session's starting state (#142): what a fresh app, or a new tràmit tab, begins with.
 * Everything here belongs to one tab; `tab` (Espai / Dipòsit) and the vault stay global. */
export const INITIAL_SESSION = {
  procedureId: null,
  modalityId: null,
  stepId: null,
  caseId: null,
  filters: {},
  messages: [],
  found: null,
  pendingFill: null,
  pdf: null,
  web: null,
  word: null,
  pdfForm: null,
  mapping: null,
  chatRequest: null as { id: number; text: string } | null,
  ...NO_FILL,
} satisfies Partial<WorkspaceState>;

export const useWorkspace = create<WorkspaceState>((set, get) => ({
  tab: "workspace",
  ...INITIAL_SESSION,

  setTab: (tab) => set({ tab }),
  selectProcedure: (procedureId, modalityId = null) =>
    set({ procedureId, modalityId, stepId: null, caseId: null, tab: "workspace" }),
  selectStep: (stepId) => set({ stepId }),
  setFilters: (filters) => set({ filters }),
  setCase: (caseId) => set({ caseId }),
  setFound: (found) => set({ found }),
  // Untagged messages belong to the thread open right now (#20).
  addMessage: (m) => set((s) => ({ messages: [...s.messages, { ...m, thread: m.thread ?? threadKey(s) }] })),
  updateMessage: (id, patch) =>
    set((s) => ({ messages: s.messages.map((m) => (m.id === id ? { ...m, ...patch } : m)) })),
  setPendingFill: (pendingFill) => set({ pendingFill }),
  openPdf: (pdf) => outside?.({ pdf }) || set({ pdf, web: null, pdfForm: null, mapping: null, ...NO_FILL, tab: "workspace" }),
  openWeb: (web) => outside?.({ web }) || set({ web, pdf: null, pdfForm: null, mapping: null, ...NO_FILL, tab: "workspace" }),
  setWord: (word) => set({ word }),
  closeWeb: () => set({ web: null }),
  closePdf: () => set({ pdf: null, pdfForm: null, ...NO_FILL }),
  setPdfForm: (pdfForm) => set({ pdfForm }),
  // In the Word add-in the document is the form: a server-inspected copy never replaces it.
  openMapping: (mapping) => get().word ? undefined : set({ mapping, web: null, pdf: null, pdfForm: null, ...NO_FILL, tab: "workspace" }),
  closeMapping: () => set({ mapping: null, ...NO_FILL }),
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
        withheld: s.fill?.form.ref === form.ref ? s.fill.withheld : [],
        filled: s.fill?.form.ref === form.ref ? s.fill.filled : [],
        explanations: s.fill?.form.ref === form.ref ? s.fill.explanations : {},
        optional: s.fill?.form.ref === form.ref ? s.fill.optional : [],
        sections: s.fill?.form.ref === form.ref ? s.fill.sections : [],
        guided: s.fill?.form.ref === form.ref ? s.fill.guided : false,
        completed: s.fill?.form.ref === form.ref ? s.fill.completed : false,
        saved: s.fill?.form.ref === form.ref ? s.fill.saved : [],
        savedKeys: s.fill?.form.ref === form.ref ? s.fill.savedKeys : {},
        vaultDismissed: s.fill?.form.ref === form.ref ? s.fill.vaultDismissed : false,
      },
    })),
  guideFill: (ref, ov) => {
    const s = get();
    if (s.fill?.form.ref !== ref || s.fill.guided) return;
    const sections = ov.groups.map((g) => ({ title: g.title, why: g.why, ids: g.field_ids }));
    set({ fill: { ...s.fill, optional: ov.optional, sections, guided: true } });
    s.addMessage({
      role: "assistant",
      content: ov.message,
      procedure_id: s.procedureId,
      step_id: s.stepId,
      gotoGroups: sections,
    });
  },
  setFillLoad: (fillLoad) => set({ fillLoad }),
  setGuiding: (ref, on) => set((s) => (on ? { guiding: ref } : s.guiding === ref ? { guiding: null } : {})),
  answerFields: (values, skipped) =>
    set((s) => {
      if (!s.fill) return {};
      const answered = Object.keys(values).filter((id) => values[id]);
      const answers = { ...s.fill.answers };
      const typed = { ...s.fill.typed };
      for (const id of answered) answers[id] = values[id];
      // Skipped in the card: the field is left empty, whatever it held (#72).
      const left = skipped.filter((id) => !answered.includes(id));
      for (const id of left) {
        delete answers[id];
        delete typed[id];
      }
      const done = new Set([...answered, ...skipped]);
      return {
        fill: {
          ...s.fill,
          answers,
          typed,
          filled: s.fill.filled.filter((id) => !left.includes(id)),
          skipped: [...s.fill.skipped.filter((id) => !done.has(id)), ...skipped.filter((id) => !answered.includes(id))],
          saved: stillSaved(s.fill, answers, typed),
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
      return { fill: { ...s.fill, typed, answers, saved: stillSaved(s.fill, answers, typed) } };
    }),
  clearFill: () => set({ ...NO_FILL }),
  setAnswer: (id, value) =>
    set((s) => {
      if (!s.fill) return {};
      const answers = { ...s.fill.answers };
      const typed = { ...s.fill.typed };
      delete typed[id]; // the panel value replaces whatever was typed into the form
      if (value) answers[id] = value;
      else delete answers[id];
      const saved = stillSaved(s.fill, answers, typed);
      return { fill: { ...s.fill, answers, typed, saved, skipped: s.fill.skipped.filter((x) => x !== id) } };
    }),
  // "Omet" means "leave this field empty": the panel answer, a value typed into the form and a
  // vault fill all go (useFillSync clears the form field too). Unticking makes it answerable again.
  setSkipped: (id, on) =>
    set((s) => {
      if (!s.fill) return {};
      const skipped = s.fill.skipped.filter((x) => x !== id);
      const answers = { ...s.fill.answers };
      const typed = { ...s.fill.typed };
      let filled = s.fill.filled;
      if (on) {
        skipped.push(id);
        delete answers[id];
        delete typed[id];
        filled = filled.filter((x) => x !== id);
      }
      return { fill: { ...s.fill, skipped, answers, typed, filled, saved: stillSaved(s.fill, answers, typed) } };
    }),
  setWithheld: (id, on) =>
    set((s) => {
      if (!s.fill) return {};
      const withheld = s.fill.withheld.filter((x) => x !== id);
      if (on) withheld.push(id);
      return { fill: { ...s.fill, withheld } };
    }),
  setFilled: (ids, replace = false) =>
    set((s) =>
      s.fill ? { fill: { ...s.fill, filled: [...new Set([...(replace ? [] : s.fill.filled), ...ids])] } } : {},
    ),
  setSaved: (ids, keys) =>
    set((s) => {
      if (!s.fill) return {};
      // `keys`: the key each field was saved to. The field is now mapped to it (an unmapped one,
      // or a replaced vault value saved as different data), so its row shows that key.
      const plain = (key: string) => `{${key}}`;
      const changed = Object.entries(keys).filter(
        ([id, key]) => s.fill!.plan.items.find((i) => i.field_id === id)?.template !== plain(key),
      );
      const plan = changed.length
        ? {
            ...s.fill.plan,
            items: [
              ...s.fill.plan.items.filter((i) => !changed.some(([id]) => id === i.field_id)),
              ...changed.map(([field_id, key]) => ({ field_id, vault_key: key, template: plain(key), keys: [key], confidence: 1 })),
            ],
          }
        : s.fill.plan;
      const savedKeys = { ...s.fill.savedKeys, ...keys };
      return { fill: { ...s.fill, plan, savedKeys, saved: [...new Set([...s.fill.saved, ...ids])] } };
    }),
  vaultVersion: 0,
  syncFillWithVault: (present) =>
    set((s) => {
      if (!s.fill) return {};
      const plan = replan(s.fill, new Set(present));
      if (!plan) return {};
      return { fill: { ...s.fill, plan, base: baseStatuses(s.fill.fields, plan) } };
    }),
  setExplanations: (e) => set((s) => (s.fill ? { fill: { ...s.fill, explanations: { ...s.fill.explanations, ...e } } } : {})),
  setSideView: (sideView) => set({ sideView }),
  dismissVault: (vaultDismissed) => set((s) => (s.fill ? { fill: { ...s.fill, vaultDismissed } } : {})),
  setActiveField: (activeField) => set({ activeField }),
  showFields: (ids) => {
    const sections = get().fill?.sections ?? [];
    const whole = sections.some((sec) => ids.length > 0 && sec.ids.length === ids.length && ids.every((id) => sec.ids.includes(id)));
    set({
      sideView: "fields",
      // A whole section needs no highlight: its header already says which fields these are.
      highlighted: whole ? [] : ids,
      activeField: ids[0] ?? null,
      tab: "workspace",
    });
  },
  askAbout: (id) => {
    const s = get();
    if (!id || !s.fill) return set({ askField: null });
    // The chat panel asks the AI for the first help when the block opens (#80).
    set({ askField: id, activeField: id, sideView: "chat" });
  },

  askChat: (text) => set({ chatRequest: { id: Date.now(), text }, askField: null, sideView: "chat" }),
  takeChatRequest: () => set({ chatRequest: null }),

  context: () => {
    const s = get();
    return {
      tab: s.tab,
      procedure_id: s.procedureId,
      modality_id: s.modalityId,
      step_id: s.stepId,
      case_id: s.caseId,
      filters: s.filters,
      fill: s.fill ? fillContext(s.fill, s.askField) : null,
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
        case "leave_scope":
          // #20: out of the fill (back to its procedure), or out of the procedure too. The Word
          // document stays open beside the pane (#106): its fill session stays, the chat shows.
          if (s.word) set({ sideView: "chat", pendingFill: null, askField: null });
          else set({ pdf: null, pdfForm: null, mapping: null, pendingFill: null, ...NO_FILL });
          if (p.to === "discovery") s.selectProcedure(null);
          break;
        case "request_missing_value": {
          // The answers go in the fill panel (#79): the chat only points there.
          const req = p as unknown as MissingValueRequest;
          const ids = req.fields.map((f) => f.field_id);
          s.addMessage({
            role: "assistant",
            content: req.reason || t.fillAskDefault(ids.length),
            procedure_id: s.procedureId,
            step_id: s.stepId,
            goto: ids,
          });
          s.showFields(ids);
          break;
        }
      }
    }
  },
}));

/** Messages shown in the chat: those of the current procedure/step, plus untagged ones. */
/**
 * The conversation thread open right now (#20 📐 DECISION). Mirrors chat.scope_of in the backend:
 * a form being filled → fill:<ref>, else an open procedure → proc:<id>, else discovery. Each thread
 * keeps its own history, and only it is shown and sent to /chat. The "?" field block (#80) is a
 * fourth kind, field:<ref>#<field_id>, served by /forms/ask.
 */
export function threadKey(s: Pick<WorkspaceState, "fill" | "procedureId">): string {
  if (s.fill) return `fill:${s.fill.form.ref}`;
  if (s.procedureId) return `proc:${s.procedureId}`;
  return "discovery";
}

/** Scope of a thread key, as named in the i18n labels: proc:<id> → procedure (#110). */
export function threadScope(key: string): string {
  const prefix = key.split(":")[0];
  return prefix === "proc" ? "procedure" : prefix;
}

export function fieldThreadKey(s: Pick<WorkspaceState, "fill">, fieldId: string): string {
  return `field:${s.fill?.form.ref ?? ""}#${fieldId}`;
}

/** Messages of the open thread (main chat; the "?" block filters on field_id instead). */
export function threadMessages(s: Pick<WorkspaceState, "messages" | "fill" | "procedureId">) {
  const key = threadKey(s);
  return s.messages.filter((m) => m.thread === key && !m.field_id);
}

// #69: once the overview is out, say so in the chat when the last required blank is dealt with,
// whether it was answered in the panel, typed into the form or skipped. Once per form.
useWorkspace.subscribe((s, prev) => {
  const f = s.fill;
  if (!f || f === prev.fill || !f.guided || f.completed) return;
  if (!prev.fill || prev.fill.form.ref !== f.form.ref || !prev.fill.guided) return; // just guided
  if (requiredLeft(f).length || !requiredLeft(prev.fill).length) return;
  useWorkspace.setState({ fill: { ...f, completed: true } });
  s.addMessage({ role: "assistant", content: t.fillComplete, procedure_id: s.procedureId, step_id: s.stepId });
});

// Every vault write, from any view, bumps vaultVersion (#72).
onVaultChange(() => useWorkspace.setState((s) => ({ vaultVersion: s.vaultVersion + 1 })));
