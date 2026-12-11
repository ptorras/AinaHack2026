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
    for attempt in range(2):
        resp = llm.client().chat.completions.create(
            model=llm.chat_model(), messages=messages, temperature=0, reasoning_effort="none"
        )
        content = resp.choices[0].message.content or ""
        try:
            return _parse(content)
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


_ASK_SYSTEM = """Ajudes una persona a omplir UN camp d'un formulari de l'administració catalana. \
Respon en català planer, breu (màxim 80 paraules), parlant de tu.

Regles:
- Parla només d'aquest camp i del tràmit; si et pregunten una altra cosa, digues-ho amablement.
- No demanis mai dades personals ni les repeteixis. Si en veus de substituïdes per [NIF], [IBAN], \
etc., és que s'han amagat per privadesa: no les necessites per respondre.
- La persona escriu el valor al panell d'emplenat, mai al xat.
- Si no n'estàs segur, digues-ho i recomana consultar la informació oficial del tràmit o \
l'organisme. No inventis requisits ni terminis."""

# Sent instead of a user question when the "?" opens (#80): the first, automatic help.
_INTRO = """Dona'm una ajuda breu sobre aquest camp (2 a 4 frases curtes): què demana en paraules \
senzilles, on puc trobar aquesta dada (per exemple, quin document), i el format si se sap. \
Acaba convidant-me a preguntar si tinc dubtes."""


def ask(q: FieldQuestion) -> FieldAnswer:
    """One answer about one field. The question and earlier turns are redacted first (D7).
    An empty question asks for the automatic first help shown when the "?" opens (#80)."""
    from app.agents import llm
    from app.config import get_settings

    question, redacted = redact(q.question) if q.question.strip() else (_INTRO, False)
    if not get_settings().llm_api_key:
        return FieldAnswer(answer="", redacted=redacted, error="llm_unavailable")
    f = q.field
    about = {
        "procediment": q.procedure_title or "",
        "camp": f.model_dump(
            include={"label", "field_type", "context", "options"}, exclude_none=True
        ),
        "explicacio": q.explanation or "",
    }
    messages = [
        {"role": "system", "content": _ASK_SYSTEM},
        {"role": "user", "content": "Camp: " + json.dumps(about, ensure_ascii=False)},
        {"role": "assistant", "content": "D'acord. Quina és la teva pregunta sobre aquest camp?"},
    ]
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
