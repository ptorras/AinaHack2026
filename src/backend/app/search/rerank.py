"""Optional second stage: a cross-encoder reranker served by the API (`rerank`, Cohere-style
`POST /rerank`). Used for procedures only, and only when RERANK_MODEL is set (design/backend/search.md).
"""

import logging
import time

from app.config import get_settings

log = logging.getLogger(__name__)

COOLDOWN_S = 60.0  # after a failure, skip the reranker for this long
_down_until = 0.0


def rerank(query: str, documents: list[str], model: str, timeout: float | None = None) -> list[float] | None:
    """Relevance (0–1) of each document to the query, in the input order; None if the call fails."""
    from app.agents.llm import client

    global _down_until
    if not documents:
        return []
    if time.monotonic() < _down_until:
        return None
    try:
        opts = client().with_options(max_retries=0, timeout=timeout or get_settings().embedding_timeout)
        resp = opts.post("/rerank", body={"model": model, "query": query, "documents": documents},
                         cast_to=object)
        scores = [0.0] * len(documents)
        for r in resp["results"]:
            scores[r["index"]] = float(r["relevance_score"])
        return scores
    except Exception as e:  # noqa: BLE001 (any failure means: keep the fused order)
        _down_until = time.monotonic() + COOLDOWN_S
        log.warning("Rerank failed, fused order for %ss: %s", COOLDOWN_S, e)
        return None


def reset() -> None:
    """Forget the cooldown (tests)."""
    global _down_until
    _down_until = 0.0
