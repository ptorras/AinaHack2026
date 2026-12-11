# Initial backlog

Proposed issues, to be created on GitHub with the `issues` skill. Each fits in about half a day
and touches one package, so several people and agents can work in parallel. Decision ids (D1…)
refer to [architecture.md](architecture.md). Interfaces are already stubbed: each issue replaces
`NotImplementedError` in the named files without changing the signatures. If a signature has to
change, post a `📐 DECISION:` comment first.

**Unblocked from day one** (they depend only on contracts that already exist): 1, 2, 6, 9, 14, 17, 20, 21, 23, 27.
Frontend issues can develop against stubbed endpoints (HTTP 501) or hard-coded fixtures.

## Infra

| # | Title | Labels | Depends on |
| --- | --- | --- | --- |
| 1 | Create GitHub labels and CI (pytest, ruff, `npm run build`) | chore, infra, P1 | — |

## Catalogue: `app/catalogue` (area:workspace, area:backend)

| # | Title | Labels | Depends on |
| --- | --- | --- | --- |
| 2 | Implement GenCat ingest: paginated fetch with raw cache, group rows into procedures/modalities/steps, load DB | feature, P0 | — |
| 3 | Implement `category_tree` and `get_procedure` | feature, P0 | 2 |
| 4 | BM25 search with SQLite FTS5 and filters (category prefix, profile, online, organism) | feature, P0 | 2 |
| 5 | Local multilingual embeddings and reciprocal-rank fusion with BM25 (`--extra search`) | feature, P1 | 4 |
| 6 | Build `raw_flow` from dataset steps and channels (forms → FORM requirements) | feature, P0 | — (use a fixture) |
| 7 | LLM flow extraction with validation, retry and caching; `get_flow` resolution order | feature, area:chat, P1 | 6, 20 |
| 8 | Choose and hand-curate 2–3 hero procedures with fillable PDF forms (curated JSON + demo story) | design, P0 | 2 |

## Vault: `app/vault` (area:vault)

| # | Title | Labels | Depends on |
| --- | --- | --- | --- |
| 9 | Crypto primitives: Argon2id KDF and AES-GCM with associated data, unit tests | feature, P0 | — |
| 10 | Vault session: initialise, unlock, lock, idle auto-lock, 423 when locked | feature, P0 | 9 |
| 11 | Vault CRUD, `list_keys`, `reveal` and audit log | feature, P0 | 10 |
| 12 | Consent tokens (single use, short TTL) and `resolve_values` | feature, P0 | 11 |

## Cases: `app/cases` (area:workspace)

| # | Title | Labels | Depends on |
| --- | --- | --- | --- |
| 13 | Cases service: create (incl. "repeat from last year"), list, update step status, attach documents | feature, P1 | — |

## Forms: `app/forms` (area:backend)

| # | Title | Labels | Depends on |
| --- | --- | --- | --- |
| 14 | PDF AcroForm adapter: inspect fields (labels, tooltips, options, no values) and fill | feature, P0 | — |
| 15 | Forms service: upload, fetch from catalogue URL, inspect, fill via consent token, store output in case | feature, P0 | 12, 14 |
| 16 | DOCX/XLSX adapters (`--extra office`) | feature, P2 | 14 |

## Agents: `app/agents` (area:chat)

| # | Title | Labels | Depends on |
| --- | --- | --- | --- |
| 17 | Register agent tools (search, procedure, flow, vault key metadata, fill plan, `ui_*`) with a test that no tool returns vault values | feature, P0 | — (stubs) |
| 18 | Chat agent loop: context summary, redaction, tool rounds, UI-action collection, Catalan system prompt with source citations | feature, P0 | 17 |
| 19 | Mapping agent: deterministic label matcher + LLM for leftovers, validated `FillPlan` | feature, P0 | 20 |
| 20 | Spike: measure Prelude-9B / ALIA-40B function calling and JSON output reliability; pick models per task | research, P0 | — |

## Frontend: `src/frontend` (area:frontend)

| # | Title | Labels | Depends on |
| --- | --- | --- | --- |
| 21 | Procedure browser: search, category tree, filters, results | feature, area:workspace, P0 | (3, 4 for real data) |
| 22 | Procedure view: modality picker, flow diagram, requirements panel with "where to submit", step status from the case | feature, area:workspace, P0 | 6, 13 |
| 23 | Vault tab: unlock screen, sortable/filterable table, CRUD with taxonomy picker, reveal with timeout | feature, area:vault, P0 | (11 for real data) |
| 24 | Chat panel: step-filtered history, UI actions, loading/error states, Markdown with links | feature, area:chat, P0 | 18 |
| 25 | Fill dialog: inspect → plan review (keys only) → consent → download; secure missing-value input saved to the vault | feature, area:vault, P0 | 15, 19 |

## Extension: `src/extension` (area:extension)

| # | Title | Labels | Depends on |
| --- | --- | --- | --- |
| 26 | Pairing: backend `/extension/pair` + token check, popup pairing UI, pairing code in the Vault tab | feature, P1 | 11 |
| 27 | Content script: collect `FormField[]` (no values), apply values with input events, highlight and undo; works on the mock form | feature, P0 | — |
| 28 | Popup flow: analyse → review plan → approve → fill, via background worker | feature, P0 | 12, 19, 27 |

## Optional and demo

| # | Title | Labels | Depends on |
| --- | --- | --- | --- |
| 29 | Plain-language mode (D14): prefer `comunicació clara` text, simplify on request | feature, P2 | 18 |
| 30 | Document ingestion: local PII redaction → field detection → values back into the vault with provenance | feature, P2 | 11 |
| 31 | Speech input and output for the chat | feature, area:chat, P2 | 18 |
| 32 | End-to-end demo script and rehearsal on the hero procedures | chore, P1 | 8, 25, 28 |
