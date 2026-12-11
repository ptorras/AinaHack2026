# Backend architecture: overview

A single **FastAPI** application in `src/backend/`, running **locally** on the user's machine (bound to `127.0.0.1`), organised in modules that own separate data. It serves the frontend (Workspace, Vault and Chat tabs, see `design/frontend.md`) and runs the chat agent.

## Components

```
                    ┌──────────────────────── FastAPI app ────────────────────────┐
 Frontend ──HTTP──▶ │  /procedures   (catalog)     ──▶ procedures.db  (public)    │
 (Workspace,        │  /vault        (vault)       ──▶ vault.db       (private)   │
  Vault, Chat) ◀─SSE│  /chat         (agent) ──tools──▶ catalog + vault (via MCP) │
                    │  /forms        (forms: extract + fill PDF/DOCX/web)         │
                    │  /mcp          (MCP server: catalog + vault tools)          │
 Browser ext. ─────▶│  /connector    (capture pages, web form extract/fill)       │
                    └─────────────────────────────────────────────────────────────┘
                                      ▲
                       GenCat open data (import script)
```

| Module | Responsibility | Data |
| --- | --- | --- |
| `catalog` | Import, browse (category tree) and search GenCat tràmits. Form schemas are attached to tràmits when available. | `procedures.db`, see [procedures.md](procedures.md) |
| `vault` | Store the user's personal data with metadata (type, expiry, source). Resolve values **only** inside trusted code paths. | `vault.db`, see [vault.md](vault.md) |
| `agent` | Chat loop with the LLM. Uses catalog and vault tools and emits workspace events so the UI stays in sync with the chat. | none of its own (chat history may be kept in memory for now) |
| `forms` | `FormAdapter` per format (PDF, DOCX, web): extract a form's fields, fill it with resolved vault values. | `form_schema` in `procedures.db`, see [forms.md](forms.md) |
| `connector` | Localhost API for the browser extension: pairing, captures, web form schemas, fill commands. | none, see [`design/extension.md`](../extension.md) |
| `mcp` | Exposes catalog and vault tools over MCP, so the in-app agent and external MCP clients use the same tools. | none |

## Two databases, on purpose

- **`procedures.db`** holds public, rebuildable data. It can be dropped and re-imported at any time and is safe to log and to show to the model.
- **`vault.db`** holds private user data. It is never re-imported, never logged, and its values never enter the model's context (see below).

Each database has its own SQLAlchemy engine, session factory and `Base`, so no query can join across them by accident. Both use SQLite files whose paths come from `.env`.

## Core principle: the model sees keys, never values

The agent works with **vault keys** (e.g. `identitat.nif`, `adreca.codi_postal`; see [vault-keys.md](vault-keys.md)) and their metadata (present or missing, expired or not). When a form has to be filled, the agent produces a *mapping* from form fields to vault keys. The backend resolves that mapping to real values outside the LLM loop, and they go only to the frontend or the output document. See [vault.md](vault.md#agent-tools).

## Agent ↔ Workspace sync

The frontend doc puts this first: the chat must always be synced with the Workspace.

- The frontend sends the current **workspace context** (selected tràmit, modalitat, step, open form) with every chat message.
- The agent streams back over SSE. The stream carries **text tokens** and **workspace events**, e.g. `select_procedure`, `filter_catalog`, `set_field_mapping`, `request_user_input`. The frontend applies the events to the Workspace.
- The workspace context is the only state the agent needs. For the demo, no server-side session store is required beyond it.

## Users

There is a **single demo user** for now and no authentication. Vault rows still carry a `user_id` so that adding accounts later doesn't need a schema change.

## Proposed code layout

```
src/backend/
  app/
    main.py            # FastAPI app, mounts routers + MCP
    config.py          # settings from .env (DB paths, LLM keys)
    db/
      procedures.py    # engine/session/Base for procedures.db
      vault.py         # engine/session/Base for vault.db
    catalog/           # models, schemas, router, search, import
    vault/             # models, schemas, router, crypto (pluggable)
    agent/             # chat loop, tool definitions, SSE events
    mcp/               # MCP server wiring the catalog + vault tools
  scripts/
    import_gencat.py   # GenCat dataset -> procedures.db
  tests/
```

## Open questions

- ~~Vault encryption scheme~~: decided, D9 (see [vault.md](vault.md#encryption-d9)).
- How well field extraction works on real forms (flat PDFs, DOCX without content controls). See [forms.md](forms.md).
- Whether chat history and user cases ("expedients", for reusing last year's answers) are stored, and in which database.
- LLM provider and model for the agent.
