# Aina Hack 2026

Help people deal with the public administration through an agent, without exposing their
personal data to the model. Find a procedure (GenCat catalogue), see its steps, and fill its
forms from a local encrypted vault: the agent only sees vault key names, never values.

Design: [design/overview.md](design/overview.md) · decisions and contracts:
[design/architecture.md](design/architecture.md) · work board: GitHub Issues (see the `issues` skill).

## Quick start

Requirements: [uv](https://docs.astral.sh/uv/), Node 20+, Chrome (for the extension).

```bash
make setup     # install deps, create src/backend/.env (add LLM_API_KEY) and src/frontend/.env
make dev       # backend http://localhost:8000/docs + UI http://localhost:5173, Ctrl-C stops both
make help      # all targets: dev-mock, backend, frontend, ingest, test, lint, build, clean
```

`make dev-mock` also serves the extension's mock form on http://localhost:8080. Ports can be
changed with `BACKEND_PORT`, `FRONTEND_PORT` and `MOCK_PORT`.

## Debugging (VS Code)

Install the recommended extensions (Python, Python Debugger), run `make setup`, then pick a
configuration in *Run and Debug*:

| Configuration | What it does |
| --- | --- |
| **Full stack** | FastAPI under the debugger + Vite + Chrome; breakpoints in Python and React |
| Full stack + extension | Same, plus a Chrome profile with the extension loaded on the mock form |
| Backend: FastAPI | Only the API (auto-reload, breakpoints survive reloads) |
| Backend: pytest (all / current file) | Debug tests |
| Backend: GenCat ingest | Debug the catalogue import |
| Frontend: Chrome | Vite + Chrome only (use with `make backend` in a terminal) |

To debug the extension's service worker, open `chrome://extensions` in the launched browser and
click "service worker" under the extension.

## Layout

```
src/backend/    FastAPI app (catalogue, vault, cases, forms, agents)
src/frontend/   React + Vite + TS (Workspace, Vault, Chat)
src/extension/  Chrome MV3 extension + mock form
design/         design docs and backlog snapshot
scripts/dev.sh  runs the whole stack
```
