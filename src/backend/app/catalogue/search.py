"""Procedure search (D12, BM25 part): SQLite FTS5 over stemmed text, with filters.

Index: one FTS5 row per procedure with the prefix-6 stems (see text.py) of its title, description
and audience. The summary is the first line of the description, so it is not indexed again.
Ranking: FTS5 `bm25()` with column weights title 2, description 1, audience 0.5. On the 8 seed
queries of tests/test_search.py this gives R@5 0.72, R@10 0.80 and MRR 0.79 (title 3 or 4 keeps
R@10 at 0.80 but lowers R@5 to 0.66 and 0.57). A query matches a procedure that shares at least
one stem with it (terms are OR-ed).

Results: editions of the same yearly call count once and are shown as their latest edition.
An empty query (or one made only of stop words) lists the filtered procedures by title.

Embeddings and reciprocal rank fusion (issue #6) are not part of this module yet.
"""

from pydantic import BaseModel
from sqlalchemy import text

from app.catalogue.text import stems
from app.schemas import ProcedureSummary

FTS_TABLE = "procedure_fts"
# bm25() weights, in column order: id (unindexed), title, description, audience.
WEIGHTS = (0.0, 2.0, 1.0, 0.5)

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


class SearchFilters(BaseModel):
    category: list[str] | None = None  # category path prefix, e.g. ["Educació", "Beques"]
    profile: str | None = None  # exact profile, e.g. "Ciutadania"
    online: bool | None = None
    organism: str | None = None  # case-insensitive substring of the responsible body
    tipus: str | None = None  # exact procedure type, one of PROCEDURE_TYPES


def _engine():
    from app.db import catalogue_engine

    return catalogue_engine


def build_index() -> None:
    """(Re)build the FTS5 table from the procedures table."""
    from app.catalogue.models import Procedure
    from app.db import CatalogueSession

    with CatalogueSession() as db:
        rows = [
            (p.id, p.title, (p.detail or {}).get("description", ""), (p.detail or {}).get("audience", ""))
            for p in db.query(Procedure)
        ]
    with _engine().begin() as conn:
        conn.execute(text(f"DROP TABLE IF EXISTS {FTS_TABLE}"))
        conn.execute(text(
            f"CREATE VIRTUAL TABLE {FTS_TABLE} USING fts5("
            "id UNINDEXED, title, description, audience, tokenize='unicode61')"
        ))
        conn.execute(
            text(f"INSERT INTO {FTS_TABLE} (id, title, description, audience) VALUES (:i, :t, :d, :a)"),
            [
                {"i": i, "t": " ".join(stems(t)), "d": " ".join(stems(d)), "a": " ".join(stems(a))}
                for i, t, d, a in rows
            ],
        )


def _ready() -> bool:
    """True when there is something to search; builds the index if only the table is missing."""
    with _engine().connect() as conn:
        names = {r[0] for r in conn.execute(text("SELECT name FROM sqlite_master"))}
        if "procedures" not in names:
            return False
        if conn.execute(text("SELECT count(*) FROM procedures")).scalar() == 0:
            return False
    if FTS_TABLE not in names:
        build_index()
    return True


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


def search(query: str | None, filters: SearchFilters, limit: int = 20) -> list[ProcedureSummary]:
    """Empty query → filtered listing ordered by title. Otherwise BM25 ranking."""
    import json

    if not _ready():
        return []
    where, params = _filter_sql(filters)
    terms = list(dict.fromkeys(stems(query or "")))
    cols = "p.id, p.title, p.summary, p.categories, p.profiles, p.online, p.organism, p.latest_edition"
    if terms:
        params["match"] = " OR ".join(f'"{t}"' for t in terms)
        sql = (
            f"SELECT {cols}, -bm25({FTS_TABLE}, {', '.join(map(str, WEIGHTS))}) AS score "
            f"FROM {FTS_TABLE} f JOIN procedures p ON p.id = f.id "
            f"WHERE {FTS_TABLE} MATCH :match{where} ORDER BY score DESC"
        )
    else:
        sql = f"SELECT {cols}, NULL AS score FROM procedures p WHERE 1 = 1{where} ORDER BY p.title"
    with _engine().connect() as conn:
        rows = conn.execute(text(sql), params).mappings().all()

    rows = [
        {**r, "categories": json.loads(r["categories"]), "profiles": json.loads(r["profiles"])}
        for r in rows
    ]
    rows = [r for r in rows if _in_category(r["categories"], filters.category)]
    by_id = {r["id"]: r for r in rows}
    out, seen = [], set()
    for r in rows:
        key = r["latest_edition"] or r["id"]
        if key in seen:
            continue
        seen.add(key)
        shown = by_id.get(key, r)  # the latest edition, when it also passes the filters
        out.append(ProcedureSummary(
            id=shown["id"],
            title=shown["title"],
            summary=shown["summary"],
            categories=shown["categories"],
            profiles=shown["profiles"],
            online=bool(shown["online"]),
            organism=shown["organism"],
            score=round(r["score"], 3) if r["score"] is not None else None,
        ))
        if len(out) == limit:
            break
    return out
