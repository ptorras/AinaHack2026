"""Procedure finder (#93): a request in the user's own words → 1 to 3 procedures, or a question.

The search itself stays literal (BM25, catalogue.search). The finder first searches with the
request's own words and gives those results to the model, so it starts from what plain search
finds; the model must then run at least one search of its own before it may answer (its first
early answer is refused once). The model interprets the request and continues through tool calls:
- `search_procedures(query, tipus?, profile?)`: the model chooses words as they would appear in an
  official title, and optional filters. At most MAX_SEARCHES searches of its own.
- `get_procedure(procedure_id)`: a short description of one candidate, to check it.
- `answer(procedures, question?)`: up to 3 procedure ids with a one-line reason each, or a
  clarifying question when the request is ambiguous. This ends the loop. The question is dropped
  when the model's first pick is also the literal search's first result.

Guarantees, enforced here and not left to the model:
- the request is redacted (agents/redaction.py) before it reaches the model;
- only ids returned by this run's searches are accepted; title and official URL come from the
  catalogue, never from the model;
- a reason that mentions a number, an amount or a deadline is dropped (those come only from the
  official page);
- if the model is unreachable, the result is the plain BM25 top 3 (`fallback="model_unavailable"`);
  if it does not answer within MAX_ROUNDS, the top 3 of its last search (`fallback="no_answer"`).

Model notes (spike #8, D13): prelude-9b returns valid `tool_calls`. Reasoning is off by default:
on the evaluation queries (eval_finder) it found as many procedures as with reasoning on, in half
the time (median 3.5 s against 7.1 s). `reasoning=True` turns it on.
"""

from __future__ import annotations

import json
import logging
import re
from functools import lru_cache
from typing import Any

from app.agents import llm
from app.agents.redaction import redact
from app.config import get_settings
from app.schemas import FinderResult, FinderSearch, FoundProcedure, ProcedureSummary

log = logging.getLogger(__name__)

MAX_SEARCHES = 4
MAX_ROUNDS = 8
MAX_ANSWERS = 3
RESULTS_PER_SEARCH = 8

SYSTEM = """Ets l'assistent que troba el tràmit de la Generalitat de Catalunya que una persona necessita.
La persona escriu amb les seves paraules. El cercador és literal: només troba els tràmits que contenen les paraules que li passes.

Com treballes:
1. Interpreta què vol fer la persona i quina situació té. Les paraules que descriuen la seva situació (per exemple "trans", "vídua", "discapacitat", "família nombrosa", "estranger") sovint són les que identifiquen el tràmit: no les perdis.
2. Ja tens els resultats de la cerca literal amb les paraules de la persona. Si un d'aquests resultats encaixa clarament amb la situació, és un bon candidat per posar primer. Abans de respondre, fes sempre almenys una cerca pròpia.
3. Crida search_procedures amb 2 a 6 paraules clau en català, tal com apareixerien al títol oficial d'un tràmit (per exemple "ajut lloguer habitatge", "certificat defunció", "llicència pesca recreativa", "beca estudis universitaris", "nom sentit persones trans"). Normalment no cal cap filtre: posa tipus o profile només si la persona els diu explícitament. Si els resultats no encaixen, torna a cercar amb sinònims o paraules més generals. Com a màxim 4 cerques.
4. Si dubtes entre candidats, obre'n un amb get_procedure.
5. Acaba sempre cridant answer: fins a 3 tràmits, el millor primer, cadascun amb una frase que expliqui per què encaixa. No hi posis tràmits que no tinguin relació amb la petició.

Pregunta (question): la majoria de peticions no en necessiten cap. Fes-ne una només si els tràmits trobats són per a situacions diferents i la petició no diu quina és la de la persona (per exemple, una beca sense dir per a quins estudis). Si el tràmit és clar, no preguntis res. La pregunta és una sola frase interrogativa sobre què vol fer la persona, mai sobre les seves dades personals (edat, ingressos, adreça, documents, salut).

Termini: alguns resultats porten "fora_de_termini": true (ara no es poden sol·licitar). Si encaixen, els pots proposar igualment (la persona els pot consultar), però posa primer els que no en porten.

Regles: només pots proposar ids que hagin sortit als resultats de les cerques. No diguis terminis, imports ni requisits: la persona els veurà a la pàgina oficial."""

NUDGE = "Respon ara cridant la funció answer."
SEARCH_FIRST = "Abans de respondre, fes almenys una cerca amb les paraules del títol oficial."
FORCE_ANSWER = {"type": "function", "function": {"name": "answer"}}


@lru_cache
def _profiles() -> list[str]:
    """Profile values present in the catalogue, most frequent first."""
    from collections import Counter

    from app.catalogue.models import Procedure
    from app.db import CatalogueSession

    counts: Counter[str] = Counter()
    with CatalogueSession() as db:
        for (profiles,) in db.query(Procedure.profiles):
            counts.update(profiles or [])
    return [p for p, _ in counts.most_common()]


def _tools() -> list[dict[str, Any]]:
    from app.catalogue.search import PROCEDURE_TYPES

    def fn(name: str, description: str, properties: dict, required: list[str]) -> dict:
        return {
            "type": "function",
            "function": {
                "name": name,
                "description": description,
                "parameters": {"type": "object", "properties": properties, "required": required},
            },
        }

    profile = {"type": "string", "description": "Perfil de la persona sol·licitant"}
    if _profiles():
        profile["enum"] = _profiles()
    return [
        fn(
            "search_procedures",
            "Cerca literal (BM25) al catàleg de tràmits. Retorna fins a 8 tràmits: id, títol i resum.",
            {
                "query": {"type": "string", "description": "2 a 6 paraules clau en català, com al títol oficial"},
                "tipus": {"type": "string", "enum": list(PROCEDURE_TYPES), "description": "Tipus de tràmit"},
                "profile": profile,
            },
            ["query"],
        ),
        fn(
            "get_procedure",
            "Descripció breu d'un tràmit trobat amb search_procedures, per comprovar si encaixa.",
            {"procedure_id": {"type": "string"}},
            ["procedure_id"],
        ),
        fn(
            "answer",
            "Resposta final: fins a 3 tràmits (el millor primer) i, si cal, una pregunta per aclarir.",
            {
                "procedures": {
                    "type": "array",
                    "maxItems": MAX_ANSWERS,
                    "items": {
                        "type": "object",
                        "properties": {
                            "id": {"type": "string"},
                            "reason": {"type": "string", "description": "Una frase: per què encaixa"},
                        },
                        "required": ["id"],
                    },
                },
                "question": {"type": "string", "description": "Pregunta per aclarir, si la petició és ambigua"},
            },
            ["procedures"],
        ),
    ]


class _Run:
    """State of one finder run: the searches made and the ids they returned."""

    def __init__(self) -> None:
        self.searches: list[FinderSearch] = []  # the literal search of the request first
        self.model_searches = 0
        self.seen: set[str] = set()

    def search(
        self, query: str = "", tipus: str | None = None, profile: str | None = None, by_model: bool = True
    ) -> Any:
        from app.catalogue import service
        from app.catalogue.search import PROCEDURE_TYPES, SearchFilters

        if by_model:
            if self.model_searches >= MAX_SEARCHES:
                return {"error": f"Ja has fet {MAX_SEARCHES} cerques. Respon amb answer."}
            self.model_searches += 1
        if tipus not in (None, *PROCEDURE_TYPES):
            tipus = None
        if profile not in (None, *_profiles()):
            profile = None
        results = service.search_procedures(query, SearchFilters(), RESULTS_PER_SEARCH)
        if tipus or profile:
            # The model's filters are often wrong (e.g. tipus "Registres" for a certificate), so a
            # filter only adds results: the unfiltered top comes first, then the filtered extras.
            filtered = service.search_procedures(
                query, SearchFilters(tipus=tipus, profile=profile), RESULTS_PER_SEARCH
            )
            top = results[: RESULTS_PER_SEARCH - RESULTS_PER_SEARCH // 2]
            have = {r.id for r in top}
            results = (top + [r for r in filtered if r.id not in have])[:RESULTS_PER_SEARCH]
        ids = [r.id for r in results]
        self.searches.append(FinderSearch(query=query, tipus=tipus, profile=profile, results=ids))
        self.seen.update(ids)
        if not results:
            return {"results": [], "note": "Cap resultat. Prova altres paraules o treu els filtres."}
        return {"results": [_listed(r) for r in results]}

    def describe(self, procedure_id: str = "") -> Any:
        from app.catalogue import service

        if procedure_id not in self.seen:
            return {"error": "Només pots obrir tràmits que hagin sortit a les cerques."}
        p = service.get_procedure(procedure_id)
        if p is None:
            return {"error": "Tràmit no trobat."}
        return {
            "id": p.id,
            "title": p.title,
            "description": p.description[:1200],
            "audience": p.audience[:400],
            "modalities": [m.title for m in p.modalities],
            **({} if p.in_term else {"fora_de_termini": True}),
        }

    def result(self, answer: dict[str, Any]) -> FinderResult:
        found: list[FoundProcedure] = []
        for item in answer.get("procedures") or []:
            pid = str((item or {}).get("id", "")).strip()
            if pid in self.seen and pid not in {f.id for f in found}:
                procedure = _found(pid, _safe_reason(str(item.get("reason", ""))))
                if procedure is not None:
                    found.append(procedure)
            if len(found) == MAX_ANSWERS:
                break
        found.sort(key=lambda f: f.term_rank())  # open ones first (#139)
        question = str(answer.get("question") or "").strip() or None
        # The model asks in most answers (16/20 on eval_finder). Keep the question only when its
        # first pick differs from the literal search's first result: then the two disagree (#111).
        literal_top = self.searches[0].results[:1] if self.searches else []
        if question and found and [found[0].id] == literal_top:
            question = None
        return FinderResult(procedures=found, question=question, searches=self.searches)


# Amounts, dates and deadlines must come from the official page, never from the model's reason.
_UNSAFE_REASON = re.compile(r"\d|€|\beur\b|\beuros?\b|termini", re.IGNORECASE)


def _listed(r: ProcedureSummary) -> dict[str, Any]:
    """A search result as the model sees it; out-of-term ones are flagged (#139)."""
    item: dict[str, Any] = {"id": r.id, "title": r.title, "summary": r.summary[:220]}
    if not r.in_term:
        item["fora_de_termini"] = True
    return item


def _safe_reason(reason: str) -> str:
    """The model's one-line reason, or "" when it mentions a number, an amount or a deadline."""
    reason = " ".join(reason.split())
    return "" if _UNSAFE_REASON.search(reason) else reason


def _found(procedure_id: str, reason: str = "") -> FoundProcedure | None:
    from app.catalogue import service

    p = service.get_procedure(procedure_id)
    if p is None:
        return None
    return FoundProcedure(
        id=p.id,
        title=p.title,
        url=p.source_urls[0] if p.source_urls else None,
        reason=reason,
        organism=p.organism,
        term_status=p.term_status,
        next_opening=p.next_opening,
    )


def _plain_search(query: str) -> list[FoundProcedure]:
    from app.catalogue import service
    from app.catalogue.search import SearchFilters

    results = service.search_procedures(query, SearchFilters(), MAX_ANSWERS)
    return [f for f in (_found(r.id) for r in results) if f is not None]


ASK_WHAT = "Què vols fer? Explica-ho amb les teves paraules."
# Words that ask for nothing: a message made only of these is small talk, not a request.
_SMALL_TALK = {
    "hola", "bon", "bona", "dia", "dies", "tarda", "tardes", "nit", "nits", "gràcies", "gracies",
    "moltes", "merci", "adéu", "adeu", "fins", "aviat", "ok", "d", "acord", "vale", "sí", "si",
    "no", "perfecte", "genial", "molt", "bé", "be", "hi", "ha", "algú", "algu", "ets", "qui",
    "què", "que", "com", "tal", "estàs", "estas", "va", "buenos", "días", "dias", "buenas",
    "hello", "thanks", "thank", "you", "bye",
}


def _words(text: str) -> set[str]:
    return set(re.findall(r"\w+", text.lower()))


def _args(raw: str | None) -> dict[str, Any]:
    try:
        args = json.loads(raw or "{}")
    except ValueError:
        return {}
    return args if isinstance(args, dict) else {}


def find_procedure(request: str, reasoning: bool = False, message: str | None = None) -> FinderResult:
    """Run the finder on one request. Never raises on model failure (see module docstring).

    `message` is the user's last chat message, word for word, when `request` was written by the
    chat agent: the agent's rewrite tends to drop the words that identify the procedure (#111)."""
    text, _ = redact(request.strip())
    said, _ = redact((message or "").strip())
    if said and _words(said) <= _words(text):
        said = ""  # the request already holds every word of the message
    if not (_words(text) | _words(said)) - _SMALL_TALK:
        # A greeting or thanks (#111): the model searched with its prompt's examples instead.
        return FinderResult(question=ASK_WHAT)
    literal_query = " ".join(x for x in (said, text) if x)
    if not get_settings().llm_api_key:
        return FinderResult(procedures=_plain_search(literal_query), fallback="model_unavailable")
    run = _Run()
    literal = run.search(literal_query, by_model=False)
    if said and text:
        ask = f"Missatge de la persona: {said}\nContext de la conversa: {text}"
    else:
        ask = said or text
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": (
            f"{ask}\n\nResultats de la cerca literal amb aquestes paraules:\n"
            + json.dumps(literal, ensure_ascii=False)
        )},
    ]
    extra = {} if reasoning else {"reasoning_effort": "none"}
    force_answer = False
    answer_refused = False
    try:
        for _ in range(MAX_ROUNDS):
            # Once the searches are used up, or the model replied in prose, only `answer` is allowed.
            choice = FORCE_ANSWER if force_answer else "auto"
            resp = llm.client().chat.completions.create(
                model=llm.chat_model(), messages=messages, tools=_tools(), tool_choice=choice,
                temperature=0, **extra,
            )
            msg = resp.choices[0].message
            calls = msg.tool_calls or []
            if not calls:
                if force_answer:
                    break
                messages += [{"role": "assistant", "content": msg.content or ""},
                             {"role": "user", "content": NUDGE}]
                force_answer = True
                continue
            messages.append({
                "role": "assistant",
                "content": msg.content or "",
                "tool_calls": [
                    {"id": c.id, "type": "function",
                     "function": {"name": c.function.name, "arguments": c.function.arguments}}
                    for c in calls
                ],
            })
            for c in calls:
                args = _args(c.function.arguments)
                if c.function.name == "answer":
                    # Both searches: the literal one, and at least one in official wording.
                    # An empty answer with a question (a greeting, #111) needs no search.
                    nothing = not args.get("procedures") and args.get("question")
                    if run.model_searches or force_answer or answer_refused or nothing:
                        return run.result(args)
                    answer_refused = True
                    out = {"error": SEARCH_FIRST}
                elif c.function.name == "search_procedures":
                    out = run.search(str(args.get("query", "")), args.get("tipus"), args.get("profile"))
                elif c.function.name == "get_procedure":
                    out = run.describe(str(args.get("procedure_id", "")))
                else:
                    out = {"error": f"Funció desconeguda: {c.function.name}"}
                messages.append(
                    {"role": "tool", "tool_call_id": c.id, "content": json.dumps(out, ensure_ascii=False)}
                )
            if run.model_searches >= MAX_SEARCHES:
                force_answer = True
    except Exception as e:  # noqa: BLE001 — any model or network failure falls back to BM25
        log.warning("procedure finder: model unavailable (%s)", type(e).__name__)
        return FinderResult(
            procedures=_plain_search(literal_query), searches=run.searches, fallback="model_unavailable"
        )
    last = run.searches[-1].results[:MAX_ANSWERS] if run.searches else []
    found = [f for f in (_found(i) for i in last) if f is not None] if last else _plain_search(literal_query)
    return FinderResult(procedures=found, searches=run.searches, fallback="no_answer")
