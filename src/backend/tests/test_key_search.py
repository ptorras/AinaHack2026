"""Vault key search (#85) with a fake embedding API, and the eval set in BM25 mode (no API).
The hybrid eval against the real API is opt-in: RUN_API_TESTS=1."""

import os

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.schemas import ValueType, VaultKeyCreate, VaultKeyMerge, VaultKeyPatch
from app.search import embeddings
from app.vault import catalog, key_search
from app.vault.eval_keys import EASY, HARD, QUERIES, evaluate


def keys(results):
    return [c.key for c in results]


@pytest.fixture
def fake_api(monkeypatch):
    """Phone-like texts on one axis, everything else on another. Records each call."""
    calls: list[list[str]] = []

    def fake(texts, timeout=None):
        calls.append(texts)
        if any("FAIL" in t for t in texts):
            raise embeddings.EmbeddingError("down")
        rows = [[1.0, 0.0] if ("telèfon" in t.lower() or "trucar" in t.lower()) else [0.0, 1.0] for t in texts]
        return np.asarray(rows, dtype=np.float32)

    monkeypatch.setattr(embeddings, "model", lambda: "fake")
    monkeypatch.setattr(embeddings, "embed_texts", fake)
    embeddings.reset()
    key_search.reset()
    yield calls
    embeddings.reset()
    key_search.reset()


def test_bm25_finds_catalan_and_spanish_labels():
    assert keys(key_search.search_keys("DNI/NIE del solicitante", dense=False))[0] == "identitat.nif"
    first = key_search.search_keys("Fecha de nacimiento", dense=False)[0]
    assert first.key == "identitat.data_naixement" and first.exact  # a seed alias
    assert not key_search.search_keys("Data de naixement de l'interessat", dense=False)[0].exact


def test_value_type_filter():
    found = key_search.search_keys("Família nombrosa", value_types={ValueType.STRING}, dense=False)
    assert "familia.familia_nombrosa" not in keys(found)
    found = key_search.search_keys("Família nombrosa", value_types={ValueType.BOOLEAN}, dense=False)
    assert keys(found) == ["familia.familia_nombrosa"]


def test_index_follows_the_catalogue():
    catalog.define(VaultKeyCreate(namespace="vehicle", name="matricula", label="Matrícula del vehicle",
                                  aliases=["matrícula del vehículo"]))
    assert keys(key_search.search_keys("Matrícula del vehículo", dense=False))[0] == "vehicle.matricula"
    catalog.merge("vehicle.matricula", VaultKeyMerge(into="identitat.passaport"))
    assert "vehicle.matricula" not in keys(key_search.search_keys("matrícula", dense=False))


def test_dense_finds_what_bm25_misses(fake_api):
    assert "contacte.telefon" not in keys(key_search.search_keys("Com et podem trucar?", dense=False))
    found = key_search.search_keys("Com et podem trucar?")
    assert found[0].key == "contacte.telefon" and "cosine" in found[0].signals
    assert fake_api[-1][0].startswith("Instruct: ")  # the query carries the prefix


def test_key_vectors_are_cached_and_refreshed_on_change(fake_api):
    key_search.search_keys("telèfon")
    doc_batches = [c for c in fake_api if not c[0].startswith("Instruct: ")]
    assert len(doc_batches) == 1 and len(doc_batches[0]) == len(catalog.catalog())
    key_search.reset()  # a new process: vectors come from app.sqlite
    key_search.search_keys("mòbil")
    assert len([c for c in fake_api if not c[0].startswith("Instruct: ")]) == 1
    catalog.edit("contacte.telefon", VaultKeyPatch(description="Número de telèfon on localitzar la persona."))
    key_search.search_keys("telèfon fix")
    doc_batches = [c for c in fake_api if not c[0].startswith("Instruct: ")]
    assert len(doc_batches) == 2 and len(doc_batches[1]) == 1  # only the edited key


def test_api_failure_falls_back_to_bm25(fake_api):
    catalog.define(VaultKeyCreate(namespace="altres", name="prova", label="Prova FAIL"))
    found = key_search.search_keys("DNI")
    assert found[0].key == "identitat.nif" and "cosine" not in found[0].signals
    assert key_search.embed_catalog() == 0  # cooling down: nothing embedded


def test_http_search():
    with TestClient(app) as c:
        r = c.get("/api/vault/catalog/search", params={"q": "Código postal", "k": 3})
        assert r.status_code == 200
        body = r.json()
        assert body[0]["key"] == "adreca.codi_postal" and body[0]["exact"] and len(body) <= 3
        assert set(body[0]) >= {"label", "description", "value_type", "score"} and "value" not in body[0]
        r = c.get("/api/vault/catalog/search", params={"q": "nombrosa", "value_type": "string"})
        assert "familia.familia_nombrosa" not in [x["key"] for x in r.json()]


def test_eval_set_bm25():
    easy = evaluate(dense=False, queries=EASY)
    assert easy["top5"] >= 0.9 and easy["top1"] >= 0.85
    assert evaluate(dense=False, queries=HARD)["top5"] < easy["top5"]  # HARD needs the dense stage


@pytest.mark.skipif(not os.environ.get("RUN_API_TESTS"), reason="calls the embedding API; RUN_API_TESTS=1")
def test_eval_set_hybrid_against_the_api(monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "embedding_model", "qwen3-embedding")
    monkeypatch.setattr(get_settings(), "embedding_timeout", 60.0)
    embeddings.reset()
    res = evaluate(dense=True, queries=QUERIES)
    assert res["top5"] >= 0.9
