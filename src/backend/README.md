# Backend

FastAPI app: procedure catalogue, encrypted vault, cases, form filling, agents. Design and
contracts: [design/architecture.md](../../design/architecture.md).

```bash
cp .env.example .env          # add LLM_API_KEY
uv sync --inexact --extra pii --extra office   # what `make setup` runs
```

Optional extras: `pii` is the local anonymiser model that reads documents into the vault
(transformers + torch; without it, reading a document's text is refused unless `PII_MODEL=` is
empty), `office` fills Word and Excel forms. `--inexact` keeps extras already installed: a plain
`uv sync` removes them.

```bash
uv run python -m app.catalogue.ingest   # load the bundled GenCat catalogue (app/catalogue/data)
uv run python -m app.catalogue.embed    # optional: embed the procedures for hybrid search (~5 min)
uv run python -m app.catalogue.eval_search   # search quality (R@5, R@10, MRR); --compare: BM25 vs hybrid
uv run python -m app.agents.eval_finder      # procedure finder vs BM25 top 3 (calls the model API)
uv run uvicorn app.main:app --reload    # http://localhost:8000/docs
uv run pytest
```

Unimplemented endpoints return HTTP 501, so the frontend can be developed against the real
API from day one.

| Package | Owns | Area label |
| --- | --- | --- |
| `app/catalogue` | GenCat ingest, procedure search, flows | `area:workspace` |
| `app/search` | shared hybrid search: BM25, API embeddings, RRF, rerank | `area:backend` |
| `app/vault` | crypto, entries, key catalogue, consent, audit | `area:vault` |
| `app/cases` | procedure instances and step status | `area:workspace` |
| `app/forms` | inspect and fill PDF/DOCX/XLSX | `area:backend` |
| `app/agents` | LLM client, tools, chat, mapping, flow extraction, redaction | `area:chat` |
| `app/api` | HTTP routers only | `area:backend` |

Rule: agent code may import only metadata functions from `app.vault.service`
(`list_keys`, `taxonomy`, and the reads in `app.vault.catalog`). Anything that returns a value is for the UI, forms and extension.
