"""Procedure search (D12, BM25 part): BM25 computed in Python (bm25.py), with filters in SQLite.

Index: for each procedure, the prefix-6 stems (see text.py) of its title, description and
audience. The summary is the first line of the description, so it is not indexed again. The
index is built in memory from the procedures table on first use (about 1 s) and rebuilt when the
table changes (new ingest).

Ranking: Okapi BM25 with k1 1.2, b 0.75 and field weights title 2, description 1, audience 0.5
(see PARAMS and bm25.py for the formula). A query matches a procedure that shares at least one
stem with it. Quality on the seed queries: `python -m app.catalogue.eval_search`.

Filters: tipus, profile, online and organism are applied in SQL before scoring; category path
prefix is applied in Python. Editions of the same yearly call count once and are shown as their
latest edition. An empty query (or one made only of stop words) lists the filtered procedures by
title.

Embeddings and reciprocal rank fusion (issue #6) are not part of this module yet.
"""

import json
import threading
from dataclasses import dataclass

from pydantic import BaseModel
from sqlalchemy import text

from app.schemas import ProcedureSummary
from app.search.bm25 import BM25Index, BM25Params
from app.search.text import stems

FIELDS = ("title", "description", "audience")
PARAMS = BM25Params(k1=1.2, b=0.75, weights=(2.0, 1.0, 0.5))  # weights in FIELDS order

# The `tipus` values of the GenCat catalogue (closed list, 2,416 procedures on 2026-12-11).
PROCEDURE_TYPES = (
    "Ajuts, beques i subvencions",
    "Permisos i llicències",
    "Declaracions i comunicacions",
    "Registres",
    "Carnets i certificats",
    "Processos selectius i de capacitació",
    "Atenció i orientació",
    "Proves d'accés, preinscripcions i matrícules",
    "Denúncies i reclamacions",
    "Premis i concursos",
    "Pagaments",
    "Tributs",
    "Cursos, formació i programes",
    "Sancions i multes",
    "Borses de treball",
    "Préstecs",
)

SUMMARY_COLS = "p.id, p.title, p.summary, p.categories, p.profiles, p.online, p.organism"


class SearchFilters(BaseModel):
    category: list[str] | None = None  # category path prefix, e.g. ["Educació", "Beques"]
    profile: str | None = None  # exact profile, e.g. "Ciutadania"
    online: bool | None = None
    organism: str | None = None  # case-insensitive substring of the responsible body
    tipus: str | None = None  # exact procedure type, one of PROCEDURE_TYPES


@dataclass
class _Catalogue:
    signature: tuple
    index: BM25Index
    latest: dict[str, str]  # id → id of the latest edition of its series (itself if none)
    categories: dict[str, list[list[str]]]


_cache: _Catalogue | None = None
_lock = threading.Lock()


def _engine():
    from app.db import catalogue_engine

    return catalogue_engine


def _signature(conn) -> tuple | None:
    """Cheap fingerprint of the procedures table; None when there is nothing to search."""
    names = {r[0] for r in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))}
    if "procedures" not in names:
        return None
    row = conn.execute(text(
        "SELECT count(*), total(length(title)), total(length(summary)), max(id) FROM procedures"
    )).one()
    return tuple(row) if row[0] else None


def _build(conn, signature: tuple) -> _Catalogue:
    rows = conn.execute(text(
        "SELECT id, title, detail, categories, latest_edition FROM procedures"
    )).mappings().all()
    docs, latest, categories = {}, {}, {}
    for r in rows:
        detail = json.loads(r["detail"]) if isinstance(r["detail"], str) else (r["detail"] or {})
        docs[r["id"]] = {
            "title": stems(r["title"]),
            "description": stems(detail.get("description", "")),
            "audience": stems(detail.get("audience", "")),
        }
        latest[r["id"]] = r["latest_edition"] or r["id"]
        categories[r["id"]] = json.loads(r["categories"]) if isinstance(r["categories"], str) else r["categories"]
    return _Catalogue(signature, BM25Index(docs, FIELDS), latest, categories)


def build_index() -> None:
    """(Re)build the in-memory BM25 index from the procedures table."""
    global _cache
    with _lock, _engine().connect() as conn:
        sig = _signature(conn)
        _cache = _build(conn, sig) if sig else None


def _catalogue() -> _Catalogue | None:
    """The current index, rebuilt if the procedures table changed since it was built."""
    global _cache
    with _lock, _engine().connect() as conn:
        sig = _signature(conn)
        if sig is None:
            _cache = None
        elif _cache is None or _cache.signature != sig:
            _cache = _build(conn, sig)
        return _cache


def _filter_sql(filters: SearchFilters) -> tuple[str, dict]:
    clauses, params = [], {}
    if filters.tipus:
        clauses.append("p.tipus = :tipus")
        params["tipus"] = filters.tipus
    if filters.profile:
        clauses.append("EXISTS (SELECT 1 FROM json_each(p.profiles) WHERE value = :profile)")
        params["profile"] = filters.profile
    if filters.online is not None:
        clauses.append("p.online = :online")
        params["online"] = 1 if filters.online else 0
    if filters.organism:
        clauses.append("p.organism LIKE '%' || :organism || '%'")
        params["organism"] = filters.organism
    return "".join(f" AND {c}" for c in clauses), params


def _in_category(categories: list[list[str]], prefix: list[str] | None) -> bool:
    if not prefix:
        return True
    return any(path[: len(prefix)] == prefix for path in categories)


def _summaries(conn, ids: list[str], scores: dict[str, float]) -> list[ProcedureSummary]:
    if not ids:
        return []
    marks = ", ".join(f":i{n}" for n in range(len(ids)))
    rows = conn.execute(
        text(f"SELECT {SUMMARY_COLS} FROM procedures p WHERE p.id IN ({marks})"),
        {f"i{n}": i for n, i in enumerate(ids)},
    ).mappings().all()
    by_id = {r["id"]: r for r in rows}
    return [
        ProcedureSummary(
            id=i,
            title=by_id[i]["title"],
            summary=by_id[i]["summary"],
            categories=json.loads(by_id[i]["categories"]),
            profiles=json.loads(by_id[i]["profiles"]),
            online=bool(by_id[i]["online"]),
            organism=by_id[i]["organism"],
            score=round(scores[i], 3) if i in scores else None,
        )
        for i in ids
        if i in by_id
    ]


def search(query: str | None, filters: SearchFilters, limit: int = 20) -> list[ProcedureSummary]:
    """Empty query → filtered listing ordered by title. Otherwise BM25 ranking."""
    cat = _catalogue()
    if cat is None:
        return []
    where, params = _filter_sql(filters)
    terms = stems(query or "")

    with _engine().connect() as conn:
        if not terms:
            ordered = [r[0] for r in conn.execute(
                text(f"SELECT p.id FROM procedures p WHERE 1 = 1{where} ORDER BY p.title"), params
            )]
            scores: dict[str, float] = {}
            allowed = set(ordered)
        else:
            allowed = None
            if where:
                allowed = {r[0] for r in conn.execute(
                    text(f"SELECT p.id FROM procedures p WHERE 1 = 1{where}"), params
                )}
            scores = cat.index.score(terms, PARAMS, allowed)
            ordered = sorted(scores, key=lambda i: (-scores[i], i))

        def passes(i: str) -> bool:
            return (allowed is None or i in allowed) and _in_category(cat.categories[i], filters.category)

        shown, seen = [], set()
        for i in ordered:
            if not passes(i):
                continue
            key = cat.latest.get(i, i)
            if key in seen:
                continue
            seen.add(key)
            # Show the latest edition when it also passes the filters, with the best score of the
            # series (that of `i`, the first edition reached in score order).
            display = key if key != i and passes(key) else i
            if terms:
                scores[display] = scores[i]
            shown.append(display)
            if len(shown) == limit:
                break
        return _summaries(conn, shown, scores)
