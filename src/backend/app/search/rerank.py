"""Optional second stage: a cross-encoder reranker served by the API (`rerank`, Cohere-style
`POST /rerank`). Used for procedures only, and only when RERANK_MODEL is set (design/backend/search.md).
"""

import logging

from app.config import get_settings

log = logging.getLogger(__name__)


def rerank(query: str, documents: list[str], model: str, timeout: float | None = None) -> list[float] | None:
    """Relevance (0–1) of each document to the query, in the input order; None if the call fails."""
    from app.agents.llm import client

    if not documents:
        return []
    try:
        opts = client().with_options(max_retries=0, timeout=timeout or get_settings().embedding_timeout)
        resp = opts.post("/rerank", body={"model": model, "query": query, "documents": documents},
                         cast_to=object)
        scores = [0.0] * len(documents)
        for r in resp["results"]:
            scores[r["index"]] = float(r["relevance_score"])
        return scores
    except Exception as e:  # noqa: BLE001 (any failure means: keep the fused order)
        log.warning("Rerank failed, keeping the fused order: %s", e)
        return None
