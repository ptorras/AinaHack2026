// "Vols desar aquestes dades al dipòsit?" (#72): once the form's required fields are dealt with,
// offer to store the answers that did not come from the vault, so the next fill autofills them.
// - missing_value fields already have a key (a plain `{key}` slot): saved straight to it.
// - unmapped fields: the key-naming agent (POST /vault/catalog/suggest) gets the field's label and
//   context only, never the value, and answers reuse | new | ask (design/backend/vault-keys.md §3,
//   §5). The user confirms, edits the new key's label, picks a candidate on ask, or skips.
// Every write goes through the vault API (source "form"). An unmapped field's label is then added
// as an alias of its key, so the mapping agent's exact matcher picks it next time.
// The values are already in memory (the fill store); showing one is local and sends nothing.
import { useEffect, useMemo, useState } from "react";
import { ApiError, api } from "../../api/client";
import type {
  FormField, KeyCandidate, KeyCollision, KeySuggestion, ValueType, VaultKeyCreate, VaultKeyDef, VaultKeyMeta,
} from "../../api/types";
import { t } from "../../i18n/ca";
import { fieldStatus, requiredLeft, useWorkspace, type FillSession } from "../../state/workspace";
import { RevealCell } from "../vault/EntryTable";
import { UnlockScreen } from "../vault/UnlockScreen";
import { templateParts } from "./template";

const NEW = "__new__"; // "it's different data": the proposed key

/** An answered field that could go to the vault. `key`: set for missing_value fields. */
export interface SaveCandidate { field: FormField; value: string; key: string | null }

/** Answers the vault did not provide, not yet saved. Composite or formatted templates are left
 * out (the typed value can't be split back into keys), and so are choice and file fields. */
export function saveCandidates(s: FillSession): SaveCandidate[] {
  const items = new Map(s.plan.items.map((i) => [i.field_id, i]));
  return s.fields.flatMap((f): SaveCandidate[] => {
    const id = f.field_id;
    if (fieldStatus(s, id) !== "answered" || s.saved.includes(id)) return [];
    if (["checkbox", "radio", "file"].includes(f.field_type)) return [];
    const value = (s.answers[id] ?? s.typed[id] ?? "").trim();
    if (!value) return [];
    if (s.base[id] === "unmapped") return [{ field: f, value, key: null }];
    if (s.base[id] !== "missing_value") return [];
    const item = items.get(id);
    const parts = item?.template ? templateParts(item.template) : [];
    const only = parts.length === 1 && "key" in parts[0] && !parts[0].filters.length ? parts[0].key : null;
    const key = only ?? (!item?.template ? item?.vault_key ?? null : null);
    return key && key !== "today" ? [{ field: f, value, key }] : [];
  });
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

type Naming =
  | { state: "loading" }
  | { state: "error"; message: string }
  | { state: "ready"; suggestion: KeySuggestion; choice: string | null; proposal: VaultKeyCreate | null };

export function SaveToVault() {
  const session = useWorkspace((s) => s.fill)!;
  const setSaved = useWorkspace((s) => s.setSaved);
  const candidates = useMemo(() => saveCandidates(session), [session]);
  const complete = requiredLeft(session).length === 0;

  const [open, setOpen] = useState(false);
  const [dismissed, setDismissed] = useState(false);
  const [locked, setLocked] = useState<{ initialised: boolean } | null>(null);
  const [catalog, setCatalog] = useState<Map<string, VaultKeyDef> | null>(null);
  const [entries, setEntries] = useState<Map<string, VaultKeyMeta>>(new Map());
  const [naming, setNaming] = useState<Record<string, Naming>>({});
  const [excluded, setExcluded] = useState<string[]>([]);
  const [replace, setReplace] = useState<string[]>([]);
  const [shown, setShown] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(0);
  const [reload, setReload] = useState(0);

  async function onApiError(e: unknown): Promise<string | null> {
    if (e instanceof ApiError && e.locked) {
      const status = await api.vault.status().catch(() => null);
      setLocked({ initialised: status?.initialised ?? true });
      return null;
    }
    return e instanceof Error ? e.message : String(e);
  }

  // Opened: the catalogue (types, labels) and which keys already hold a value. Metadata only.
  useEffect(() => {
    if (!open) return;
    Promise.all([api.vault.catalog(), api.vault.keys()]).then(
      ([defs, metas]) => {
        setCatalog(new Map(defs.map((d) => [d.key, d])));
        setEntries(new Map(metas.filter((m) => m.has_value).map((m) => [m.key, m])));
      },
      async (e) => setError(await onApiError(e)),
    );
  }, [open, reload]); // eslint-disable-line react-hooks/exhaustive-deps

  // One naming request per unmapped field, with its label and context only.
  const toName = candidates.filter((c) => !c.key && !naming[c.field.field_id]).map((c) => c.field);
  useEffect(() => {
    if (!open || !catalog || !toName.length) return;
    setNaming((n) => ({ ...n, ...Object.fromEntries(toName.map((f) => [f.field_id, { state: "loading" }])) }));
    for (const f of toName) {
      api.vault.suggestKey({ description: describe(f), value_type: typeHint(f) }).then(
        (s) => {
          const proposal = s.new ? { ...s.new, label: capitalise(s.new.label) } : null;
          const choice = s.decision === "reuse" ? s.key ?? null : s.decision === "new" ? NEW : null;
          setNaming((n) => ({ ...n, [f.field_id]: { state: "ready", suggestion: s, choice, proposal } }));
        },
        async (e) => {
          const message = await onApiError(e);
          setNaming((n) => {
            const { [f.field_id]: _, ...rest } = n;
            return message ? { ...n, [f.field_id]: { state: "error", message } } : rest;
          });
        },
      );
    }
  }, [open, catalog, toName.map((f) => f.field_id).join("|")]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!complete || dismissed || (!candidates.length && !done)) return null;

  /** Where a row's value goes: a key, NEW (the proposal), or null while undecided. */
  const targetOf = (c: SaveCandidate): string | null => {
    if (c.key) return c.key;
    const n = naming[c.field.field_id];
    return n?.state === "ready" ? n.choice : null;
  };
  const typeOf = (c: SaveCandidate, target: string): ValueType => {
    if (target !== NEW) return catalog?.get(target)?.value_type ?? "string";
    const n = naming[c.field.field_id];
    return (n?.state === "ready" && n.proposal?.value_type) || "string";
  };
  const rows = candidates.map((c) => {
    const id = c.field.field_id;
    const target = targetOf(c);
    const value = target && catalog ? normalise(c.value, typeOf(c, target)) : null;
    const existing = target && target !== NEW ? entries.get(target) : undefined;
    const proposal = naming[id]?.state === "ready" ? (naming[id] as { proposal: VaultKeyCreate | null }).proposal : null;
    const ready = !!target && value !== null && (target !== NEW || !!proposal?.label.trim());
    const blocked = !!existing && !replace.includes(id);
    return { c, id, target, value, existing, ready, include: ready && !blocked && !excluded.includes(id) };
  });
  const toSave = rows.filter((r) => r.include);

  async function save() {
    setBusy(true);
    setError(null);
    const saved: string[] = [];
    try {
      for (const r of toSave) {
        const n = naming[r.id];
        let key = r.target!;
        if (key === NEW) {
          const proposal = n?.state === "ready" ? n.proposal! : null;
          const defined = await define(r.id, proposal!);
          if (!defined) continue;
          key = defined;
        }
        if (r.existing) await api.vault.update(r.existing.id, { value: r.value! });
        else await api.vault.create({ key, value: r.value!, source: "form" });
        saved.push(r.id);
        // Learn the field's wording for this key, so the next mapping is an exact match. Best
        // effort: the value is already saved.
        const exact = n?.state === "ready" && n.suggestion.decided_by === "exact" && n.suggestion.key === key;
        if (!r.c.key && !exact && r.c.field.label) await api.vault.addAlias(key, r.c.field.label).catch(() => undefined);
      }
    } catch (e) {
      setError(await onApiError(e));
    } finally {
      if (saved.length) {
        setSaved(saved);
        setDone((d) => d + saved.length);
        setReload((x) => x + 1);
      }
      setBusy(false);
    }
  }

  /** Define the proposed key. On an id collision the row becomes an ask with that key (§5.3). */
  async function define(id: string, proposal: VaultKeyCreate): Promise<string | null> {
    try {
      return (await api.vault.defineKey(proposal)).key;
    } catch (e) {
      if (!(e instanceof ApiError && e.status === 409)) throw e;
      const ids = (e.body as KeyCollision | null)?.candidates ?? [];
      const found = ids.map((k) => catalog?.get(k)).filter((d): d is VaultKeyDef => !!d).map(asCandidate);
      setNaming((all) => {
        const n = all[id];
        if (n?.state !== "ready") return all;
        const suggestion = { ...n.suggestion, decision: "ask" as const, candidates: [...n.suggestion.candidates, ...found] };
        return { ...all, [id]: { ...n, suggestion, choice: null } };
      });
      setError(t.keyCollision);
      return null;
    }
  }

  const setChoice = (id: string, choice: string) =>
    setNaming((all) => (all[id]?.state === "ready" ? { ...all, [id]: { ...all[id], choice } as Naming } : all));
  const setProposal = (id: string, label: string) =>
    setNaming((all) => {
      const n = all[id];
      return n?.state === "ready" && n.proposal ? { ...all, [id]: { ...n, proposal: { ...n.proposal, label } } } : all;
    });
  const toggle = (list: string[], id: string, on: boolean) => (on ? [...list, id] : list.filter((x) => x !== id));

  return (
    <div className="fill-consent save-to-vault">
      {candidates.length > 0 && (
        <>
          <p><strong>{t.saveTitle}</strong></p>
          <p className="hint">{t.saveIntro(candidates.length)}</p>
          {!open && (
            <div className="actions">
              <button className="primary" onClick={() => setOpen(true)}>{t.saveReview}</button>
              <button onClick={() => setDismissed(true)}>{t.saveLater}</button>
            </div>
          )}
        </>
      )}
      {open && locked && (
        <>
          <p className="hint">{t.saveUnlock}</p>
          <UnlockScreen initialised={locked.initialised} onUnlocked={() => { setLocked(null); setNaming({}); setReload((x) => x + 1); }} />
        </>
      )}
      {open && !locked && candidates.length > 0 && !catalog && !error && <small className="hint">{t.saveLoading}</small>}
      {open && !locked && catalog && candidates.length > 0 && (
        <>
          {rows.map((r) => {
            const n = naming[r.id];
            const isShown = shown.includes(r.id);
            return (
              <div key={r.id} className="save-row">
                <label className="check">
                  <input type="checkbox" disabled={!r.ready || (!!r.existing && !replace.includes(r.id))}
                    checked={r.include} onChange={(e) => setExcluded((x) => toggle(x, r.id, !e.target.checked))} />
                  <strong>{r.c.field.label || r.id}</strong>
                </label>
                <span className="save-value">
                  <code>{isShown ? r.c.value : "••••••"}</code>
                  <button className="link" onClick={() => setShown((x) => toggle(x, r.id, !isShown))}>
                    {isShown ? t.hide : t.reveal}
                  </button>
                </span>
                {r.c.key ? (
                  <p className="hint">{t.saveTo} <strong>{catalog.get(r.c.key)?.label ?? r.c.key}</strong> <code>{r.c.key}</code></p>
                ) : !n || n.state === "loading" ? (
                  <p className="hint">{t.saveSuggesting}</p>
                ) : n.state === "error" ? (
                  <p className="error">{n.message}</p>
                ) : (
                  <NamingChoice id={r.id} naming={n} catalog={catalog} entries={entries}
                    onLocked={() => void onApiError(new ApiError(423, "locked"))}
                    onChoice={(c) => setChoice(r.id, c)} onLabel={(l) => setProposal(r.id, l)} />
                )}
                {r.target && r.value === null && (
                  <p className="error">{typeOf(r.c, r.target) === "date" ? t.saveBadDate : t.saveBadType}</p>
                )}
                {r.existing && (
                  <label className="check">
                    <input type="checkbox" checked={replace.includes(r.id)}
                      onChange={(e) => setReplace((x) => toggle(x, r.id, e.target.checked))} />
                    {t.replaceValue}
                  </label>
                )}
              </div>
            );
          })}
          <div className="actions">
            <button className="primary" disabled={busy || !toSave.length} onClick={() => void save()}>
              {busy ? t.saveBusy : t.saveButton(toSave.length)}
            </button>
            <button onClick={() => setDismissed(true)}>{t.saveLater}</button>
          </div>
        </>
      )}
      {done > 0 && <p className="fill-done">✓ {t.saveDone(done)}</p>}
      {error && <p className="error">{error}</p>}
    </div>
  );
}

/** reuse: where it goes. new: the proposed key's label, editable. ask: same as a candidate, or new. */
function NamingChoice({ id, naming, catalog, entries, onLocked, onChoice, onLabel }: {
  id: string;
  naming: Extract<Naming, { state: "ready" }>;
  catalog: Map<string, VaultKeyDef>;
  entries: Map<string, VaultKeyMeta>;
  onLocked: () => void;
  onChoice: (c: string) => void;
  onLabel: (label: string) => void;
}) {
  const { suggestion, choice, proposal } = naming;
  const label = proposal && (
    <input className="save-label" value={proposal.label} aria-label={t.fieldLabel} onChange={(e) => onLabel(e.target.value)} />
  );
  if (suggestion.decision === "reuse" && choice === suggestion.key) {
    const k = suggestion.key!;
    return <p className="hint">{t.saveTo} <strong>{catalog.get(k)?.label ?? k}</strong> <code>{k}</code></p>;
  }
  if (suggestion.decision === "new") return <div className="hint">{t.saveNewKey} {label}</div>;
  return (
    <div className="save-ask">
      <p className="hint">{t.suggestAsk}</p>
      {suggestion.candidates.map((c) => (
        <label key={c.key} className="check">
          <input type="radio" name={`save-${id}`} checked={choice === c.key} onChange={() => onChoice(c.key)} />
          {t.askSame} <strong>{c.label}</strong> <code>{c.key}</code>
          {entries.has(c.key) && (
            <small className="hint"> · {t.youHaveValue} <RevealCell id={entries.get(c.key)!.id} onLocked={onLocked} /></small>
          )}
        </label>
      ))}
      <label className="check">
        <input type="radio" name={`save-${id}`} checked={choice === NEW} disabled={!proposal} onChange={() => onChoice(NEW)} />
        {t.askDifferent}
      </label>
      {choice === NEW && label}
    </div>
  );
}

function capitalise(s: string): string {
  return s.charAt(0).toUpperCase() + s.slice(1);
}

function asCandidate(d: VaultKeyDef): KeyCandidate {
  return { key: d.key, label: d.label, description: d.description, value_type: d.value_type, score: 0, exact: false, signals: {} };
}
