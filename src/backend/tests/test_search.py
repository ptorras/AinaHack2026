"""BM25 search over the bundled catalogue (loaded once for the module, about 2 s)."""

import json
import time

import pytest
from fastapi.testclient import TestClient

from app.agents.tools import call
from app.catalogue import search
from app.catalogue.ingest import BUNDLE_DIR, load_bundle
from app.catalogue.search import PROCEDURE_TYPES, SearchFilters
from app.main import app

# Queries in the user's words and the procedures that answer them (checked on the official pages).
SEED = [
    ("Ha mort el meu pare, què he de fer?", ["9027", "9029", "9213", "11368", "11334"]),
    ("Subvenció per organitzar un festival", ["23547", "20198", "24354", "20147"]),
    ("Beques per a músics o dansaires", ["23878"]),
    ("Beques literàries o de traducció", ["24149", "23774", "23324"]),
    ("Finançament per fer el doctorat", ["6039", "11121", "6289", "23990", "24486"]),
    ("Preinscripció escolar", ["20483", "20471", "22801"]),
    ("Preinscripció universitària o FP", ["9444", "9420", "9418"]),
    ("Escoles oficials d'idiomes", ["8054"]),
]
LATEST = json.loads((BUNDLE_DIR / "series_ca.json").read_text(encoding="utf-8"))["latest_edition"]


@pytest.fixture(scope="module", autouse=True)
def catalogue():
    assert load_bundle() > 2000


def ids(results):
    return [r.id for r in results]


def test_query_is_fast_and_relevant():
    search.search("beca", SearchFilters(), 20)  # warm up
    t = time.perf_counter()
    results = search.search("beca", SearchFilters(), 20)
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
    titles = [r.title for r in results]
    assert results and titles == sorted(titles) and all(r.score is None for r in results)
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


def test_seed_queries_recall():
    key = lambda i: LATEST.get(i, i)
    r10 = 0.0
    for query, expected in SEED:
        top = [key(i) for i in ids(search.search(query, SearchFilters(), 10))]
        r10 += sum(key(e) in top for e in expected) / len(expected)
    assert r10 / len(SEED) >= 0.75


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
