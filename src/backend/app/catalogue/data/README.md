# Bundled catalogue

Loaded by `uv run python -m app.catalogue.ingest` into `DATA_DIR/catalogue.sqlite`, offline.

| File | Content |
| --- | --- |
| `tramits_ca.json` | The 2,416 Catalan procedures of the GenCat dataset `mpt8-vn6c`, grouped into procedure → modalities → steps → channels, with cleaned text (no HTML, no null-like values, sentence breaks restored, support notices moved to `avisos`). Built on 2026-12-11. About 40 MB, uncompressed so it can be read and diffed directly. |
| `series_ca.json` | `latest_edition`: for each older edition of a yearly call, the id of its latest edition. Search shows only the latest edition of a series. |

Both files are produced by the data pipeline of the `tramits-assistant` repository:

```bash
python scripts/pipeline.py refresh        # download the dataset, clean, build the graph
python scripts/export_backend_bundle.py --out <AinaHack2026>/src/backend/app/catalogue/data
```

Field mapping to `schemas.ProcedureDetail` is in `app/catalogue/ingest.py` (`to_detail`).
