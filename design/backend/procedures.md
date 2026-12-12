# Backend: procedures catalog (`procedures.db`)

## Source

GenCat open data, *Tràmits de la Generalitat de Catalunya* (`mpt8-vn6c`):

- Rows: `https://analisi.transparenciacatalunya.cat/resource/mpt8-vn6c.json` (Socrata API, supports `$where`, `$select`, `$limit`, `$offset`)
- Column metadata: `https://analisi.transparenciacatalunya.cat/api/views/mpt8-vn6c.json`

The dataset is **denormalised**. Each row is one combination of *tràmit × language × modalitat × step (pas)*:

- About 32.5k rows, 2,412 distinct tràmits (`id`). Languages are mostly `ca` and `es`, with some `en`, `oc` and `fr`.
- A tràmit has 1..n **modalitats** (e.g. "Sol·licitar els ajuts", "Justificar l'ajut"). Modalitats have **no ID of their own**, only a title per language.
- A modalitat has 1..n **steps** (`pas_id` = 1, 2, 3…), each with deadlines, a notice, and per-channel info (internet, in person, phone, post…).
- Multi-valued fields are `|`-separated: `perfils`, `categories` (a path such as `Per temes|Indústria i energia|Indústria|…`), `urls`.

## Import

`scripts/import_gencat.py` downloads every row (paged), groups it, and rebuilds `procedures.db` from scratch. It is idempotent and safe to re-run.

1. Group rows by `id` to get a `Procedure`.
2. Within a procedure, give each modalitat a synthetic id (`ordinal` = order of first appearance in the `ca` rows). Then match the other languages to it through the set of `pas_id`s and their order.
3. Store translatable text per language (`ca` is the default, `es` the fallback).
4. Split `categories` into a path and upsert it into the category tree.

## Schema (first draft)

Translatable text lives in `*_i18n` tables keyed by `(…, lang)` so the main tables stay small.

```
procedure            id (GenCat id, PK), tipus, sector, ambit_competencial,
                     per_internet (bool), organism_id → organism
procedure_i18n       procedure_id, lang, title, what_is (que_es),
                     audience (a_qui_va_dirigit), urls
procedure_profile    procedure_id, profile           -- from `perfils`
procedure_category   procedure_id, category_id
category             id, parent_id, name, lang       -- tree built from `categories` paths
organism             id, name, url, department_id, department_name, ambit

modality             id, procedure_id, ordinal
modality_i18n        modality_id, lang, title, deadlines, fees,
                     documentation, requirements, other_info

step                 id, modality_id, pas_id
step_i18n            step_id, lang, title, description, notice
step_deadline        step_id, n (1..4), start, end, out_of_term (bool)
step_channel         step_id, kind (internet|presencial|telefonic|correu|...),
                     lang, description, notice, form_title, form_url, platform_code

form_schema          id, step_id (nullable), procedure_id, source, version, schema (JSON)
```

`form_schema` holds a form's field definitions. They are produced by the form adapters (`source` = `pdf_acroform | pdf_overlay | docx | web | manual`) from the URLs in `step_channel` (`form_url`, platform URL and code). See [forms.md](forms.md). Each field of `schema` should carry a `vault_key` hint so autofill can match it against the vault (see [vault.md](vault.md)).

## Search and browsing

- **Tree**: `category` gives the Workspace tree view.
- **Filters**: `tipus`, `sector`, `profile`, `per_internet`, organism.
- **Text search**: hybrid search (D12): **BM25** computed in Python (`catalogue/bm25.py`) over stemmed title, description and audience, with filters in SQLite (#5), plus API embeddings fused with RRF (#6). The pipeline is shared with the vault key catalogue: see [search.md](search.md).

## API (first draft)

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/procedures` | List and filter: `q`, `category`, `tipus`, `profile`, `lang`, pagination |
| GET | `/procedures/{id}` | Full detail: modalities, steps, channels, deadlines |
| GET | `/categories` | Category tree |
| GET | `/procedures/{id}/forms` | Available form schemas for a procedure |

## Agent / MCP tools (catalog side)

- `search_procedures(query, filters)`: returns ids, titles and a short summary.
- `get_procedure(id)`: returns the detail the agent needs to explain the steps.
- `list_categories(parent_id?)`

All catalog data is public, so these tools return content directly.
