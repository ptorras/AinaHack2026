"""Retrieval quality of the vault key search (#85) on the seed catalogue.

Run (from src/backend):

    uv run python -m app.vault.eval_keys             # BM25 and hybrid
    uv run python -m app.vault.eval_keys --detail    # top 3 of each query
    uv run python -m app.vault.eval_keys --decide    # naming-agent decisions (#86)

Hybrid calls the embedding API (the key vectors are cached in app.sqlite after the first run).
The queries are form labels and descriptions in Catalan and Spanish, mostly worded differently
from the seed labels and aliases, plus some data that has no key (for the decision in #86).

Metrics over the queries that have a key:
    top-1, top-5   share of queries whose expected key is first / in the first 5
    MRR            1 / rank of the expected key within the first 5 (0 if absent)
"""

import argparse

from app.vault.key_search import search_keys

# (query, acceptable keys). An empty tuple: no seed key holds this data.
EASY: list[tuple[str, tuple[str, ...]]] = [
    # Catalan
    ("Nom de la persona sol·licitant", ("identitat.nom",)),
    ("Cognoms", ("identitat.primer_cognom", "identitat.segon_cognom")),
    ("Document nacional d'identitat", ("identitat.nif",)),
    ("Número d'identificació d'estranger", ("identitat.nif",)),
    ("Data de naixement de l'interessat", ("identitat.data_naixement",)),
    ("Lloc on vas néixer", ("identitat.lloc_naixement",)),
    ("Adreça electrònica per a notificacions", ("contacte.correu_electronic",)),
    ("Telèfon mòbil de contacte", ("contacte.telefon",)),
    ("Carrer i número", ("adreca.via",)),
    ("Codi postal del domicili", ("adreca.codi_postal",)),
    ("Població", ("adreca.municipi",)),
    ("Número de la Seguretat Social", ("seguretat_social.numero_afiliacio",)),
    ("Codi de la targeta sanitària", ("salut.cip",)),
    ("Compte corrent on fer l'ingrés", ("banc.iban",)),
    ("Esteu en situació d'atur?", ("feina.situacio_laboral",)),
    ("Epígraf de l'impost d'activitats econòmiques", ("feina.codi_activitat",)),
    ("Teniu el carnet de família nombrosa?", ("familia.familia_nombrosa",)),
    ("Sexe (home/dona)", ("identitat.sexe",)),
    ("País de residència", ("adreca.pais",)),
    ("Pis, escala i porta", ("adreca.pis_porta",)),
    ("Segon cognom", ("identitat.segon_cognom",)),
    ("Nacionalitat de la persona", ("identitat.nacionalitat",)),
    # Spanish
    ("DNI/NIE del solicitante", ("identitat.nif",)),
    ("Nombre", ("identitat.nom",)),
    ("Primer apellido", ("identitat.primer_cognom",)),
    ("Segundo apellido", ("identitat.segon_cognom",)),
    ("Fecha de nacimiento", ("identitat.data_naixement",)),
    ("Lugar de nacimiento", ("identitat.lloc_naixement",)),
    ("Correo electrónico", ("contacte.correu_electronic",)),
    ("Teléfono móvil", ("contacte.telefon",)),
    ("Domicilio a efectos de notificaciones", ("adreca.via",)),
    ("Código postal", ("adreca.codi_postal",)),
    ("Localidad", ("adreca.municipi",)),
    ("Provincia", ("adreca.provincia",)),
    ("Número de afiliación a la Seguridad Social", ("seguretat_social.numero_afiliacio",)),
    ("Tarjeta sanitaria individual", ("salut.cip",)),
    ("Número de cuenta bancaria (IBAN)", ("banc.iban",)),
    ("Situación laboral actual", ("feina.situacio_laboral",)),
    ("Pasaporte", ("identitat.passaport",)),
    ("Sexo", ("identitat.sexe",)),
]

# Worded with no stem in common with the key's label, description or aliases: only the dense
# stage can find these.
HARD: list[tuple[str, tuple[str, ...]]] = [
    ("Com et podem trucar?", ("contacte.telefon",)),
    ("Ciutat", ("adreca.municipi",)),
    ("Ciudad de residencia", ("adreca.municipi",)),
    ("Gènere", ("identitat.sexe",)),
    ("Calle", ("adreca.via",)),
    ("Cuenta donde abonar la ayuda", ("banc.iban",)),
    ("¿Es usted autónomo?", ("feina.situacio_laboral",)),
    ("Quan vas venir al món?", ("identitat.data_naixement",)),
    ("Tres fills o més a càrrec", ("familia.familia_nombrosa",)),
    ("Origen: estat on vas néixer", ("identitat.lloc_naixement",)),
]

NO_KEY: list[tuple[str, tuple[str, ...]]] = [
    ("Matrícula del vehicle", ()),
    ("Nom del pare o de la mare", ()),
    ("Títol universitari", ()),
    ("Referencia catastral del inmueble", ()),
    ("Signatura", ()),
]

QUERIES = EASY + HARD + NO_KEY

# Expected naming-agent decisions (#86): (description, decision, key for reuse / a candidate for ask).
DECISIONS: list[tuple[str, str, str | None]] = [
    ("DNI/NIE del solicitante", "reuse", "identitat.nif"),
    ("Data de naixement de la persona", "reuse", "identitat.data_naixement"),
    ("Codi postal del domicili", "reuse", "adreca.codi_postal"),
    ("Número de la Seguretat Social", "reuse", "seguretat_social.numero_afiliacio"),
    ("Compte corrent on fer l'ingrés", "reuse", "banc.iban"),
    ("Correu electrònic per a notificacions", "reuse", "contacte.correu_electronic"),
    ("Telèfon fix de casa", "ask", "contacte.telefon"),
    ("Adreça a efectes de notificació", "ask", "adreca.via"),
    ("Data d'expedició del DNI", "ask", None),
    ("Matrícula del vehicle", "new", None),
    ("Nom del pare o de la mare", "new", None),
    ("Títol universitari", "new", None),
    ("Referencia catastral del inmueble", "new", None),
    ("El número de la meva targeta de transport metropolità", "new", None),
]


def evaluate_decisions() -> dict:
    """Accuracy of the decision, and wrong reuse (a reuse where reuse of that key is not expected)."""
    from app.agents.key_naming import suggest
    from app.schemas import KeySuggestRequest

    rows, right, wrong_reuse = [], 0, 0
    for text, expected, key in DECISIONS:
        s = suggest(KeySuggestRequest(description=text))
        ok = s.decision == expected and (key is None or key == s.key or key in [c.key for c in s.candidates])
        right += ok
        wrong_reuse += s.decision == "reuse" and not (expected == "reuse" and s.key == key)
        rows.append({"query": text, "expected": expected, "got": s.decision, "key": s.key,
                     "candidates": [c.key for c in s.candidates], "p": s.probabilities, "by": s.decided_by})
    n = len(DECISIONS)
    return {"accuracy": right / n, "wrong_reuse": wrong_reuse / n, "rows": rows}


def evaluate(dense: bool = True, queries=QUERIES) -> dict:
    """{"top1", "top5", "MRR", "rows": [{query, expected, top: [(key, score)]}]}."""
    top1 = top5 = mrr = 0.0
    rows = []
    with_key = [q for q in queries if q[1]]
    for query, expected in queries:
        found = search_keys(query, 5, dense=dense)
        keys = [c.key for c in found]
        rows.append({"query": query, "expected": expected,
                     "top": [(c.key, c.score, c.exact) for c in found]})
        if not expected:
            continue
        rank = next((n + 1 for n, key in enumerate(keys) if key in expected), None)
        top1 += rank == 1
        top5 += rank is not None
        mrr += 1 / rank if rank else 0.0
    n = len(with_key) or 1
    return {"top1": top1 / n, "top5": top5 / n, "MRR": mrr / n, "rows": rows}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--detail", action="store_true", help="top 3 of each query, expected ones marked *")
    ap.add_argument("--bm25", action="store_true", help="BM25 only (no API calls)")
    ap.add_argument("--decide", action="store_true", help="the naming agent's decisions (#86; calls the models)")
    args = ap.parse_args()

    from app.db import init_db

    init_db()
    if args.decide:
        res = evaluate_decisions()
        print(f"decision accuracy {res['accuracy']:.2f}  wrong reuse {res['wrong_reuse']:.2f}")
        for r in res["rows"]:
            mark = " " if r["got"] == r["expected"] else "!"
            top = max(r["p"].items(), key=lambda kv: kv[1]) if r["p"] else ("", 0)
            print(f"  {mark} {r['query'][:44]:44} {r['expected']:5} → {r['got']:5} {r['by']:14} "
                  f"{top[0]} {top[1]:.2f}  {','.join(r['candidates'][:3])}")
        return
    print(f"{'mode':8} {'top-1':>6} {'top-5':>6} {'MRR':>6}")
    for mode, dense in (("bm25", False), ("hybrid", True)):
        if dense and args.bm25:
            continue
        res = evaluate(dense)
        print(f"{mode:8} {res['top1']:6.2f} {res['top5']:6.2f} {res['MRR']:6.2f}")
        if args.detail:
            for r in res["rows"]:
                marks = "  ".join(("*" if key in r["expected"] else " ") + key + ("=" if exact else "")
                                  for key, _, exact in r["top"][:3])
                print(f"    {r['query'][:40]:40} {marks}")


if __name__ == "__main__":
    main()
