# Initial backlog

Initial issues, created on GitHub (numbers below are GitHub issue numbers). GitHub is the source of truth from now on; this file is a snapshot. Each fits in about half a day
and touches one package, so several people and agents can work in parallel. Decision ids (D1…)
refer to [architecture.md](architecture.md). Interfaces are already stubbed: each issue replaces
`NotImplementedError` in the named files without changing the signatures. If a signature has to
change, post a `📐 DECISION:` comment first.

**Start here:** #1 reconciles this design with `design/backend/*` (do it first).

**Unblocked from day one** (they depend only on contracts that already exist): #2, #3, #7, #11, #16, #19, #8, #22, #24, #28.
Frontend issues can develop against stubbed endpoints (HTTP 501) or hard-coded fixtures.

## Design

| # | Title | Labels | Depends on |
| --- | --- | --- | --- |
| #1 | Reconcile design/backend/* with architecture.md and the scaffold | design, backend, P0 | — |

## Infra

| # | Title | Labels | Depends on |
| --- | --- | --- | --- |
| #2 | Set up CI (pytest, ruff, `npm run build`) | chore, infra, P1 | — |

## Catalogue: `app/catalogue` (area:workspace, area:backend)

| # | Title | Labels | Depends on |
| --- | --- | --- | --- |
| #3 | Implement GenCat ingest: paginated fetch with raw cache, group rows into procedures/modalities/steps, load DB | feature, P0 | — |
| #4 | Implement `category_tree` and `get_procedure` | feature, P0 | #3 |
| #5 | BM25 search with SQLite FTS5 and filters (category prefix, profile, online, organism) | feature, P0 | #3 |
| #6 | Hybrid search: API embeddings (`qwen3-embedding`), reciprocal rank fusion with BM25 and `rerank`, in shared `app/search/` | feature, P1 | #5 |
| #7 | Build `raw_flow` from dataset steps and channels (forms → FORM requirements) | feature, P0 | — (use a fixture) |
| #9 | LLM flow extraction with validation, retry and caching; `get_flow` resolution order | feature, area:chat, P1 | #7, #8 |
| #10 | Choose and hand-curate 2–3 hero procedures with fillable PDF forms (curated JSON + demo story) | design, P0 | #3 |

## Vault: `app/vault` (area:vault)

| # | Title | Labels | Depends on |
| --- | --- | --- | --- |
| #11 | Crypto primitives: Argon2id KDF and AES-GCM with associated data, unit tests | feature, P0 | — |
| #12 | Vault session: initialise, unlock, lock, idle auto-lock, 423 when locked | feature, P0 | #11 |
| #13 | Vault CRUD, `list_keys`, `reveal` and audit log | feature, P0 | #12 |
| #14 | Consent tokens (single use, short TTL) and `resolve_values` | feature, P0 | #13 |

## Cases: `app/cases` (area:workspace)

| # | Title | Labels | Depends on |
| --- | --- | --- | --- |
| #15 | Cases service: create (incl. "repeat from last year"), list, update step status, attach documents | feature, P1 | — |

## Forms: `app/forms` (area:backend)

| # | Title | Labels | Depends on |
| --- | --- | --- | --- |
| #16 | PDF AcroForm adapter: inspect fields (labels, tooltips, options, no values) and fill | feature, P0 | — |
| #17 | Forms service: upload, fetch from catalogue URL, inspect, fill via consent token, store output in case | feature, P0 | #14, #16 |
| #18 | DOCX/XLSX adapters (`--extra office`) | feature, P2 | #16 |

## Agents: `app/agents` (area:chat)

| # | Title | Labels | Depends on |
| --- | --- | --- | --- |
| #19 | Register agent tools (search, procedure, flow, vault key metadata, fill plan, `ui_*`) with a test that no tool returns vault values | feature, P0 | — (stubs) |
| #20 | Chat agent loop: context summary, redaction, tool rounds, UI-action collection, Catalan system prompt with source citations | feature, P0 | #19 |
| #21 | Mapping agent: deterministic label matcher + LLM for leftovers, validated `FillPlan` | feature, P0 | #8 |
| #8 | Spike: measure Prelude-9B / ALIA-40B function calling and JSON output reliability; pick models per task | research, P0 | — |

## Frontend: `src/frontend` (area:frontend)

| # | Title | Labels | Depends on |
| --- | --- | --- | --- |
| #22 | Procedure browser: search, category tree, filters, results | feature, area:workspace, P0 | (#4, #5 for real data) |
| #23 | Procedure view: modality picker, flow diagram, requirements panel with "where to submit", step status from the case | feature, area:workspace, P0 | #7, #15 |
| #24 | Vault tab: unlock screen, sortable/filterable table, CRUD with taxonomy picker, reveal with timeout | feature, area:vault, P0 | (#13 for real data) |
| #25 | Chat panel: step-filtered history, UI actions, loading/error states, Markdown with links | feature, area:chat, P0 | #20 |
| #26 | Fill dialog: inspect → plan review (keys only) → consent → download; secure missing-value input saved to the vault | feature, area:vault, P0 | #17, #21 |

## Extension: `src/extension` (area:extension)

| # | Title | Labels | Depends on |
| --- | --- | --- | --- |
| #27 | Pairing: backend `/extension/pair` + token check, popup pairing UI, pairing code in the Vault tab | feature, P1 | #13 |
| #28 | Content script: collect `FormField[]` (no values), apply values with input events, highlight and undo; works on the mock form | feature, P0 | — |
| #29 | Popup flow: analyse → review plan → approve → fill, via background worker | feature, P0 | #14, #21, #28 |

## Optional and demo

| # | Title | Labels | Depends on |
| --- | --- | --- | --- |
| #30 | Plain-language mode (D14): prefer `comunicació clara` text, simplify on request | feature, P2 | #20 |
| #31 | Document ingestion: local PII redaction → field detection → values back into the vault with provenance | feature, P2 | #13 |
| #32 | Speech input and output for the chat | feature, area:chat, P2 | #20 |
| #33 | End-to-end demo script and rehearsal on the hero procedures | chore, P1 | #10, #26, #29 |
