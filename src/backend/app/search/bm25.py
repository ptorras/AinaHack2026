"""Okapi BM25, in plain Python so the scoring can be read and tuned.

For a query with terms q and a document D:

    score(D) = Σ_q  IDF(q) · f(q,D) · (k1 + 1) / ( f(q,D) + k1 · (1 − b + b · |D| / avgdl) )

    IDF(q)  = ln(1 + (N − n(q) + 0.5) / (n(q) + 0.5))    N documents, n(q) of them contain q
    f(q,D)  = Σ_fields weight(field) · occurrences of q in that field of D
    |D|     = Σ_fields weight(field) · number of terms in that field of D
    avgdl   = average |D| over the index

With the weighted f and |D|, a field of weight 2 counts as if its text appeared twice. The IDF
is the Lucene variant: always positive, so a term present in most documents still adds a little.
Weights, k1 and b are applied at query time; changing them needs no rebuild.

Terms are produced by text.stems() for both documents and queries. The field names are given by
the caller (procedures: title, description, audience; vault keys: label, description, aliases),
and BM25Params.weights lists one weight per field, in the same order.
"""

import math
from collections import Counter, defaultdict
from dataclasses import dataclass


@dataclass(frozen=True)
class BM25Params:
    k1: float = 1.2  # term-frequency saturation
    b: float = 0.75  # document-length normalisation (0 = none, 1 = full)
    weights: tuple[float, ...] | None = None  # one per field of the index, in its order; None = all 1


class BM25Index:
    def __init__(self, docs: dict[str, dict[str, list[str]]], fields: tuple[str, ...]):
        """docs: document id → field name (one of `fields`) → list of terms."""
        self.fields = fields
        self.n = len(docs)
        self.lengths: dict[str, tuple[int, ...]] = {}  # terms per field
        self.postings: dict[str, list[tuple[str, tuple[int, ...]]]] = defaultdict(list)
        for doc_id, doc in docs.items():
            counts = [Counter(doc.get(f) or []) for f in fields]
            self.lengths[doc_id] = tuple(sum(c.values()) for c in counts)
            for term in set().union(*counts):
                self.postings[term].append((doc_id, tuple(c[term] for c in counts)))
        self.avg_lengths = tuple(
            sum(lengths[i] for lengths in self.lengths.values()) / max(self.n, 1)
            for i in range(len(fields))
        )

    def doc_freq(self, term: str) -> int:
        """n(q): number of documents that contain the term in any field."""
        return len(self.postings.get(term, ()))

    def idf(self, term: str) -> float:
        n = self.doc_freq(term)
        return math.log(1 + (self.n - n + 0.5) / (n + 0.5))

    def contributions(
        self,
        terms: list[str],
        params: BM25Params = BM25Params(),
        allowed: set[str] | None = None,
    ) -> dict[str, dict[str, float]]:
        """document id → {term: its part of the score}, for documents with at least one term
        (restricted to `allowed` when given). Repeated query terms count once."""
        w = params.weights or (1.0,) * len(self.fields)
        if len(w) != len(self.fields):
            raise ValueError(f"{len(w)} weights for {len(self.fields)} fields {self.fields}")
        avgdl = sum(wi * a for wi, a in zip(w, self.avg_lengths, strict=True)) or 1.0
        out: dict[str, dict[str, float]] = defaultdict(dict)
        for term in dict.fromkeys(terms):
            idf = self.idf(term)
            for doc_id, tfs in self.postings.get(term, ()):
                if allowed is not None and doc_id not in allowed:
                    continue
                f = sum(wi * tf for wi, tf in zip(w, tfs, strict=True))
                if f <= 0:
                    continue
                dl = sum(wi * n for wi, n in zip(w, self.lengths[doc_id], strict=True))
                norm = params.k1 * (1 - params.b + params.b * dl / avgdl)
                out[doc_id][term] = idf * f * (params.k1 + 1) / (f + norm)
        return out

    def score(
        self,
        terms: list[str],
        params: BM25Params = BM25Params(),
        allowed: set[str] | None = None,
    ) -> dict[str, float]:
        """document id → BM25 score."""
        return {d: sum(c.values()) for d, c in self.contributions(terms, params, allowed).items()}
