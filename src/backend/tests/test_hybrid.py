"""Shared hybrid search (app/search): RRF, vector store and the BM25-only fallback, with a fake
embedding API."""

import numpy as np
import pytest

from app.search import core, embeddings
from app.search.bm25 import BM25Index, BM25Params
from app.search.embeddings import VectorStore, text_hash
from app.search.text import stems

FIELDS = ("title",)
TITLES = {
    "lloguer": "Ajuts per al pagament del lloguer",
    "beca": "Beques per a estudis universitaris",
    "pesca": "Llicència de pesca recreativa",
}
# Fake 3-d embedding space: one axis per document.
AXES = {"lloguer": [1, 0, 0], "beca": [0, 1, 0], "pesca": [0, 0, 1]}


def unit(v):
    v = np.asarray(v, dtype=np.float32)
    return v / np.linalg.norm(v)


def store() -> VectorStore:
    s = VectorStore.empty("fake")
    s.add(list(AXES), [text_hash(TITLES[i]) for i in AXES], np.stack([unit(v) for v in AXES.values()]))
    return s


def corpus(vectors=None) -> core.Corpus:
    docs = {i: {"title": stems(t)} for i, t in TITLES.items()}
    return core.Corpus(BM25Index(docs, FIELDS), BM25Params(), vectors, instruction="fake")


@pytest.fixture
def fake_api(monkeypatch):
    """Queries about rent point to the rent axis, whatever their words."""
    calls = []

    def fake_embed_texts(texts, timeout=None):
        calls.append(texts)
        if "fail" in texts[0]:
            raise embeddings.EmbeddingError("down")
        return np.stack([unit([1, 0.2, 0]) if "casa" in t else unit([0.1, 0.1, 1]) for t in texts])

    monkeypatch.setattr(embeddings, "model", lambda: "fake")
    monkeypatch.setattr(embeddings, "embed_texts", fake_embed_texts)
    embeddings.reset()
    yield calls
    embeddings.reset()


def test_rrf_sums_reciprocal_ranks():
    fused = core.rrf([["a", "b"], ["b", "c"]], k=60)
    assert fused["b"] == pytest.approx(1 / 62 + 1 / 61)
    assert fused["a"] == pytest.approx(1 / 61) and fused["c"] == pytest.approx(1 / 62)
    assert core.ranked(fused) == ["b", "a", "c"]


def test_without_vectors_it_is_bm25():
    res = core.search(corpus(), "beques universitat")
    assert [c.id for c in res] == ["beca"] and set(res[0].signals) == {"bm25", "bm25_rank"}


def test_dense_finds_what_bm25_misses(fake_api):
    res = core.search(corpus(store()), "no puc pagar la casa")
    assert res[0].id == "lloguer" and "cosine" in res[0].signals
    assert fake_api[0][0].startswith("Instruct: fake\nQuery: ")  # the query carries the prefix


def test_both_lists_agreeing_rank_first(fake_api):
    res = core.search(corpus(store()), "pesca")
    assert res[0].id == "pesca" and {"bm25", "cosine"} <= set(res[0].signals)


def test_allowed_restricts_both_lists(fake_api):
    res = core.search(corpus(store()), "casa", allowed={"beca"})
    assert [c.id for c in res] == ["beca"]


def test_api_failure_falls_back_and_cools_down(fake_api):
    res = core.search(corpus(store()), "fail beques")
    assert [c.id for c in res] == ["beca"]
    core.search(corpus(store()), "casa")  # within the cooldown: no call
    assert len(fake_api) == 1


def test_query_vectors_are_cached(fake_api):
    core.search(corpus(store()), "casa")
    core.search(corpus(store()), "casa")
    assert len(fake_api) == 1


def test_store_round_trip_and_staleness(tmp_path):
    s = store()
    s.save(tmp_path / "v.npz")
    loaded = VectorStore.load(tmp_path / "v.npz")
    assert loaded.ids == s.ids and loaded.matrix.dtype == np.float16 and loaded.model == "fake"
    changed = {i: text_hash(t) for i, t in TITLES.items()} | {"beca": text_hash("other")}
    assert loaded.current(changed).ids == ["lloguer", "pesca"]
    loaded.add(["beca"], [text_hash("other")], unit([0, 1, 0])[None, :])
    assert loaded.current(changed).ids == ["lloguer", "pesca", "beca"]
    assert VectorStore.load(tmp_path / "missing.npz") is None


def test_dense_depth_cuts_the_tail(fake_api):
    c = corpus(store())
    c.dense_depth = 1
    res = core.search(c, "casa")
    assert [r.id for r in res if "cosine" in r.signals] == ["lloguer"]
