# Backend: vault keys as an open set (draft, #60)

Status: **draft for discussion**. Replaces the "shared taxonomy" part of D8 once agreed.

## Problem

Today a vault key must come from a fixed list (`app/vault/taxonomy.py`, 25 keys). That list was a bootstrap, not a model of what people actually need to store. Every procedure asks for something slightly different (a vehicle plate, a degree title, a cadastral reference, the school a child attends), and the set of useful keys depends on **what information has been collected so far**. With a closed list:

- the mapping agent has to drop fields it cannot map to a listed key (`agents/mapping.py`: "unknown keys are dropped"), so the user retypes them every time;
- the Vault tab can only create entries for listed keys (`EntryDialog.tsx`);
- adding a key means a code change and a deploy.

Storage is already open (`service.create` accepts any key). What is missing is a model for **who may create a key, how it is named and described, and how duplicates are avoided**, without breaking the rule that the agent only ever sees metadata, never values.

## Concepts

| Term | Meaning |
| --- | --- |
| **Key definition** | What a piece of data *is*: id, Catalan label and description, value type, origin. Contains no personal data. |
| **Entry** | The user's encrypted value for a key (plus expiry, source, history). At most one per key (single person, D8). |
| **Catalogue** | All key definitions currently known: seed keys plus every key created since. Replaces the closed taxonomy. |
| **Seed keys** | The current `TAXONOMY` list, shipped in code as a starting point. Not special after loading, apart from `origin = seed`. |

A key definition can exist **without an entry**. That is what lets the agent say "this form needs `vehicle.plate`, and you don't have it yet" the second time any form asks for it, and lets a minted key survive the deletion of its value.

## Proposal

### 1. A key registry table

```
vault_keys   key (PK), label, description, value_type,
             origin (seed | user | agent | import),
             status (active | merged), merged_into (nullable, → key),
             created_at, updated_at
```

- `label`: short Catalan name shown in the UI ("Matrícula del vehicle"). `description`: one precise Catalan sentence used by the mapping agent to match form labels. Both describe the key, never a value.
- `vault_entries.key` refers to `vault_keys.key`. An entry can only be written for a defined key, and the API can define the key and write the value in one call (see API).
- Seed keys are upserted at startup with `origin = seed`. Code changes to a seed description update the row unless a user has edited it (tracked with `updated_at > created_at`, or a `user_edited` flag).
- `entry.description` goes away: the description belongs to the key. (Open question 4 covers whether users need a per-entry free-text note.)

*Alternative considered:* no registry, with keys living only on entries. That is simpler, but a key could not exist before it has a value, descriptions would be per entry, and there would be nowhere to record merges. Rejected.

### 2. Naming rules

- Format: `namespace.name`, lower snake case ASCII, regex `^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)?$`, max 64 chars.
- **Namespaces are a small closed list**, and the leaf name is free: `identity`, `contact`, `address`, `family`, `work`, `education`, `health`, `social_security`, `tax`, `bank`, `vehicle`, `property`, `documents`, `other`. A closed list of namespaces keeps the Vault tab groupable and gives the agent something to anchor on. `other` is the escape hatch. Adding a namespace is a code change, which should be rare.
- The key id is an **internal identifier**. The UI shows the label and description, and shows the id only as a secondary detail. That addresses "the concepts are in English" without making ids depend on translation (open question 1).
- The backend generates ids, not the user: it slugifies the label and asks for a namespace. A user never types `vehicle.plate`.

### 3. Who can create keys

| Path | How | Confirmation |
| --- | --- | --- |
| **User, Vault tab** | "Nova dada": label, description (pre-filled from the label), type, namespace. The backend proposes the id and shows similar existing keys before saving. | Saving is the confirmation. |
| **Mapping agent, filling a form** (#21) | For a field with no good match, the agent returns a **key proposal** `{namespace, label, description, value_type}` instead of dropping the field. The type is inferred from the field (date input → `date`, checkbox → `boolean`, file input → `file`). | Shown in the fill dialog (#26) as "dada nova". The definition is persisted only when the user enters or confirms a value for it. The agent never persists keys on its own. |
| **Import** (snapshots, document ingestion #31) | Definitions travel with the data. | Snapshots: none (dev only). Document ingestion: same as the agent path. |

The agent can propose a key but cannot create one: definitions become real only through a user action. That keeps the catalogue from filling up with one-off junk keys from forms that were never submitted.

### 4. Avoiding duplicates and synonyms

An open set will drift (`identity.nif`, `identity.dni`, `identity.document_number`). Three layers:

1. **On creation, deterministic:** normalise the label (lowercase, strip accents and stop words) and compare it with existing labels and ids. An exact or near match returns `409` with the candidates, and the UI offers "use the existing one".
2. **On creation, model:** the mapping agent receives the full catalogue (ids, labels, descriptions; no values) and is told to reuse existing keys and propose a new one only as a last resort. Its proposal goes through layer 1 as well.
3. **Afterwards, merge:** `merge(a → b)` moves the entry (if `b` has none; otherwise the user picks which value to keep), sets `a.status = merged, merged_into = b`, and keeps `a` as an alias. Lookups and the exact-label matcher follow aliases, so old fill plans and history keep working.

### 5. Privacy of metadata

Key definitions are not encrypted and are sent to the LLM. With an open set this needs care:

- **Value leakage into labels or descriptions.** A user might write "El meu DNI 12345678Z" as a description. The backend lints labels and descriptions with the same detectors as the chat redactor (NIF/NIE, IBAN, email, phone, dates, long digit runs) and rejects matches. Agent-proposed text comes from public form labels, so the risk is low there, but it goes through the same lint.
- **The key itself can be sensitive.** The existence of `health.disability_degree` or `family.gender_violence_victim` says something about the person even with no value. For the hackathon: accept this, since metadata stays local and the agent needs it to work. Later we could hide such keys from the agent unless a procedure asks for them (open question 5).
- **Catalogue provenance** (which form created a key) is useful for debugging, but it builds a history of the user's procedures. Store only `origin`, not the form or case id.

### 6. API and tool changes

| Now | Proposed |
| --- | --- |
| `GET /vault/taxonomy` | `GET /vault/catalog`: all active definitions, each with `has_entry`, `origin` and, for merged keys, `aliases`. |
| — | `POST /vault/catalog` `{namespace, label, description, value_type}` → definition, or `409 {candidates}`. |
| — | `PATCH /vault/catalog/{key}` (label, description; type only while there is no entry). |
| — | `POST /vault/catalog/{key}/merge` `{into}`. |
| `POST /vault/entries` (any key) | Requires a defined key, or an inline `define` block that creates the definition in the same transaction. |
| `vault_list_keys` tool | Returns the catalogue, including keys without an entry (`present` / `missing` / `expired`). |
| mapping `FillPlan` | Items are `{field_id, key}` or `{field_id, proposal}`. Unmapped fields are no longer dropped silently. |

### 7. Snapshots and tests

- Snapshot files may contain any key that passes the naming rules. Keys not in the seed list carry `label`, `description` and `value_type` inline, and load with `origin = import`.
- `test_snapshots.py` checks naming rules and inline definitions, instead of taxonomy membership.

## Open questions

1. **Language of key ids.** Option A: English ids (`vehicle.plate`), as now, treated like code identifiers and never shown as the main text. Option B: Catalan ids (`vehicle.matricula`, `identitat.nif`). B is friendlier when an id leaks into the UI or logs, but it mixes languages if the app ever gets a Spanish or English UI. **Recommendation: A**, with the UI showing only labels.
2. **Namespaces closed or open?** Proposed closed with `other`. Is `other` enough, or should the agent be able to propose a namespace too?
3. **Seed list size.** Keep the current 25, or grow it from the hero procedures (#10) so the demo rarely needs to mint keys? Or shrink it, to show that minting works?
4. **Per-entry notes.** With `description` moving to the key, does the user need a free-text note per entry ("the old address, before moving")? If so, it is user text that could contain personal data, so it must be encrypted like the value.
5. **Sensitive keys** (section 5): hide some namespaces from the agent by default?
6. **Composite data.** Is an address one key or five? Today it is five (`address.street`, ...). Minted keys could also be structured (`value_type = object`), but that complicates mapping. Proposal: stay flat.
7. **Multiple values per key** (several phones, two vehicles). Out of scope while the vault is single-person, single-value (D8). Flag it for later.

## Follow-up issues (after review)

- Backend: `vault_keys` registry, seed loading, catalogue API, naming rules, dedup check, metadata lint, merge.
- Frontend: Vault tab "Nova dada" with label-first creation, similar-key suggestions, grouping by namespace, merge action.
- Mapping agent (#21): return key proposals; fill dialog (#26) confirms them.
- Snapshots and tests: inline definitions.
- `design/architecture.md` D8 and `design/backend/vault.md`: point to this doc.
