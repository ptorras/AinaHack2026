"""Hybrid retrieval over one corpus: BM25 and dense lists fused with reciprocal rank fusion.

    RRF(d) = Σ_lists 1 / (K + rank of d in that list)        K = 60, ranks from 1

RRF uses ranks only, so the BM25 scores (unbounded) and the cosines (0–1) need no calibration.
A document found by one list only still gets that list's share. The dense list is cut at
`dense_depth`, so its long tail of weak neighbours doesn't flood the results; the BM25 list
holds every document that shares a stem with the query.

Without vectors, or when the query embedding fails, the result is the BM25 ranking alone.
"""

from collections.abc import Callable
from dataclasses import dataclass, field

from pydantic import BaseModel

from app.search.bm25 import BM25Index, BM25Params
from app.search.embeddings import VectorStore, embed_query
from app.search.text import stems

RRF_K = 60


class Candidate(BaseModel):
    id: str
    score: float  # fused score
    signals: dict[str, float]  # bm25, bm25_rank, cosine, dense_rank: for debugging and evaluation


@dataclass
class Corpus:
    index: BM25Index
    params: BM25Params
    vectors: VectorStore | None = None
    instruction: str = ""  # query prefix for the embedding model
    terms: Callable[[str], list[str]] = field(default=stems)
    dense_depth: int = 50


def ranked(scores: dict[str, float]) -> list[str]:
    """Ids by score, best first; ties by id so the order is stable."""
    return sorted(scores, key=lambda i: (-scores[i], i))


def rrf(rankings: list[list[str]], k: int = RRF_K) -> dict[str, float]:
    """id → reciprocal rank fusion score of several rankings."""
    fused: dict[str, float] = {}
    for ranking in rankings:
        for rank, i in enumerate(ranking, start=1):
            fused[i] = fused.get(i, 0.0) + 1.0 / (k + rank)
    return fused


def search(
    corpus: Corpus,
    query: str,
    k: int | None = 20,
    allowed: set[str] | None = None,
    dense: bool = True,
) -> list[Candidate]:
    """Best `k` documents (all matches when None) for `query`, within `allowed` when given.
    `dense=False` forces BM25 only (evaluation)."""
    lexical = corpus.index.score(corpus.terms(query), corpus.params, allowed)
    cosines: dict[str, float] = {}
    if dense and corpus.vectors is not None and len(corpus.vectors):
        qv = embed_query(query, corpus.instruction)
        if qv is not None:
            cosines = corpus.vectors.top(qv, corpus.dense_depth, allowed)

    lex_order, dense_order = ranked(lexical), ranked(cosines)
    if not cosines:
        fused = lexical
    else:
        fused = rrf([lex_order, dense_order])
    lex_rank = {i: n for n, i in enumerate(lex_order, start=1)}
    dense_rank = {i: n for n, i in enumerate(dense_order, start=1)}

    out = []
    for i in ranked(fused)[:k]:
        signals: dict[str, float] = {}
        if i in lexical:
            signals |= {"bm25": round(lexical[i], 4), "bm25_rank": lex_rank[i]}
        if i in cosines:
            signals |= {"cosine": round(cosines[i], 4), "dense_rank": dense_rank[i]}
        out.append(Candidate(id=i, score=fused[i], signals=signals))
    return out
