import math

import pytest

from app.search.bm25 import BM25Index, BM25Params

FIELDS = ("title", "description", "audience")

DOCS = {
    "a": {"title": ["beca", "musica"], "description": ["ajut", "per", "estudi", "musica"]},
    "b": {"title": ["llicen", "pesca"], "description": ["pesca", "recrea"]},
    "c": {"title": ["beca", "doctor"], "description": ["financ", "doctor", "doctor"]},
}


def test_idf_is_the_lucene_formula():
    idx = BM25Index(DOCS, FIELDS)
    assert idx.n == 3 and idx.doc_freq("beca") == 2 and idx.doc_freq("res") == 0
    assert idx.idf("beca") == pytest.approx(math.log(1 + (3 - 2 + 0.5) / (2 + 0.5)))
    assert idx.idf("pesca") > idx.idf("beca") > 0


def test_score_matches_the_formula_by_hand():
    idx = BM25Index(DOCS, FIELDS)
    p = BM25Params(k1=1.2, b=0.75, weights=(2.0, 1.0, 0.5))
    # Document "c": title 2 terms, description 3 terms, no audience → |D| = 2·2 + 1·3 = 7.
    lengths = {"a": 2 * 2 + 4, "b": 2 * 2 + 2, "c": 2 * 2 + 3}
    avgdl = sum(lengths.values()) / 3
    f = 2 * 1 + 1 * 2  # "doctor": once in the title (weight 2), twice in the description
    expected = idx.idf("doctor") * f * 2.2 / (f + 1.2 * (1 - 0.75 + 0.75 * lengths["c"] / avgdl))
    assert idx.score(["doctor"], p) == pytest.approx({"c": expected})


def test_field_weight_equals_repeating_the_field():
    weighted = BM25Index(DOCS, FIELDS).score(["beca", "musica"], BM25Params(weights=(2.0, 1.0, 0.0)))
    repeated_docs = {k: {"description": v["title"] * 2 + v["description"]} for k, v in DOCS.items()}
    repeated = BM25Index(repeated_docs, FIELDS).score(["beca", "musica"], BM25Params(weights=(0.0, 1.0, 0.0)))
    assert weighted == pytest.approx(repeated)


def test_contributions_allowed_and_repeated_terms():
    idx = BM25Index(DOCS, FIELDS)
    c = idx.contributions(["beca", "musica"])
    assert set(c) == {"a", "c"} and set(c["a"]) == {"beca", "musica"} and set(c["c"]) == {"beca"}
    assert idx.score(["beca"], allowed={"c"}).keys() == {"c"}
    assert idx.score(["beca", "beca"]) == idx.score(["beca"])
    assert idx.score(["inexistent"]) == {}
    assert idx.score(["musica"], BM25Params(weights=(0.0, 0.0, 1.0))) == {}  # no weight, no match


def test_weights_must_match_the_fields():
    idx = BM25Index(DOCS, FIELDS)
    with pytest.raises(ValueError):
        idx.score(["beca"], BM25Params(weights=(1.0, 1.0)))
    named = BM25Index({"k": {"label": ["telefo"], "aliases": ["mobil"]}}, ("label", "aliases"))
    assert named.score(["mobil"], BM25Params(weights=(2.0, 1.0))).keys() == {"k"}
