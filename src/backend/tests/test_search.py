"""BM25 search over the bundled catalogue (loaded once for the module, about 2 s)."""

import json
import time

import pytest
from fastapi.testclient import TestClient

from app.agents.tools import call
from app.catalogue import search
from app.catalogue.eval_search import evaluate
from app.catalogue.ingest import BUNDLE_DIR, load_bundle
from app.catalogue.search import PROCEDURE_TYPES, SearchFilters
from app.main import app
from app.search.bm25 import BM25Params

LATEST = json.loads((BUNDLE_DIR / "series_ca.json").read_text(encoding="utf-8"))["latest_edition"]


@pytest.fixture(scope="module", autouse=True)
def catalogue():
    assert load_bundle() > 2000


def ids(results):
    return [r.id for r in results]


def test_query_is_fast_and_relevant():
    search.search("beca", SearchFilters(), 20)  # warm up
    t = time.perf_counter()
    results = search.search("beca", SearchFilters(), 20, term_order=False)  # relevance order
    assert (time.perf_counter() - t) < 0.2
    assert results and all(r.score is not None for r in results)
    assert sum("beca" in r.title.lower() or "beques" in r.title.lower() for r in results[:5]) >= 4
    assert [r.score for r in results] == sorted((r.score for r in results), reverse=True)


def test_filters_restrict_the_results():
    from app.catalogue.models import Procedure
    from app.db import CatalogueSession

    with CatalogueSession() as db:
        tipus = {p.id: p.tipus for p in db.query(Procedure)}
    grants = search.search("festival", SearchFilters(tipus="Ajuts, beques i subvencions"), 20)
    assert grants and all(tipus[r.id] == "Ajuts, beques i subvencions" for r in grants)

    students = search.search("beca", SearchFilters(profile="Estudiants"), 20)
    assert students and all("Estudiants" in r.profiles for r in students)

    online = search.search("llicència", SearchFilters(online=False), 20)
    assert online and not any(r.online for r in online)

    uni = search.search("ajuts", SearchFilters(category=["Universitats"]), 20)
    assert uni and all(any(p[0] == "Universitats" for p in r.categories) for r in uni)

    assert search.search("beca", SearchFilters(tipus="Tipus inexistent"), 20) == []


def test_empty_query_lists_by_title():
    results = search.search("", SearchFilters(profile="Estudiants"), 50)
    keys = [(r.term_rank(), r.title) for r in results]  # open ones first (#139), then by title
    assert results and keys == sorted(keys) and all(r.score is None for r in results)
    assert search.search("de la i", SearchFilters(), 5)  # stop words only: listing


def test_yearly_editions_appear_once_as_the_latest():
    older, latest = next(iter(LATEST.items()))
    from app.catalogue.models import Procedure
    from app.db import CatalogueSession

    with CatalogueSession() as db:
        title = db.get(Procedure, older).title
    results = ids(search.search(title, SearchFilters(), 20))
    assert latest in results and older not in results
    all_ids = ids(search.search("subvencions", SearchFilters(), 200))
    assert not set(LATEST) & set(all_ids)


def test_seed_queries_quality():
    res = evaluate()
    assert res["R@10"] >= 0.75 and res["R@5"] >= 0.65 and res["MRR"] >= 0.7
    saved = search.PARAMS
    assert evaluate(BM25Params(weights=(3.0, 1.0, 0.0)))["R@10"] >= 0.75  # override, then restored
    assert search.PARAMS == saved


def test_index_follows_a_new_ingest():
    from app.catalogue.ingest import load, read_bundle, to_detail

    records, _ = read_bundle()
    one = next(r for r in records if r["id"] == "9444")
    load([to_detail(one)], {"9444": {"tipus": one["tipus"], "latest_edition": ""}})
    try:
        assert ids(search.search("preinscripció", SearchFilters(), 5)) == ["9444"]
    finally:
        load_bundle()
    assert len(search.search("preinscripció", SearchFilters(), 20)) > 1


def test_agent_tool_uses_tipus_profile_and_limit():
    result = call(
        "search_procedures",
        {"query": "beca", "tipus": "Ajuts, beques i subvencions", "profile": "Estudiants", "limit": 3},
    )
    data = json.loads(result.content)
    assert isinstance(data, list) and 1 <= len(data) <= 3
    assert all("Estudiants" in r["profiles"] for r in data)
    bad = json.loads(call("search_procedures", {"query": "beca", "tipus": "Beques"}).content)
    assert "error" in bad
    assert "Ajuts, beques i subvencions" in PROCEDURE_TYPES


def test_http_endpoint_accepts_tipus():
    with TestClient(app) as client:
        r = client.get("/api/procedures", params={"q": "beca", "tipus": "Ajuts, beques i subvencions",
                                                   "limit": 5})
    assert r.status_code == 200 and 1 <= len(r.json()) <= 5


@pytest.fixture
def fake_vectors(monkeypatch):
    """Vectors for three procedures on separate axes; queries about elderly care point to 8821."""
    import numpy as np

    from app.search import embeddings
    from app.search.embeddings import VectorStore, text_hash

    with search._engine().connect() as conn:
        texts = search.procedure_texts(conn)
    store = VectorStore.empty("fake")
    axes = {"8821": [1, 0, 0], "8624": [0, 1, 0], "3587": [0, 0, 1]}
    store.add(list(axes), [text_hash(texts[i]) for i in axes], np.eye(3, dtype=np.float32))
    store.add(["9444"], ["stale-hash"], np.ones((1, 3), dtype=np.float32) / np.sqrt(3))
    store.save(search.vectors_path())

    def fake_embed(texts, timeout=None):
        return np.asarray([[1, 0, 0] if "mare" in t else [0, 0, 1] for t in texts], dtype=np.float32)

    monkeypatch.setattr(embeddings, "model", lambda: "fake")
    monkeypatch.setattr(embeddings, "embed_texts", fake_embed)
    embeddings.reset()
    yield
    search.vectors_path().unlink()
    embeddings.reset()


def test_dense_vectors_join_the_ranking(fake_vectors):
    query = "La meva mare gran ja no es pot valer per si mateixa"
    assert "8821" not in ids(search.search(query, SearchFilters(), 10, dense=False))
    hybrid = search.search(query, SearchFilters(), 10)
    assert "8821" in ids(hybrid)[:3]
    assert search._catalogue().corpus.vectors.ids == ["8821", "8624", "3587"]  # stale 9444 left out


def test_rerank_reorders_the_head(fake_vectors, monkeypatch):
    def fake_rerank(query, documents, model, timeout=None):
        return [1.0 if "pesca recreativa de superfície" in d.lower() else 0.0 for d in documents]

    monkeypatch.setattr(search, "rerank", fake_rerank)
    results = search.search("llicència de pesca", SearchFilters(), 10, rerank_model="fake")
    assert results[0].id == "3587" and results[0].score == 1.0
    monkeypatch.setattr(search, "rerank", lambda *a, **k: None)  # reranker down: fused order
    assert search.search("llicència de pesca", SearchFilters(), 10, rerank_model="fake")[0].score < 1


def test_eval_sets_name_current_procedures():
    from app.catalogue.eval_search import NATURAL, SEED, _latest_editions

    latest = _latest_editions()
    for _, expected in SEED + NATURAL:
        assert all(e in latest for e in expected)
    assert all(latest[e] == e for _, expected in NATURAL for e in expected)
