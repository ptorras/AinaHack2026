// Tràmit tabs (#142): several sessions at once. The workspace store holds the open tab's session;
// the others wait here as snapshots of its session fields (INITIAL_SESSION's keys). Switching saves
// the open session and loads the target's; a new tab starts from INITIAL_SESSION. The Espai /
// Dipòsit tab and the vault are global. The backend keeps no chat state (the frontend sends the
// history), so nothing else has to change. App remounts the layout per tab (key = id).
import { create } from "zustand";
import { INITIAL_SESSION, useWorkspace } from "./workspace";

type Snapshot = Partial<ReturnType<typeof useWorkspace.getState>>;
export interface SessionTab {
  id: string;
  /** Set when a procedure opens in the tab; else the tab shows its first question. */
  title: string | null;
}

const KEYS = Object.keys(INITIAL_SESSION) as (keyof Snapshot)[];
let counter = 1;
const newId = () => `t${++counter}`;

/** The open session, minus the live pdf.js handle (the viewer opens the PDF again on return). */
function snapshot(): Snapshot {
  const s = useWorkspace.getState();
  const out: Record<string, unknown> = {};
  for (const k of KEYS) out[k] = s[k];
  out.pdfForm = null;
  return out as Snapshot;
}

interface SessionsState {
  tabs: SessionTab[];
  activeId: string;
  saved: Record<string, Snapshot>;
  /** The chat is replying: its stream writes into the open session, so switching waits. */
  chatBusy: boolean;
  setChatBusy: (busy: boolean) => void;
  newTab: () => void;
  switchTab: (id: string) => void;
  closeTab: (id: string) => void;
  nameActive: (title: string | null) => void;
}

export const useSessions = create<SessionsState>((set, get) => ({
  tabs: [{ id: "t1", title: null }],
  activeId: "t1",
  saved: {},
  chatBusy: false,
  setChatBusy: (chatBusy) => set({ chatBusy }),

  newTab: () => {
    const { activeId, saved, tabs, chatBusy } = get();
    if (chatBusy) return;
    const id = newId();
    set({ saved: { ...saved, [activeId]: snapshot() }, tabs: [...tabs, { id, title: null }], activeId: id });
    useWorkspace.setState({ ...INITIAL_SESSION, tab: "workspace" });
  },

  switchTab: (id) => {
    const { activeId, saved, chatBusy } = get();
    if (chatBusy || id === activeId) return;
    const { [id]: target, ...rest } = saved;
    set({ saved: { ...rest, [activeId]: snapshot() }, activeId: id });
    useWorkspace.setState({ ...INITIAL_SESSION, ...target });
  },

  closeTab: (id) => {
    const { tabs, activeId, saved, chatBusy } = get();
    if (chatBusy) return;
    const { [id]: _closed, ...rest } = saved; // eslint-disable-line @typescript-eslint/no-unused-vars
    const left = tabs.filter((tab) => tab.id !== id);
    if (id !== activeId) return set({ tabs: left, saved: rest });
    if (!left.length) {
      // The last tab: start over in a fresh one (the "reset").
      const fresh = newId();
      set({ tabs: [{ id: fresh, title: null }], activeId: fresh, saved: {} });
      return useWorkspace.setState({ ...INITIAL_SESSION });
    }
    const i = tabs.findIndex((tab) => tab.id === id);
    const next = left[Math.min(i, left.length - 1)];
    const { [next.id]: target, ...others } = rest;
    set({ tabs: left, activeId: next.id, saved: others });
    useWorkspace.setState({ ...INITIAL_SESSION, ...target });
  },

  nameActive: (title) =>
    set((s) => ({ tabs: s.tabs.map((tab) => (tab.id === s.activeId ? { ...tab, title } : tab)) })),
}));
