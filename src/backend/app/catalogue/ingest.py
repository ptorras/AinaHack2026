"""Download the GenCat procedures dataset and load it into the catalogue DB.

Run: `uv run python -m app.catalogue.ingest` (from src/backend).

Dataset facts (checked 2026-12-11):
- Socrata endpoint, ~32.5k rows; ~15.4k with `idioma == 'ca'`, ~2,400 distinct `id`.
- One row per (procedure, modality, step): group by `id`, then `modalitat_titol`, then `pas_id`.
- `categories` and `perfils` are '|'-separated; `categories` is a path like
  'Per temes|Treball|Societats laborals'.
- URL columns come as {"url": "..."} objects.
- Downloadable forms: `canal_presencial_formulari_2` (mostly PDFs, ~527 ca rows).
"""

from collections.abc import Iterable, Iterator
from typing import Any

from app.schemas import ProcedureDetail

PAGE_SIZE = 50_000
LANGUAGE = "ca"


def fetch_rows(dataset_url: str, language: str = LANGUAGE) -> Iterator[dict[str, Any]]:
    """Page through the Socrata API (`$limit`/`$offset`/`$where=idioma='ca'`) and yield raw rows.
    Cache the raw download under DATA_DIR so re-ingesting works offline."""
    raise NotImplementedError


def group_rows(rows: Iterable[dict[str, Any]]) -> list[ProcedureDetail]:
    """Group raw rows into procedures → modalities → steps, mapping columns to schema fields.
    Deduplicate channels; parse the four `pas_terminiN_*` deadline pairs; split category paths."""
    raise NotImplementedError


def load(procedures: list[ProcedureDetail]) -> None:
    """Replace the catalogue tables and rebuild the search indexes (see search.build_index)."""
    raise NotImplementedError


def main() -> None:
    from app.config import get_settings
    from app.db import init_db

    init_db()
    rows = fetch_rows(get_settings().gencat_dataset_url)
    load(group_rows(rows))


if __name__ == "__main__":
    main()
