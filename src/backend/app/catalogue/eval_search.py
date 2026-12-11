"""Retrieval quality of the procedure search on the seed queries.

Run (from src/backend, after `python -m app.catalogue.ingest`):

    uv run python -m app.catalogue.eval_search
    uv run python -m app.catalogue.eval_search --detail
    uv run python -m app.catalogue.eval_search --weights 2,1,0.5 --weights 3,1,0

Metrics, averaged over the queries:
    R@5, R@10   share of the expected procedures found in the first 5 / 10 results
    MRR         1 / rank of the first expected procedure within the first 10 (0 if none)

Editions of the same yearly call count as one procedure (the search shows the latest edition).
"""

import argparse

from app.catalogue import search
from app.catalogue.search import SearchFilters

# Queries in the users' own words and the procedures that answer them, checked on the official
# pages (tramits-assistant, 2026-12-11).
SEED: list[tuple[str, list[str]]] = [
    ("Ha mort el meu pare, què he de fer?", ["9027", "9029", "9213", "11368", "11334"]),
    ("Subvenció per organitzar un festival", ["23547", "20198", "24354", "20147"]),
    ("Beques per a músics o dansaires", ["23878"]),
    ("Beques literàries o de traducció", ["24149", "23774", "23324"]),
    ("Finançament per fer el doctorat", ["6039", "11121", "6289", "23990", "24486"]),
    ("Preinscripció escolar", ["20483", "20471", "22801"]),
    ("Preinscripció universitària o FP", ["9444", "9420", "9418"]),
    ("Escoles oficials d'idiomes", ["8054"]),
]


def _latest_editions() -> dict[str, str]:
    from app.catalogue.models import Procedure
    from app.db import CatalogueSession

    with CatalogueSession() as db:
        return {p.id: p.latest_edition or p.id for p in db.query(Procedure)}


def evaluate(
    weights: tuple[float, float, float] | None = None,
    seed: list[tuple[str, list[str]]] = SEED,
) -> dict:
    """{"R@5", "R@10", "MRR", "queries": [{query, expected, found, top5}]} for the given
    (title, description, audience) weights; None keeps search.WEIGHTS."""
    latest = _latest_editions()
    if not latest:
        raise RuntimeError("The catalogue is empty: run `python -m app.catalogue.ingest` first.")

    def key(i: str) -> str:
        return latest.get(i, i)

    saved = search.WEIGHTS
    if weights is not None:
        search.WEIGHTS = (0.0, *weights)
    try:
        r5 = r10 = mrr = 0.0
        rows = []
        for query, expected in seed:
            top = [r.id for r in search.search(query, SearchFilters(), 10)]
            top_keys = [key(i) for i in top]
            exp = {key(e) for e in expected}
            found10 = [e for e in expected if key(e) in top_keys]
            found5 = [e for e in expected if key(e) in top_keys[:5]]
            first = next((n + 1 for n, g in enumerate(top_keys) if g in exp), None)
            r5 += len(found5) / len(expected)
            r10 += len(found10) / len(expected)
            mrr += 1 / first if first else 0.0
            rows.append({"query": query, "expected": expected, "found": found10,
                         "top5": [(i, key(i) in exp) for i in top[:5]]})
    finally:
        search.WEIGHTS = saved
    n = len(seed)
    return {"R@5": r5 / n, "R@10": r10 / n, "MRR": mrr / n, "queries": rows}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--weights", action="append",
                    help="title,description,audience bm25 weights (repeatable); default: search.WEIGHTS")
    ap.add_argument("--detail", action="store_true", help="top 5 of each query, expected ones marked *")
    args = ap.parse_args()

    configs = [tuple(float(x) for x in w.split(",")) for w in args.weights] if args.weights else [None]
    print(f"{'weights (title, description, audience)':40} {'R@5':>5} {'R@10':>5} {'MRR':>5}   R@10 per query")
    for w in configs:
        res = evaluate(w)
        label = ", ".join(f"{x:g}" for x in (w or search.WEIGHTS[1:]))
        per = " ".join(f"{len(q['found'])}/{len(q['expected'])}" for q in res["queries"])
        print(f"{label:40} {res['R@5']:5.2f} {res['R@10']:5.2f} {res['MRR']:5.2f}   {per}")
        if args.detail:
            for q in res["queries"]:
                marks = " ".join(("*" if hit else " ") + i for i, hit in q["top5"])
                print(f"    {q['query'][:38]:38} {marks}")


if __name__ == "__main__":
    main()
