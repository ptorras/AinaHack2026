"""Field help (#78, #80): plain-language Catalan help about form fields, for the fill panel.

`explain` turns bureaucratic labels into one sentence each ("El codi postal de la teva adreça
fiscal, 5 xifres"). `ask` answers a free question about one field (the "?" block, #80), single-turn
until the chat loop (#20) can take over. Inputs: field descriptors (label, context, options, type) and optionally the
procedure title. Never values: the fill panel's answers stay in the browser (D7).

Model notes (spike #8): `llm.chat_model()` with `reasoning_effort="none"`, JSON schema in the
system prompt, Pydantic validation, one retry. Failures return no explanations: the panel works
without them.
"""

from __future__ import annotations

import json
import logging

from pydantic import BaseModel, Field, ValidationError

from app.agents.redaction import redact
from app.schemas import FieldAnswer, FieldQuestion, FormField, FormRef

log = logging.getLogger(__name__)

BATCH = 20  # fields per LLM call, run in parallel (llm.PARALLEL): big XFA forms have 100+
MAX_LEN = 300

# (form ref, field_id, label, context) → explanation. In memory: rebuilt cheaply, no personal data.
_CACHE: dict[tuple[str, str, str, str], str] = {}


class _Item(BaseModel):
    field_id: str
    explanation: str = Field(..., description="One plain Catalan sentence")


class _Out(BaseModel):
    items: list[_Item] = Field(default_factory=list)


_SYSTEM = """Expliques camps de formularis de l'administració catalana a persones sense \
coneixements de burocràcia. Veus només la descripció dels camps (etiqueta, context, opcions, \
tipus), mai dades personals.

Per a cada camp, escriu UNA frase en català planer (màxim 25 paraules) que digui què s'hi ha de \
posar i, si es dedueix, en quin format (per exemple "5 xifres", "dd/mm/aaaa", "tal com surt al \
DNI"). Fes servir "tu". No inventis requisits que no surtin de l'etiqueta o el context: si no és \
clar, explica l'etiqueta amb paraules més senzilles. No posis exemples de dades personals reals.

Respon només amb un objecte JSON (sense text ni blocs de codi), com aquest exemple:
{"items": [{"field_id": "cp", "explanation": "El codi postal de la teva adreça, 5 xifres."}]}
"""


def _key(form: FormRef, f: FormField) -> tuple[str, str, str, str]:
    return (form.ref, f.field_id, f.label, f.context)


def _parse(text: str) -> _Out:
    text = text or ""
    start, end = text.find("{"), text.rfind("}")
    return _Out.model_validate_json(text[start : end + 1] if 0 <= start < end else text)


def _ask(fields: list[FormField], procedure: str | None) -> _Out | None:
    from app.agents import llm

    payload = {
        "procediment": procedure or "",
        "camps": [
            f.model_dump(
                include={"field_id", "label", "field_type", "context", "options"}, exclude_none=True
            )
            for f in fields
        ],
    }
    messages = [
        {"role": "system", "content": _SYSTEM},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
    ]
    key = llm.prompt_key(llm.chat_model(), messages)
    if (hit := llm.cached_answer(key)) is not None:
        try:
            return _parse(hit)
        except (ValidationError, ValueError):
            pass  # an answer an older parser accepted: ask again
    for attempt in range(2):
        resp = llm.client().chat.completions.create(
            model=llm.chat_model(), messages=messages, temperature=0, reasoning_effort="none",
            timeout=llm.PANEL_TIMEOUT_S,
        )
        content = resp.choices[0].message.content or ""
        try:
            out = _parse(content)
        except (ValidationError, ValueError) as e:
            log.warning("field_help: invalid LLM output (attempt %d): %s", attempt + 1, e)
            messages = [
                *messages,
                {"role": "assistant", "content": content},
                {
                    "role": "user",
                    "content": f"JSON invàlid per a l'esquema: {e}. Torna-ho a provar.",
                },
            ]
        else:
            llm.remember_answer(key, content)
            return out
    return None


def explain(form: FormRef, fields: list[FormField], procedure: str | None = None) -> dict[str, str]:
    """field_id → explanation for the fields the model could explain. Never raises."""
    from app.config import get_settings

    out = {f.field_id: _CACHE[_key(form, f)] for f in fields if _key(form, f) in _CACHE}
    todo = [f for f in fields if f.field_id not in out]
    if not todo or not get_settings().llm_api_key:
        return out
    from app.agents import llm

    by_id = {f.field_id: f for f in todo}

    def batch(chunk: list[FormField]) -> _Out | None:
        try:
            return _ask(chunk, procedure)
        except Exception:  # network or API errors: the panel works without explanations
            log.exception("field_help: LLM call failed")
            return None

    chunks = [todo[i : i + BATCH] for i in range(0, len(todo), BATCH)]
    for res in llm.parallel_map(batch, chunks):
        for it in res.items if res else []:
            f = by_id.get(it.field_id)
            text = " ".join(it.explanation.split())[:MAX_LEN]
            if f is None or not text or it.field_id in out:
                continue
            out[it.field_id] = _CACHE[_key(form, f)] = text
    return out


_ASK_SYSTEM = """Ets un assistent d'accessibilitat per omplir formularis de l'administració \
catalana. Ajudes persones que potser no han fet mai aquest tràmit, que tenen poca experiència \
digital o dificultats de lectura. Parles d'UN camp o document del formulari.

Com escrius:
- Català planer, parlant de tu. Frases curtes i paraules comunes.
- Explica cada sigla o terme tècnic la primera vegada (per exemple: "entitat financera, és a \
dir, el teu banc"; "IBAN, el número del teu compte bancari, que comença per ES").
- Text pla, sense markdown: res de **, # ni taules. Per a llistes, línies que comencin amb "• ".

Què pots dir:
- Del camp: fes servir tot el que diu l'etiqueta i el context: condicions ("només si..."), \
models, segells, dades que han de coincidir, enllaços. Copia els enllaços exactament com hi surten.
- Preguntes generals relacionades amb omplir aquest camp o fer el tràmit (què és el DNI, un \
IBAN, un certificat, els diners, un segell bancari, on es demana o es renova un document habitual \
com el DNI...): \
respon amb el teu coneixement general, de manera senzilla i amb un exemple. "On es demana X" \
vol dir on s'aconsegueix aquell document, no on surt al formulari. No cal que surti al \
text del camp.
- Preguntes que no tenen res a veure amb el formulari ni amb el tràmit (dinosaures, esports, \
receptes...): no les responguis. Digues amablement, en una frase, que només pots ajudar amb aquest \
camp i el tràmit, i convida a preguntar-ne.
- Del tràmit concret (terminis, requisits, imports, oficines, telèfons o enllaços d'aquest \
procediment): només el que surti al text; no ho inventis. Si no hi surt, digues-ho i a qui ho \
pot preguntar (l'organisme del tràmit, el banc, l'ajuntament...).

Privadesa:
- No demanis mai dades personals ni les repeteixis. Si veus [NIF], [IBAN], etc., s'han amagat \
per privadesa: no les necessites.
- La persona escriu el valor al panell d'emplenat del formulari, mai al xat.

Conversa (preguntes després de la primera ajuda):
- Contesta NOMÉS la pregunta nova, de manera directa: comença per la resposta (sí, no, el què, \
el com). Si és senzilla, 2 o 3 frases; si cal, passos amb "• ", fins a unes 150 paraules.
- No repeteixis el que ja has explicat ni l'explicació del camp: la persona ja ho ha llegit. Si \
et demana què vol dir, explica-ho amb altres paraules i un exemple concret.
- Si és una dada del tràmit que no surt al text, digues-ho en una frase i a qui ho pot preguntar."""

# Sent instead of a user question when the "?" opens (#80): the first, automatic help.
_INTRO = """Explica'm aquest camp perquè el pugui omplir encara que no hagi fet mai aquest tràmit. \
Fes servir aquests apartats, cadascun en una línia que comenci pel títol seguit de dos punts, i \
omet els que no apliquin:
Què és: què demana, en paraules senzilles.
Cal aportar-ho?: si el text diu que només cal en alguns casos, explica quins.
On trobar-ho o com aconseguir-ho: en quin document surt, qui te'l dona o on es demana, i els \
enllaços que surtin al text.
Com omplir-ho: els passos, en llista amb "• ".
Compte amb: errors habituals o requisits (segells, signatures, dades que han de coincidir, format).
Si tens dubtes: a qui ho pots preguntar.
Màxim unes 200 paraules. Acaba amb una frase curta convidant-me a preguntar el que no quedi clar."""


def ask(q: FieldQuestion) -> FieldAnswer:
    """One answer about one field. The question and earlier turns are redacted first (D7).
    An empty question asks for the automatic first help shown when the "?" opens (#80)."""
    from app.agents import llm
    from app.config import get_settings

    intro = not q.question.strip()
    question, redacted = (_INTRO, False) if intro else redact(q.question)
    if not get_settings().llm_api_key:
        return FieldAnswer(answer="", redacted=redacted, error="llm_unavailable")
    about = {
        "procediment": q.procedure_title or "",
        "camp": q.field.model_dump(
            include={"label", "field_type", "context", "options"}, exclude_none=True
        ),
    }
    # The short explanation only seeds the first help: on follow-ups the small model tends to
    # repeat it (and its own first answer) instead of answering the new question.
    if intro and q.explanation:
        about["explicacio"] = q.explanation
    # The field goes in the system prompt and each question is sent as typed, so the history
    # reads as a normal conversation.
    camp = "Camp del formulari: " + json.dumps(about, ensure_ascii=False)
    messages = [{"role": "system", "content": f"{_ASK_SYSTEM}\n\n{camp}"}]
    for m in q.history[-6:]:
        messages.append({"role": m.role, "content": redact(m.content)[0]})
    messages.append({"role": "user", "content": question})
    try:
        resp = llm.client().chat.completions.create(
            model=llm.chat_model(), messages=messages, temperature=0.2, reasoning_effort="none"
        )
        answer = (resp.choices[0].message.content or "").strip()
    except Exception:  # network or API errors: the UI shows a retry message
        log.exception("field_help: ask failed")
        return FieldAnswer(answer="", redacted=redacted, error="llm_failed")
    return FieldAnswer(answer=answer, redacted=redacted)
