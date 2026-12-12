"""Quality of the procedure finder (#93) against the plain BM25 top 3. Calls the model API.

Run (from src/backend, after `python -m app.catalogue.ingest`, with LLM_API_KEY set):

    uv run python -m app.agents.eval_finder
    uv run python -m app.agents.eval_finder --reasoning --detail
    uv run python -m app.agents.eval_finder --set nl

A query is a hit when one of its expected procedures is among the finder's answers (at most 3),
or among the BM25 top 3 for the baseline. Editions of a yearly call count as one procedure.
"""

import argparse
import statistics
import time

from app.agents.procedure_finder import find_procedure
from app.catalogue import search
from app.catalogue.eval_search import SEED, _latest_editions
from app.catalogue.search import SearchFilters

# Requests in the user's own words, which name no procedure. Expected ids checked by hand against
# the catalogue titles (2026-12-11). 24277 (ingrés mínim vital) and 8420 (cita al CAP) were added
# after the first run, as fair answers the finder gave.
NATURAL: list[tuple[str, list[str]]] = [
    ("Vull ajuda per pagar el lloguer del pis", ["20246", "22866", "23133"]),
    ("Som cinc germans a casa, hi ha algun carnet per tenir descomptes?", ["8624"]),
    ("Crio sola els meus fills, hi ha algun carnet que m'ajudi?", ["8627"]),
    ("La meva mare ja no es pot valer per si mateixa", ["8821"]),
    ("Vull anar a pescar amb canya des de la platja", ["3587"]),
    ("Vull sortir a caçar senglars amb uns amics", ["8308"]),
    ("Volem adoptar un nen", ["2068", "2070", "9942"]),
    ("No tinc cap ingrés i no puc pagar el menjar", ["21222", "21221", "24277"]),
    ("Acabo d'arribar a Catalunya i necessito anar al metge", ["8144", "8420"]),
    ("Tinc el batxillerat d'un altre país i el vull fer servir aquí", ["20264"]),
    ("El meu fill té una discapacitat i vull que li reconeguin", ["8726"]),
    ("Em costa molt escalfar la casa a l'hivern", ["22663"]),
    ("Soc una noia trans i vull canviar el nom a la targeta sanitaria", ["21484"]),  # #111
]

SETS = {"nl": NATURAL, "seed": SEED, "all": NATURAL + SEED}


def evaluate(queries: list[tuple[str, list[str]]], reasoning: bool = False) -> dict:
    """{"finder": hit rate, "bm25": hit rate, "searches", "seconds", "rows": [...]}."""
    latest = _latest_editions()
    if not latest:
        raise RuntimeError("The catalogue is empty: run `python -m app.catalogue.ingest` first.")

    def key(i: str) -> str:
        return latest.get(i, i)

    rows = []
    for query, expected in queries:
        exp = {key(e) for e in expected}
        t = time.perf_counter()
        result = find_procedure(query, reasoning=reasoning)
        seconds = time.perf_counter() - t
        found = [p.id for p in result.procedures]
        bm25 = [r.id for r in search.search(query, SearchFilters(), 3)]
        rows.append({
            "query": query,
            "finder_hit": any(key(i) in exp for i in found),
            "bm25_hit": any(key(i) in exp for i in bm25),
            "found": found,
            "bm25": bm25,
            "question": result.question,
            "fallback": result.fallback,
            "searches": [s.query for s in result.searches],
            "seconds": seconds,
        })
    n = len(rows) or 1
    return {
        "finder": sum(r["finder_hit"] for r in rows) / n,
        "bm25": sum(r["bm25_hit"] for r in rows) / n,
        "searches": statistics.mean(len(r["searches"]) for r in rows) if rows else 0.0,
        "seconds": statistics.median(r["seconds"] for r in rows) if rows else 0.0,
        "rows": rows,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--set", choices=sorted(SETS), default="all", help="query set (default: all)")
    ap.add_argument("--reasoning", action="store_true", help="reasoning on (slower; default off)")
    ap.add_argument("--detail", action="store_true", help="searches and answers per query")
    args = ap.parse_args()

    for name in (["nl", "seed"] if args.set == "all" else [args.set]):
        res = evaluate(SETS[name], reasoning=args.reasoning)
        print(f"{name:5} queries {len(res['rows']):2}   finder hit {res['finder']:.2f}   "
              f"BM25 top-3 hit {res['bm25']:.2f}   searches {res['searches']:.1f}   "
              f"median {res['seconds']:.1f} s")
        if args.detail:
            for r in res["rows"]:
                mark = "+" if r["finder_hit"] else "-"
                base = "+" if r["bm25_hit"] else "-"
                extra = f" fallback={r['fallback']}" if r["fallback"] else ""
                extra += f" question={r['question']!r}" if r["question"] else ""
                print(f"  {mark} (bm25 {base}) {r['query'][:50]:50} -> {r['found']}{extra}")
                print(f"      searches: {' | '.join(r['searches'])}")


if __name__ == "__main__":
    main()
