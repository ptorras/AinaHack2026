# Architecture and decisions

Companion to [overview.md](overview.md). This file records the design decisions that fill the gaps in the overview and the interface contracts that let components be built in parallel. > **Note:** `design/backend/*` is a parallel draft of the backend design. Where they differ, issue #1 decides; until then the scaffold follows this file.

If you change a contract, update this file in the same PR and post a `📐 DECISION:` comment on the issue.

## Decisions

| # | Topic | Decision |
| --- | --- | --- |
| D1 | Flow data | The GenCat catalogue is ingested into SQLite. Steps come straight from the dataset (linear, ordered by `pas_id`). When a procedure is opened, an LLM extracts structured requirements (documents, step kinds) from the free-text fields; the result is cached as JSON. 2–3 hand-curated "hero" procedures override the cache for the demo. |
| D2 | Fill channels (P0) | Fillable (AcroForm) PDFs filled server-side, and a Chrome MV3 extension demoed on a local mock form. DOCX through the Word add-in (#106): the app as Word's task pane, with the document as the form. XLSX is P2. Flat (non-fillable) PDFs are out of scope. |
| D3 | Frontend | React + Vite + TypeScript, Zustand for shared state. The procedure view shows the official page, online links, forms and related procedures, not a diagram (#23 📐 DECISION). |
| D4 | Agent tools | Internal tools only: the backend agent uses OpenAI-style function calling against the BSC endpoint. No MCP server for now; the tool layer is a plain Python module so an MCP wrapper can be added later. |
| D5 | Threat model | The LLM provider and the agent are untrusted with personal data. The local backend, the local UI and the user are trusted. Personal values never enter a prompt, a tool result, a log line or the chat history. |
| D6 | Privacy-preserving fill | The agent sees only form field descriptors and vault key metadata. It returns a **mapping** `field_id → vault key` **or a template over keys** (#74, [forms.md](backend/forms.md#templates)). A model answer is kept only if the field's label, context or id shares a meaningful word with the key; otherwise the field is left for the user (#173). When the document type or number boxes repeat with the same label, only the first (the applicant's) is filled, and the model is not asked about the others. A field whose context (for PDFs, its section heading) says the section is someone else's, such as a company, a representative, the second applicant, an animal or children, gets nothing from the vault (#129, #136). Deterministic code resolves values, the user approves the full list in the UI, and code writes the values. |
| D7 | Missing values | The agent **asks** for fields the vault could not fill (status `missing_value` or `unmapped` in `WorkspaceContext.fill`) in the chat, by calling `request_missing_values`. The user **answers** in the **fields view** of the side panel (one row per field, with an inline secure input), or by typing straight into the form; the chat only points to the panel ("Ves al camp"), it never has inputs (#76, #79, #126). The value goes from the UI to the fill store, and to `/forms/fill` as `answers`. It never enters a prompt, a tool result or the chat history: the agent only sees the field's status change to `answered` or `skipped`. Saving answers to the vault is a separate step that the user confirms (#72). The agent is told to redirect users who type personal data in the chat, and the backend redacts obvious identifiers (DNI/NIE, IBAN, phone, email) from chat input before it reaches the model. The chat panel masks the same identifiers in the browser first (`features/chat/redact.ts`, kept in step with `agents/redaction.py`), so they are never shown, kept in the history or sent, and a note under the message says so (#25). Issues: #25, #68, #69, #71, #72, #76–#80. |
| D8 | Vault schema | Keys are an open catalogue (#84, [vault-keys.md](backend/vault-keys.md)): `vault_keys` holds definitions (Catalan id `namespace.nom` with a closed namespace list plus `altres`, label, description, value type, origin `seed`/`user`/`snapshot`, merges) and `vault_key_aliases` their Catalan/Spanish aliases. Seed keys load at startup. Entries need a defined key and carry the encrypted value, provenance (`manual`/`snapshot`/`form`) and validity dates. The vault holds one individual's data, so each key appears at most once (no dependants or companies for now). Labels, descriptions and aliases describe the key, never the value, and are linted for values before they are saved. |
| D9 | Vault crypto | Master password → Argon2id → key that encrypts each value with AES-GCM. The vault is unlocked per session and locks automatically after inactivity. Every value release is written to an audit log (key, purpose, time; never the value). |
| D10 | Chat ↔ Workspace sync | Every chat request carries the current `WorkspaceContext`. The agent changes the UI only through `ui_actions` returned alongside its reply. Messages are tagged with `procedure_id` and `step_id`, and the chat panel filters on them. |
| D11 | Cases | A **case** is a user's instance of a procedure (selected modality, per-step status, filled documents). Cases are persisted so a procedure can be redone next year from the previous case. |
| D12 | Search | Hybrid search in a shared `app/search/` module (#6), used by procedures and, next, by the vault key catalogue (#85): BM25 computed in Python (`search/bm25.py`, readable and tunable k1, b and per-field weights) over prefix-6 stems (`search/text.py`), plus embeddings from the API (`qwen3-embedding`, no local model; queries carry an instruction prefix), merged with reciprocal rank fusion (k = 60), then the API `rerank` model reorders the top 20 procedures. Procedure vectors (title + description) are computed by `make embed-catalogue` and stored as a float16 matrix under `DATA_DIR/vectors`. Query embeddings and reranks time out (`EMBEDDING_TIMEOUT`) and fall back to BM25, with a 60 s cooldown after a failure, so search works offline. Procedure filters: category path, profile, online-available, organism, procedure type (`tipus`), applied in SQLite; yearly editions are collapsed to the latest. Catalan rows (`idioma = 'ca'`) only. Quality (`make eval-search ARGS=--compare`): BM25 MRR 0.79 on the seed queries and 0.09 on everyday wording; hybrid + rerank 0.83 and 0.68. Details: [search.md](backend/search.md) (#60/#6). |
| D13 | Models | `prelude-9b` for generation: chat with tool calling, form-field mapping (D6), flow extraction (D1) and new vault key definitions. `qwen3-embedding` for search (D12). `catdecide-1` for the vault key `reuse`/`new`/`ask` decision (#86, search.md). `alia-40b` is a config-only fallback for extraction (`LLM_EXTRACTION_MODEL`). Both are reasoning models: pass `reasoning_effort="none"` for JSON tasks; keep reasoning on for the chat loop. Prelude: put the JSON schema in the prompt and validate (strict `json_schema` yields malformed JSON); never use bare `json_object`. Spike results: issue #8. |
| D14 | Fairness ("unbiased, democratic") | Answers about procedures cite the official source URL. A plain-language mode uses the dataset's `modalitat_comunicacio_clara` text when present. No user profiling beyond what the user puts in the vault. |

## Components

```
src/
├── backend/            FastAPI app (Python, uv)
│   └── app/
│       ├── api/        HTTP routers only: validation and wiring, no logic
│       ├── catalogue/  GenCat ingest, procedure repository, procedure search, flow extraction
│       ├── search/     hybrid search shared by catalogue and vault: BM25, API embeddings, RRF, rerank (D12)
│       ├── vault/      crypto, storage, key catalogue, consent and audit
│       ├── cases/      user procedure instances and step progress
│       ├── forms/      field extraction and filling per format (pdf, docx, xlsx)
│       ├── agents/     LLM client, tool registry, chat agent, mapping agent, redaction
│       └── schemas.py  shared Pydantic contracts (mirrors frontend/src/api/types.ts)
├── frontend/           React app
│   └── src/
│       ├── api/        typed client and contract types
│       ├── state/      Zustand store: workspace context shared with the chat
│       └── features/   workspace/, vault/, chat/, fill/, word/ (the app as Word's task pane, #106)
├── desktop/            Electron shell: official sites inside the app (#116), Word forms opened in Word
├── word-addin/         Word add-in manifest (task pane = the app at /?host=word) and set-up notes
└── extension/          Chrome MV3 extension + mock form for the demo
```

Each package is owned by one area label (`area:vault`, `area:workspace`…). Packages talk to each other only through their `service.py` functions and the types in `schemas.py`.

## Contracts

### HTTP API (prefix `/api`)

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/procedures?q=&category=&profile=&online=&organism=&tipus=&limit=` | Search and filter procedures → `ProcedureSummary[]` |
| GET | `/procedures/categories` | Category tree → `CategoryNode[]` |
| GET | `/procedures/{id}` | Full procedure with modalities and steps → `ProcedureDetail`, with `url` (official page), `online_urls`, `forms` (PDF, DOCX, XLSX links from the steps) and `related` (reliable relations to procedures to do before or after, #23) |
| GET | `/procedures/{id}/flow?modality=` | Structured flow (D1) → `ProcedureFlow` |
| POST | `/procedures/find` | Procedure finder (#93): `FindRequest` (a request in the user's own words) → `FinderResult` (up to 3 procedures with official URL and reason, or a clarifying question) |
| POST | `/vault/unlock` | `{password}` → session token (also `/vault/lock`, `/vault/status`) |
| GET | `/vault/keys` | Key metadata only → `VaultKeyMeta[]` |
| POST | `/vault/entries` | Create entry `VaultEntryWrite` |
| PATCH / DELETE | `/vault/entries/{id}` | Update / delete |
| POST | `/vault/entries/{id}/reveal` | Show the value **to the UI** (user action, audited) |
| GET / POST | `/vault/documents` | List stored documents (metadata, works locked) / upload multipart `file`, `kind`, `title`, `procedure_id` (#67) |
| GET | `/vault/documents/{id}/content` | Decrypted file as an attachment (audited `download`) |
| DELETE | `/vault/documents/{id}` | 409 while a `file` entry holds it |
| GET / POST | `/vault/catalog` | Key definitions with `has_entry` → `VaultKeyDef[]` / define a key `VaultKeyCreate` (409 `{candidates}` on an existing id, 422 when metadata contains a value) |
| GET | `/vault/catalog/search?q&k&value_type` | Keys a Catalan or Spanish label or description refers to → `KeyCandidate[]` (BM25 + embeddings, #85) |
| POST | `/vault/catalog/suggest` | Key-naming agent (#86): `KeySuggestRequest {description, value_type?}` → `KeySuggestion` (`reuse` / `new` / `ask`, proposed `VaultKeyCreate`). Saves nothing; 422 when the description contains a value |
| GET / PATCH | `/vault/catalog/{key}` | One definition (merges followed) / edit label, description, type (type only without an entry) |
| POST | `/vault/catalog/{key}/aliases` | `{text}`: learn another name for a key (origin `learned`, #102); 409 if it names another key, 422 if it contains a value |
| POST | `/vault/catalog/{key}/merge` | `VaultKeyMerge {into, keep?}`: move the value and aliases to `into` (423 if locked) |
| GET | `/vault/taxonomy` | Deprecated: the catalogue in the pre-#84 shape |
| GET / POST | `/cases`, `/cases/{id}` | List, create and update cases and step status |
| POST | `/forms/upload` | Multipart file → `FormRef`. PDFs carry `pdf_kind`: `acroform` (fill via `/forms/fill`), `xfa` (browser viewer + `/forms/fill-values`), `flat` (by hand). 400 if not a readable PDF/DOCX/XLSX |
| POST | `/forms/fetch?url=` | Catalogue link → `FormRef` (as upload). Only `*.gencat.cat` over http(s), each redirect re-checked; 400 if the link is not a PDF or DOCX, 502 if the server fails |
| GET | `/forms/files/{ref}` | A stored blank form (from upload or fetch), for the workspace PDF viewer (#23). 400 for a malformed ref, 404 if absent |
| GET | `/forms/files/{ref}/word?procedure=&title=` | A stored DOCX as a download for Word (#106), tagged with custom document properties `AinaProcedure` / `AinaTitle` so the Word add-in opens the same tràmit |
| POST | `/forms/inspect` | Upload or reference a form → `FormField[]` (no values) |
| POST | `/forms/map` | `FormField[]` → `FillPlan` (agent mapping, D6) |
| POST | `/forms/explain` | `ExplainRequest {form, fields, procedure_title?}` → `{explanations: {field_id: text}}`: plain-language Catalan help per field for the fill panel (#78). Value-free, cached |
| POST | `/forms/ask` | `FieldQuestion {form, field, question, explanation?, history}` → `FieldAnswer`: single-turn question about one field (#80), redacted first, until the chat loop (#20) handles it |
| POST | `/forms/consent` | `FillConsent` → `ConsentToken` (D6). 400 if an approved field is not in the plan or its entry has no value; 423 if locked |
| POST | `/forms/fill` | `FormFillRequest {consent_token, answers}` → filled PDF (AcroForm only). Redeems the token (403); vault values for approved fields, then `answers` (typed by the user, win on overlap). 400 for XFA/flat or unknown fields, never echoing values. The file is deleted once sent (`Cache-Control: no-store`) |
| POST | `/forms/fill-values` | `{consent_token}` → `{values: {field_id: value}}` for the approved fields, for the in-browser PDF viewer. Redeems the token (403 on reuse or expiry) |
| POST | `/chat` | `ChatRequest` → `ChatResponse` |
| POST | `/chat/stream` | `ChatRequest` → SSE: `thinking`, `tool {name}`, `delta {text}`, `reset`, then `done {response: ChatResponse}` (#112) |
| POST | `/extension/pair`, `/extension/fill-values` | Extension pairing, and resolving a consented `FillPlan` to values for the content script |

### Core types (see `src/backend/app/schemas.py`, mirrored in `src/frontend/src/api/types.ts`)

- `VaultKeyMeta {id, key, value_type, description, created_at, expires_at, source, has_value}`: never contains the value.
- `FormField {field_id, label, field_type, context, options?}`: what the agent sees of a form. `context` is nearby text: for web forms the fieldset legend, nearest heading and help text; for PDFs the section heading (`shared/pdf-fill`, #136).
- `FillPlan {form_ref, items: [{field_id, vault_key, confidence}], missing: [field_id]}`: agent output, value-free.
- `FillConsent {plan, approved_field_ids}` → backend issues a single-use `consent_token`. The token is bound to a frozen copy of the approved `(field_id, vault keys)` pairs, validated at issue. It expires after `CONSENT_TTL_SECONDS` (300) and when the vault session ends (lock, idle, unlock). Unapproved fields are never decrypted. `vault.resolve_values` audits one row per entry read (`fill_pdf` / `fill_web`, purpose `form:<ref>`). The review flow is decided on #26.
- `WorkspaceContext {tab, procedure_id?, modality_id?, step_id?, case_id?, filters, fill?}`
- `FillContext {form, fields: [FillFieldState]}`, where `FillFieldState` is a `FormField` plus `status` (`autofill | missing_value | unmapped | answered | skipped`) and `vault_key?`. It is built from the `FillPlan` with `FillContext.from_plan`, then updated by the UI as the user answers. Never carries a value.
- `ChatRequest {message, context, history_ids?}` / `ChatResponse {message, ui_actions: UIAction[]}`
- `ChatMessage.procedures: FoundProcedure[]` (#110): the procedures an assistant reply found, in order, with their official URL. The reply text lists them with title, reason and URL (#111); the panel adds an "Obre el N" button for each, which opens it without a model call (#121), and sends them back in `history`, so a follow-up ("obre el primer") resolves to a known id; `ui_select_procedure` only accepts such ids. The last listed procedures also go into the discovery system prompt (#152): a question about them is answered with `get_procedure`, not a new search, and the discovery toolset then adds `reply` (answer without another tool), since the first round still requires a tool call.
- `UIAction {type: "select_procedure" | "select_step" | "set_filters" | "set_step_status" | "open_fill" | "request_missing_value", payload}`. For `request_missing_value`, the payload is a `MissingValueRequest {form, fields: FormField[], reason?}` that the backend builds from `WorkspaceContext.fill`, so the agent can't invent fields.

### Agent tools (function calling, D4)

`search_procedures(query, filters)`, `find_procedure(request)` (#93: an LLM loop of literal searches for requests in the user's own words), `get_procedure(id)`, `get_flow(id, modality)`, `list_vault_keys(status?, namespace?)` (the key catalogue with `present` / `missing` / `expired`, #103), `propose_fill_plan(form_ref)`, `request_missing_values(field_ids, reason?)`, plus one `ui_*` tool per `UIAction`. No tool returns a vault value. The chat loop passes the request's `WorkspaceContext` to `tools.call(..., context=)`. Tools read it with `current_context()`, and it is never a tool parameter.

### Extension ↔ backend

The extension pairs with the backend through a one-time code shown in the UI and stores the resulting token. The content script collects `FormField[]` from the page (`label`, `name`, `id`, `aria-*`, placeholder) and sends them to `/forms/map`. After the user approves the plan in the extension popup, the extension calls `/extension/fill-values`, which returns values only for the approved fields, and writes them into the DOM. Values exist only in the extension and the page, never in the agent.
