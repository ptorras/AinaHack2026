"""Retrieval quality of the procedure search on the seed queries.

Run (from src/backend, after `python -m app.catalogue.ingest`):

    uv run python -m app.catalogue.eval_search
    uv run python -m app.catalogue.eval_search --detail
    uv run python -m app.catalogue.eval_search --weights 2,1,0.5 --weights 3,1,0 --k1 1.2 --b 0.75
    uv run python -m app.catalogue.eval_search --compare     # each of MODES

Hybrid modes need the vectors (`python -m app.catalogue.embed`) and call the embedding API, so
the first run of each query is slow (the vectors are cached afterwards).

Metrics, averaged over the queries:
    R@5, R@10   share of the expected procedures found in the first 5 / 10 results
    MRR         1 / rank of the first expected procedure within the first 10 (0 if none)

Editions of the same yearly call count as one procedure (the search shows the latest edition).

Two query sets: SEED (#75, mostly the catalogue's own words) and NATURAL (#6: everyday wording
that shares few stems with the titles, plus two Spanish queries).
"""

import argparse
from dataclasses import replace

from app.catalogue import search
from app.catalogue.search import SearchFilters
from app.search.bm25 import BM25Params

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

# Everyday wording, checked against the titles of the bundled catalogue (2026-12-12).
NATURAL: list[tuple[str, list[str]]] = [
    ("No arribo a final de mes i no tinc cap ingrés", ["21222", "21221"]),
    ("Vull anar a pescar al riu amb canya", ["3587"]),
    ("La meva mare gran ja no es pot valer per si mateixa", ["8821"]),
    ("Necessito demanar hora amb el metge de capçalera", ["8420"]),
    ("Com puc anar a l'ambulatori si acabo d'arribar?", ["8144"]),
    ("Tenim tres fills, hi ha descomptes per a nosaltres?", ["8624"]),
    ("M'he quedat sense feina i vull que m'ajudin a trobar-ne", ["9435", "10030"]),
    ("Vull posar plaques solars al terrat de casa", ["22715", "21526", "21525"]),
    ("Soc cec i necessito un animal que m'acompanyi", ["9753"]),
    ("El banc em vol treure el pis perquè no puc pagar", ["9976"]),
    ("Ens anem a viure junts sense casar-nos", ["21032"]),
    ("Vull carregar el cotxe elèctric al meu garatge", ["20977"]),
    ("Quiero sacarme la licencia de caza", ["8308"]),
    ("Solicitar la tarjeta sanitaria", ["8144"]),
]

MODES = {  # name → search() keyword arguments
    "bm25": {"dense": False, "rerank_model": ""},
    "bm25+rerank": {"dense": False, "rerank_model": "rerank"},
    "hybrid": {"dense": True, "rerank_model": ""},
    "hybrid+rerank": {"dense": True, "rerank_model": "rerank"},
}


def _latest_editions() -> dict[str, str]:
    from app.catalogue.models import Procedure
    from app.db import CatalogueSession

    with CatalogueSession() as db:
        return {p.id: p.latest_edition or p.id for p in db.query(Procedure)}


def evaluate(
    params: BM25Params | None = None,
    seed: list[tuple[str, list[str]]] = SEED,
    mode: str = "bm25",
) -> dict:
    """{"R@5", "R@10", "MRR", "queries": [{query, expected, found, top5}]} with the given BM25
    parameters (None keeps search.PARAMS) and search mode (one of MODES)."""
    latest = _latest_editions()
    if not latest:
        raise RuntimeError("The catalogue is empty: run `python -m app.catalogue.ingest` first.")

    def key(i: str) -> str:
        return latest.get(i, i)

    saved = search.PARAMS
    if params is not None:
        search.PARAMS = params
    try:
        r5 = r10 = mrr = 0.0
        rows = []
        for query, expected in seed:
            top = [r.id for r in search.search(query, SearchFilters(), 10, term_order=False, **MODES[mode])]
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
        search.PARAMS = saved
    n = len(seed)
    return {"R@5": r5 / n, "R@10": r10 / n, "MRR": mrr / n, "queries": rows}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--weights", action="append",
                    help="title,description,audience field weights (repeatable); default: search.PARAMS")
    ap.add_argument("--k1", type=float, help="BM25 k1; default: search.PARAMS")
    ap.add_argument("--b", type=float, help="BM25 b; default: search.PARAMS")
    ap.add_argument("--detail", action="store_true", help="top 5 of each query, expected ones marked *")
    ap.add_argument("--compare", action="store_true", help="every mode of MODES on both query sets")
    args = ap.parse_args()
    if args.compare:
        compare(args.detail)
        return

    base = search.PARAMS
    if args.k1 is not None:
        base = replace(base, k1=args.k1)
    if args.b is not None:
        base = replace(base, b=args.b)
    configs = [replace(base, weights=tuple(float(x) for x in w.split(","))) for w in args.weights or []]
    configs = configs or [base]
    print(f"{'k1, b | weights (title, description, audience)':48} {'R@5':>5} {'R@10':>5} {'MRR':>5}"
          "   R@10 per query")
    for params in configs:
        res = evaluate(params)
        label = f"{params.k1:g}, {params.b:g} | " + ", ".join(f"{x:g}" for x in params.weights)
        per = " ".join(f"{len(q['found'])}/{len(q['expected'])}" for q in res["queries"])
        print(f"{label:48} {res['R@5']:5.2f} {res['R@10']:5.2f} {res['MRR']:5.2f}   {per}")
        if args.detail:
            for q in res["queries"]:
                marks = " ".join(("*" if hit else " ") + i for i, hit in q["top5"])
                print(f"    {q['query'][:38]:38} {marks}")


def compare(detail: bool = False) -> None:
    print(f"{'query set':10} {'mode':14} {'R@5':>5} {'R@10':>5} {'MRR':>5}   R@10 per query")
    for name, queries in (("seed", SEED), ("natural", NATURAL)):
        for mode in MODES:
            res = evaluate(seed=queries, mode=mode)
            per = " ".join(f"{len(q['found'])}/{len(q['expected'])}" for q in res["queries"])
            print(f"{name:10} {mode:14} {res['R@5']:5.2f} {res['R@10']:5.2f} {res['MRR']:5.2f}   {per}")
            if detail:
                for q in res["queries"]:
                    marks = " ".join(("*" if hit else " ") + i for i, hit in q["top5"])
                    print(f"    {q['query'][:38]:38} {marks}")


if __name__ == "__main__":
    main()
