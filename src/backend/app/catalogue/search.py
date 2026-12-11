"""Hybrid procedure search (D12): SQLite FTS5 (BM25) + local multilingual embeddings, fused with
reciprocal rank fusion. Embeddings are optional (`uv sync --extra search`); without them search
falls back to BM25 only, so nothing else depends on the heavy model being installed."""

from pydantic import BaseModel

from app.schemas import ProcedureSummary


class SearchFilters(BaseModel):
    category: list[str] | None = None  # category path prefix
    profile: str | None = None
    online: bool | None = None
    organism: str | None = None


def build_index() -> None:
    """(Re)build the FTS5 table over title, summary, description and audience, and the
    embedding matrix (stored as a .npy file under DATA_DIR)."""
    raise NotImplementedError


def search(query: str | None, filters: SearchFilters, limit: int = 20) -> list[ProcedureSummary]:
    """Empty query → filtered listing ordered by title. Otherwise hybrid ranking."""
    raise NotImplementedError
