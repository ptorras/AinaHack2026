// Saving form answers to the vault (#72). Each new answer has a "Desa al dipòsit" box, unticked:
// many fields are not worth keeping. The save bar saves the ticked ones. Per ticked field:
//   1. target key: the plan's key (missing_value, plain `{key}` slot), or the key-naming agent's
//      answer for an unmapped field (POST /vault/catalog/suggest with the field's label and
//      context only, never the value): reuse | new | ask (design/backend/vault-keys.md §3, §5);
//   2. value: the answer, in the key type's format (dates as YYYY-MM-DD);
//   3. a new key is defined first (POST /vault/catalog; a 409 id collision turns it into an ask);
//   4. the value is written through the vault API: create (source "form"), or update when the
//      user chose to replace the key's current value;
//   5. an unmapped field's label becomes an alias of the key, so the next mapping matches it.
// A ticked row needs the user when the agent asks, the key already has a value, or the value
// doesn't fit; it then stays ticked and shows what is missing.
// This store holds metadata and decisions only; the values stay with whoever provides the
// candidates. `createVaultSave` makes one store per source of answers: `useVaultSave` is the
// workspace fill's; a document read in the vault (#155) makes its own.
import { create, type StoreApi, type UseBoundStore } from "zustand";
import { ApiError, api } from "../../api/client";
import type {
  EntrySource, FormField, KeyCandidate, KeyCollision, KeySuggestion, ValueType, VaultKeyCreate, VaultKeyDef, VaultKeyMeta,
} from "../../api/types";
import { t } from "../../i18n/ca";
import { fieldStatus, useWorkspace, type FillSession } from "../../state/workspace";
import { templateParts } from "./template";

export const NEW = "__new__"; // "it's different data": the proposed key

/** An answered field that could go to the vault. `key`: set for missing_value fields and for
 * fields saved before. `resave`: an edit of a saved field, which updates the value it wrote.
 * `replaces`: set (maybe null) when the user replaced a value the vault filled: the key it came
 * from, which the user may update, or a different (new or existing) key. */
export interface SaveCandidate {
  field: FormField;
  value: string;
  key: string | null;
  resave?: boolean;
  replaces?: string | null;
}

export type Naming =
  | { state: "loading" }
  | { state: "error"; message: string }
  | { state: "ready"; suggestion: KeySuggestion; choice: string | null; proposal: VaultKeyCreate | null };

/** Where a candidate stands: its target (a key, NEW or undecided), its normalised value, and
 * whether it can be saved without asking the user. */
export interface Resolved {
  target: string | null;
  value: string | null;
  existing?: VaultKeyMeta;
  /** Saveable now: target and value known, and nothing to overwrite unless the user said so. */
  ready: boolean;
  /** Why the user has to look at it (shown in the row), or null. */
  needs: "naming" | "choose" | "replace" | "value" | "error" | null;
}

/** Answers the vault did not provide (or that replace what it filled), not yet saved. A missing
 * value in a composite or formatted template is left out (the typed value can't be split back
 * into keys), and so are choice and file fields. */
export function saveCandidates(s: FillSession): SaveCandidate[] {
  const items = new Map(s.plan.items.map((i) => [i.field_id, i]));
  return s.fields.flatMap((f): SaveCandidate[] => {
    const id = f.field_id;
    if (fieldStatus(s, id) !== "answered" || s.saved.includes(id)) return [];
    if (["checkbox", "radio", "file"].includes(f.field_type)) return [];
    const value = (s.answers[id] ?? s.typed[id] ?? "").trim();
    if (!value) return [];
    // Saved before and edited since: back to its key, replacing the value it wrote there.
    if (s.savedKeys[id]) return [{ field: f, value, key: s.savedKeys[id], resave: true }];
    if (s.base[id] === "unmapped") return [{ field: f, value, key: null }];
    const item = items.get(id);
    const parts = item?.template ? templateParts(item.template) : [];
    const only = parts.length === 1 && "key" in parts[0] && !parts[0].filters.length ? parts[0].key : null;
    const plain = only ?? (!item?.template ? item?.vault_key ?? null : null);
    const key = plain && plain !== "today" ? plain : null;
    // The vault filled it and the user wrote something else: re-evaluate where it belongs.
    if (s.base[id] === "autofill") return [{ field: f, value, key: null, replaces: key }];
    if (s.base[id] !== "missing_value") return [];
    return key ? [{ field: f, value, key }] : [];
  });
}

export function candidateFor(s: FillSession, fieldId: string): SaveCandidate | null {
  return saveCandidates(s).find((c) => c.field.field_id === fieldId) ?? null;
}

/** The value as the vault stores it for this type, or null when it doesn't fit. */
export function normalise(value: string, type: ValueType): string | null {
  const v = value.trim();
  if (type === "date") {
    if (/^\d{4}-\d{2}-\d{2}$/.test(v)) return validDate(v);
    const m = v.match(/^(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})$/);
    return m ? validDate(`${m[3]}-${m[2].padStart(2, "0")}-${m[1].padStart(2, "0")}`) : null;
  }
  if (type === "number") {
    const n = v.replace(/\s/g, "").replace(",", ".");
    return n !== "" && Number.isFinite(Number(n)) ? n : null;
  }
  if (type === "boolean") return ["true", "false"].includes(v) ? v : null;
  return v;
}

function validDate(iso: string): string | null {
  const d = new Date(`${iso}T00:00:00Z`);
  return !Number.isNaN(d.getTime()) && d.toISOString().slice(0, 10) === iso ? iso : null;
}

/** Only the field's own wording goes to the naming agent: label and where it sits in the form. */
function describe(f: FormField): string {
  const label = f.label || f.field_id;
  return f.context && f.context !== label ? `${label} (${f.context})` : label;
}

function typeHint(f: FormField): ValueType | null {
  return f.field_type === "date" ? "date" : f.field_type === "number" ? "number" : null;
}

const capitalise = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

function asCandidate(d: VaultKeyDef): KeyCandidate {
  return { key: d.key, label: d.label, description: d.description, value_type: d.value_type, score: 0, exact: false, signals: {} };
}

/** Where a store's answers come from and where its saves are recorded. */
export interface SaveContext {
  /** What the decisions belong to (a form ref, a document): a change resets them. */
  ref: () => string | null;
  /** The answers that could be saved now. */
  candidates: () => SaveCandidate[];
  /** Provenance written with each value. */
  source: { source: EntrySource; source_document_id?: number | null };
  /** A value was saved under `key`. */
  onSaved: (fieldId: string, key: string) => void;
}

export interface VaultSaveState {
  ref: string | null; // the form these decisions belong to
  catalog: Map<string, VaultKeyDef> | null;
  entries: Map<string, VaultKeyMeta>; // keys that hold a value
  naming: Record<string, Naming>;
  checked: string[]; // rows ticked "Desa al dipòsit": the save bar saves these
  replace: string[]; // rows whose key value the user chose to overwrite
  busy: string[]; // rows being saved
  errors: Record<string, string>;
  locked: { initialised: boolean } | null;

  /** Catalogue and entries (metadata only). Resets the decisions when the form changed. */
  load: (force?: boolean) => Promise<boolean>;
  /** Ask the naming agent about these unmapped fields (once each). */
  suggest: (fields: FormField[]) => Promise<void>;
  resolve: (c: SaveCandidate) => Resolved;
  /** Tick or untick a row. Ticking loads the catalogue and, for an unmapped field, asks the
   * naming agent, so the row can show where its value would go before anything is saved. */
  setChecked: (id: string, on: boolean) => void;
  setChoice: (id: string, choice: string) => void;
  setLabel: (id: string, label: string) => void;
  setReplace: (id: string, on: boolean) => void;
  /** Save one field now (the user confirmed its choices). True when saved. */
  save: (id: string) => Promise<boolean>;
  /** Save the ticked rows that are ready; the others stay ticked, showing what they need. */
  saveChecked: () => Promise<{ saved: number; review: string[] }>;
  unlocked: () => void;
}

export type VaultSaveStore = UseBoundStore<StoreApi<VaultSaveState>>;

export function createVaultSave(ctx: SaveContext): VaultSaveStore {
  return create<VaultSaveState>((set, get) => {
    const find = (id: string) => ctx.candidates().find((c) => c.field.field_id === id) ?? null;

    async function apiError(e: unknown): Promise<string | null> {
      if (e instanceof ApiError && e.locked) {
        const status = await api.vault.status().catch(() => null);
        set({ locked: { initialised: status?.initialised ?? true } });
        return null;
      }
      return e instanceof Error ? e.message : String(e);
    }

    const setError = (id: string, message: string | null) =>
      set((s) => {
        const { [id]: _, ...rest } = s.errors;
        return { errors: message ? { ...rest, [id]: message } : rest };
      });

    /** Define the proposed key. On an id collision the row becomes an ask with that key (§5.3). */
    async function define(id: string, proposal: VaultKeyCreate): Promise<string | null> {
      try {
        return (await api.vault.defineKey(proposal)).key;
      } catch (e) {
        if (!(e instanceof ApiError && e.status === 409)) throw e;
        const ids = (e.body as KeyCollision | null)?.candidates ?? [];
        const found = ids.map((k) => get().catalog?.get(k)).filter((d): d is VaultKeyDef => !!d).map(asCandidate);
        set((s) => {
          const n = s.naming[id];
          if (n?.state !== "ready") return {};
          const suggestion = { ...n.suggestion, decision: "ask" as const, candidates: [...n.suggestion.candidates, ...found] };
          return { naming: { ...s.naming, [id]: { ...n, suggestion, choice: null } } };
        });
        setError(id, t.keyCollision);
        return null;
      }
    }

    return {
      ref: null,
      catalog: null,
      entries: new Map(),
      naming: {},
      checked: [],
      replace: [],
      busy: [],
      errors: {},
      locked: null,

      load: async (force = false) => {
        const ref = ctx.ref();
        if (ref !== get().ref) set({ ref, catalog: null, naming: {}, checked: [], replace: [], busy: [], errors: {} });
        if (get().catalog && !force) return true;
        try {
          const [defs, metas] = await Promise.all([api.vault.catalog(), api.vault.keys()]);
          set({
            catalog: new Map(defs.map((d) => [d.key, d])),
            entries: new Map(metas.filter((m) => m.has_value).map((m) => [m.key, m])),
            locked: null,
          });
          return true;
        } catch (e) {
          const message = await apiError(e);
          if (message) set((s) => ({ errors: { ...s.errors, "": message } }));
          return false;
        }
      },

      suggest: async (fields) => {
        const todo = fields.filter((f) => !get().naming[f.field_id] || get().naming[f.field_id].state === "error");
        if (!todo.length) return;
        set((s) => ({ naming: { ...s.naming, ...Object.fromEntries(todo.map((f) => [f.field_id, { state: "loading" as const }])) } }));
        await Promise.all(
          todo.map((f) =>
            api.vault.suggestKey({ description: describe(f), value_type: typeHint(f) }).then(
              (res) => {
                let s = res;
                const proposal = s.new ? { ...s.new, label: capitalise(s.new.label) } : null;
                const choice = s.decision === "reuse" ? s.key ?? null : s.decision === "new" ? NEW : null;
                // A replaced vault value: the key it came from is always one of the options.
                const replaced = find(f.field_id)?.replaces;
                const def = replaced ? get().catalog?.get(replaced) : undefined;
                if (def && !s.candidates.some((c) => c.key === def.key)) s = { ...s, candidates: [asCandidate(def), ...s.candidates] };
                set((st) => ({ naming: { ...st.naming, [f.field_id]: { state: "ready", suggestion: s, choice, proposal } } }));
              },
              async (e) => {
                const message = await apiError(e);
                set((st) => {
                  const { [f.field_id]: _, ...rest } = st.naming;
                  return { naming: message ? { ...st.naming, [f.field_id]: { state: "error", message } } : rest };
                });
              },
            ),
          ),
        );
      },

      resolve: (c) => {
        const { catalog, entries, naming, replace } = get();
        const id = c.field.field_id;
        const n = naming[id];
        const target = c.key ?? (n?.state === "ready" ? n.choice : null);
        if (!target) {
          const needs = n?.state === "error" ? "error" : n?.state === "ready" ? "choose" : "naming";
          return { target: null, value: null, ready: false, needs };
        }
        const type: ValueType = target === NEW
          ? (n?.state === "ready" && n.proposal?.value_type) || "string"
          : catalog?.get(target)?.value_type ?? "string";
        const value = catalog ? normalise(c.value, type) : null;
        const existing = target !== NEW ? entries.get(target) : undefined;
        const proposal = n?.state === "ready" ? n.proposal : null;
        if (!catalog) return { target, value, existing, ready: false, needs: "naming" };
        if (value === null) return { target, value, existing, ready: false, needs: "value" };
        if (target === NEW && !proposal?.label.trim()) return { target, value, existing, ready: false, needs: "choose" };
        // Replacing needs a tick, except for an edit of a saved field or a replaced vault value,
        // where picking the key is the user's choice to update it.
        if (existing && !c.resave && c.replaces === undefined && !replace.includes(id)) return { target, value, existing, ready: false, needs: "replace" };
        return { target, value, existing, ready: true, needs: null };
      },

      setChecked: (id, on) => {
        set((s) => ({ checked: on ? [...new Set([...s.checked, id])] : s.checked.filter((x) => x !== id) }));
        if (!on) return setError(id, null);
        const c = find(id);
        void get().load().then((ok) => {
          if (ok && c && !c.key) void get().suggest([c.field]);
        });
      },
      setChoice: (id, choice) =>
        set((s) => (s.naming[id]?.state === "ready" ? { naming: { ...s.naming, [id]: { ...s.naming[id], choice } as Naming } } : {})),
      setLabel: (id, label) =>
        set((s) => {
          const n = s.naming[id];
          return n?.state === "ready" && n.proposal ? { naming: { ...s.naming, [id]: { ...n, proposal: { ...n.proposal, label } } } } : {};
        }),
      setReplace: (id, on) => set((s) => ({ replace: on ? [...s.replace, id] : s.replace.filter((x) => x !== id) })),

      save: async (id) => {
        const c = find(id);
        if (!c || get().busy.includes(id) || !(await get().load())) return false;
        const r = get().resolve(c);
        if (!r.ready) return false;
        set((s) => ({ busy: [...s.busy, id] }));
        setError(id, null);
        try {
          const n = get().naming[id];
          let key = r.target!;
          if (key === NEW) {
            const defined = await define(id, (n as Extract<Naming, { state: "ready" }>).proposal!);
            if (!defined) return false;
            key = defined;
          }
          const meta = r.existing
            ? await api.vault.update(r.existing.id, { value: r.value!, ...ctx.source })
            : await api.vault.create({ key, value: r.value!, ...ctx.source });
          set((s) => ({ entries: new Map(s.entries).set(meta.key, meta), checked: s.checked.filter((x) => x !== id) }));
          ctx.onSaved(id, key);
          // Learn the field's wording for this key, so the next mapping is an exact match. Best
          // effort: the value is already saved.
          const exact = n?.state === "ready" && n.suggestion.decided_by === "exact" && n.suggestion.key === key;
          // Not for a replaced vault value: the field is already mapped to the key it came from.
          if (!c.key && !c.resave && c.replaces === undefined && !exact && c.field.label) await api.vault.addAlias(key, c.field.label).catch(() => undefined);
          if (key !== r.target) void get().load(true); // a new key: refresh the catalogue
          return true;
        } catch (e) {
          const message = await apiError(e);
          if (message) setError(id, message);
          return false;
        } finally {
          set((s) => ({ busy: s.busy.filter((x) => x !== id) }));
        }
      },

      saveChecked: async () => {
        if (!ctx.ref() || !(await get().load())) return { saved: 0, review: [] };
        const ticked = ctx.candidates().filter((c) => get().checked.includes(c.field.field_id));
        await get().suggest(ticked.filter((c) => !c.key).map((c) => c.field));
        let saved = 0;
        const review: string[] = [];
        for (const c of ticked) {
          const id = c.field.field_id;
          // Ready: a plan key, the agent's reuse or new, or an ask the user already answered.
          if (get().resolve(c).ready && (await get().save(id))) saved++;
          else review.push(id);
        }
        return { saved, review };
      },

      unlocked: () => {
        set({ locked: null, errors: {} });
        void get().load(true);
      },
    };
  });
}

/** The workspace fill's store: its answers, saved as `form`. */
export const useVaultSave = createVaultSave({
  ref: () => useWorkspace.getState().fill?.form.ref ?? null,
  candidates: () => {
    const fill = useWorkspace.getState().fill;
    return fill ? saveCandidates(fill) : [];
  },
  source: { source: "form" },
  onSaved: (id, key) => useWorkspace.getState().setSaved([id], { [id]: key }),
});

// A skipped field is left empty: it can't stay ticked for saving.
useWorkspace.subscribe((s, prev) => {
  const skipped = s.fill?.skipped;
  if (!skipped || skipped === prev.fill?.skipped) return;
  const { checked } = useVaultSave.getState();
  if (checked.some((id) => skipped.includes(id)))
    useVaultSave.setState({ checked: checked.filter((id) => !skipped.includes(id)) });
});

// A different form (or none): its decisions don't carry over.
useWorkspace.subscribe((s, prev) => {
  const ref = s.fill?.form.ref ?? null;
  if (ref !== (prev.fill?.form.ref ?? null) && ref !== useVaultSave.getState().ref)
    useVaultSave.setState({ ref, catalog: null, naming: {}, checked: [], replace: [], busy: [], errors: {}, locked: null });
});

// The vault changed (a save here, an edit in the Vault tab, a snapshot): refresh which keys hold a
// value, so every row that uses a changed key updates, and the cached catalogue. Metadata only.
// Writes in a burst (value, then alias) are coalesced.
let syncTimer: ReturnType<typeof setTimeout> | null = null;
useWorkspace.subscribe((s, prev) => {
  if (s.vaultVersion === prev.vaultVersion) return;
  if (syncTimer) clearTimeout(syncTimer);
  syncTimer = setTimeout(() => {
    syncTimer = null;
    if (useWorkspace.getState().fill)
      api.vault.keys().then(
        (metas) => useWorkspace.getState().syncFillWithVault(metas.filter((m) => m.has_value).map((m) => m.key)),
        () => undefined, // locked: the rows keep their last known state
      );
    const vs = useVaultSave.getState();
    if (vs.catalog || vs.locked) void vs.load(true); // an unlock elsewhere clears "locked" here
  }, 150);
});
