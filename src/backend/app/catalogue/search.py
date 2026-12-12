"""Procedure search (D12): BM25 plus API embeddings fused with RRF (app/search), filters in SQLite.

Lexical index: for each procedure, the prefix-6 stems (see search/text.py) of its title, description and
audience. The summary is the first line of the description, so it is not indexed again. The
index is built in memory from the procedures table on first use (about 1 s) and rebuilt when the
table changes (new ingest).

Ranking: Okapi BM25 with k1 1.2, b 0.75 and field weights title 2, description 1, audience 0.5
(see PARAMS and bm25.py for the formula). A query matches a procedure that shares at least one
stem with it. Quality on the seed queries: `python -m app.catalogue.eval_search`.

Dense index: `qwen3-embedding` vectors of title + description (doc_text), computed by
`python -m app.catalogue.embed` (`make embed-catalogue`, a few minutes) and stored in
DATA_DIR/vectors/procedures.npz. Procedures whose text changed since are left out of the dense
list until the next run. With no vectors, or with the API down, the ranking is BM25 alone.
Fusion: reciprocal rank fusion (search/core.py). Optional second stage: RERANK_MODEL reorders the
first RERANK_DEPTH results (on by default: see `eval_search --compare`).

Filters: tipus, profile, online and organism are applied in SQL before scoring; category path
prefix is applied in Python. Editions of the same yearly call count once and are shown as their
latest edition. An empty query (or one made only of stop words) lists the filtered procedures by
title.
"""

import json
import threading
from dataclasses import dataclass

from pydantic import BaseModel
from sqlalchemy import text

from app.config import get_settings
from app.schemas import ProcedureSummary
from app.search import core
from app.search.bm25 import BM25Index, BM25Params
from app.search.embeddings import VectorStore, text_hash
from app.search.rerank import rerank
from app.search.text import stems

FIELDS = ("title", "description", "audience")
PARAMS = BM25Params(k1=1.2, b=0.75, weights=(2.0, 1.0, 0.5))  # weights in FIELDS order
INSTRUCTION = "Given a citizen's question, retrieve the public administration procedure that answers it"
DOC_CHARS = 2000  # of title + description sent to the embedding model
RERANK_DEPTH = 20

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

SUMMARY_COLS = (
    "p.id, p.title, p.summary, p.categories, p.profiles, p.online, p.organism, p.term_status, "
    "p.next_opening"
)

# TermInfo.term_rank in SQL (#139): out-of-term procedures are kept, only moved down.
_TERM_RANK_SQL = "CASE p.term_status WHEN 'upcoming' THEN 1 WHEN 'closed' THEN 2 ELSE 0 END"


def by_term(results: list[ProcedureSummary]) -> list[ProcedureSummary]:
    """`results` with open procedures first; the order within each term status is kept."""
    return sorted(results, key=lambda r: r.term_rank())


class SearchFilters(BaseModel):
    category: list[str] | None = None  # category path prefix, e.g. ["Educació", "Beques"]
    profile: str | None = None  # exact profile, e.g. "Ciutadania"
    online: bool | None = None
    organism: str | None = None  # case-insensitive substring of the responsible body
    tipus: str | None = None  # exact procedure type, one of PROCEDURE_TYPES


@dataclass
class _Catalogue:
    signature: tuple
    corpus: core.Corpus
    texts: dict[str, str]  # id → doc_text, for the reranker
    latest: dict[str, str]  # id → id of the latest edition of its series (itself if none)
    categories: dict[str, list[list[str]]]


_cache: _Catalogue | None = None
_lock = threading.Lock()


def _engine():
    from app.db import catalogue_engine

    return catalogue_engine


def vectors_path():
    return get_settings().data_path / "vectors" / "procedures.npz"


def doc_text(title: str, detail: dict) -> str:
    """What the embedding model (and the reranker) sees of a procedure."""
    return f"{title}\n{detail.get('description') or ''}".strip()[:DOC_CHARS]


def procedure_texts(conn) -> dict[str, str]:
    """id → doc_text of every procedure."""
    rows = conn.execute(text("SELECT id, title, detail FROM procedures")).mappings().all()
    return {r["id"]: doc_text(r["title"], _json(r["detail"]) or {}) for r in rows}


def _json(value):
    return json.loads(value) if isinstance(value, str) else value


def _signature(conn) -> tuple | None:
    """Cheap fingerprint of the procedures table; None when there is nothing to search."""
    names = {r[0] for r in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))}
    if "procedures" not in names:
        return None
    row = conn.execute(text(
        "SELECT count(*), total(length(title)), total(length(summary)), max(id) FROM procedures"
    )).one()
    if not row[0]:
        return None
    path = vectors_path()
    return (*row, path.stat().st_mtime_ns if path.exists() else 0)


def _build(conn, signature: tuple) -> _Catalogue:
    rows = conn.execute(text(
        "SELECT id, title, detail, categories, latest_edition FROM procedures"
    )).mappings().all()
    docs, latest, categories, texts = {}, {}, {}, {}
    for r in rows:
        detail = _json(r["detail"]) or {}
        texts[r["id"]] = doc_text(r["title"], detail)
        docs[r["id"]] = {
            "title": stems(r["title"]),
            "description": stems(detail.get("description", "")),
            "audience": stems(detail.get("audience", "")),
        }
        latest[r["id"]] = r["latest_edition"] or r["id"]
        categories[r["id"]] = _json(r["categories"])
    vectors = VectorStore.load(vectors_path())
    if vectors is not None:
        vectors = vectors.current({i: text_hash(t) for i, t in texts.items()})
    corpus = core.Corpus(BM25Index(docs, FIELDS), PARAMS, vectors or None, INSTRUCTION)
    return _Catalogue(signature, corpus, texts, latest, categories)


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
            term_status=by_id[i]["term_status"] or "no_term",
            next_opening=by_id[i]["next_opening"],
            score=round(scores[i], 4) if i in scores else None,
        )
        for i in ids
        if i in by_id
    ]


def search(
    query: str | None,
    filters: SearchFilters,
    limit: int = 20,
    dense: bool = True,
    rerank_model: str | None = None,
    term_order: bool = True,
) -> list[ProcedureSummary]:
    """Empty query → filtered listing ordered by title. Otherwise hybrid ranking (BM25 alone when
    `dense` is False or there are no vectors). `rerank_model` None → RERANK_MODEL setting.
    Either way, with `term_order` (default) procedures out of term come after those that can be
    applied for now (#139); the relevance evaluation turns it off."""
    cat = _catalogue()
    if cat is None:
        return []
    where, params = _filter_sql(filters)
    terms = stems(query or "")

    with _engine().connect() as conn:
        if not terms:
            ordered = [r[0] for r in conn.execute(
                text(f"SELECT p.id FROM procedures p WHERE 1 = 1{where} ORDER BY {_TERM_RANK_SQL if term_order else 0}, p.title"),
                params,
            )]
            scores: dict[str, float] = {}
            allowed = set(ordered)
        else:
            allowed = None
            if where:
                allowed = {r[0] for r in conn.execute(
                    text(f"SELECT p.id FROM procedures p WHERE 1 = 1{where}"), params
                )}
            cat.corpus.params = PARAMS  # module-level, so the evaluation can override it
            found = core.search(cat.corpus, query or "", None, allowed, dense=dense)
            scores = {c.id: c.score for c in found}
            ordered = [c.id for c in found]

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
        model = get_settings().rerank_model if rerank_model is None else rerank_model
        if terms and model and shown:
            shown, scores = _reranked(query or "", shown, scores, cat.texts, model)
        results = _summaries(conn, shown, scores)
        return by_term(results) if term_order else results


def _reranked(query, shown, scores, texts, model) -> tuple[list[str], dict[str, float]]:
    """The first RERANK_DEPTH results reordered by the reranker, which gives their score; the
    others are dropped so scores stay comparable. Unchanged if the reranker fails."""
    head = shown[:RERANK_DEPTH]
    relevance = rerank(query, [texts.get(i, "") for i in head], model)
    if relevance is None:
        return shown, scores
    order = sorted(range(len(head)), key=lambda n: -relevance[n])
    return [head[n] for n in order], {head[n]: relevance[n] for n in order}
