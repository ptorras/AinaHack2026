"""Fill overview (#69): the chat's opening guide for a form, instead of asking field by field.

The fill panel already lists every blank and takes the answers, so the agent only orients: which
fields are left, grouped (the whole address together), why each group is needed and which look
optional or not applicable. The LLM proposes the groups; code checks them (every pending field in
exactly one group) and writes the message, because the small model does not follow prompt rules
reliably. Input: field descriptors and statuses only, never values (D7).
"""

from __future__ import annotations

import json
import logging

from pydantic import BaseModel, Field, ValidationError

from app.schemas import FillContext, FillFieldState, FillFieldStatus, FillGroup, FillOverview

log = logging.getLogger(__name__)

MAX_GROUPS = 6
MAX_TITLE = 40
MAX_WHY = 140
OTHER = "Altres camps"
_OPEN = (FillFieldStatus.MISSING_VALUE, FillFieldStatus.UNMAPPED)

# (form ref, pending field ids) → overview. In memory, no personal data.
_CACHE: dict[tuple[str, tuple[str, ...]], FillOverview] = {}


class _Group(BaseModel):
    title: str
    why: str = ""
    field_ids: list[str] = Field(default_factory=list)


class _Out(BaseModel):
    groups: list[_Group] = Field(default_factory=list)
    optional: list[str] = Field(default_factory=list)


_SYSTEM = f"""Ajudes una persona a completar un formulari de l'administració catalana. Veus \
només la descripció dels camps que encara estan buits (etiqueta, context, tipus), mai dades \
personals.

Agrupa els camps en com a molt {MAX_GROUPS} blocs que tinguin sentit per a la persona (per \
exemple tota l'adreça junta, totes les dades bancàries juntes). Per a cada bloc:
- title: un nom curt en català (màxim 4 paraules), p. ex. "Adreça", "Dades bancàries".
- why: UNA frase curta en català planer que digui per què el formulari ho demana. No inventis \
requisits.
- field_ids: els identificadors dels camps del bloc. Cada camp en un sol bloc.

A "optional" posa els camps que semblen opcionals o que potser no s'apliquen a tothom (p. ex. \
"Fax", "A omplir per l'administració", "Representant", si n'hi ha). Si no és clar, no el posis.

Respon només amb un objecte JSON (sense text ni blocs de codi), com aquest exemple:
{{"groups": [{{"title": "Adreça", "why": "On t'han d'enviar les notificacions.", \
"field_ids": ["via", "cp"]}}], "optional": ["fax"]}}
"""


def pending(fill: FillContext) -> list[FillFieldState]:
    """The blanks the user still has to deal with: neither filled nor skipped."""
    return [f for f in fill.fields if f.status in _OPEN]


def _parse(text: str) -> _Out:
    text = text or ""
    start, end = text.find("{"), text.rfind("}")
    return _Out.model_validate_json(text[start : end + 1] if 0 <= start < end else text)


def _ask(fields: list[FillFieldState], procedure: str | None) -> _Out | None:
    from app.agents import llm

    payload = {
        "procediment": procedure or "",
        "camps": [
            f.model_dump(include={"field_id", "label", "field_type", "context"}, exclude_none=True)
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
            log.warning("fill_overview: invalid LLM output (attempt %d): %s", attempt + 1, e)
            messages = [
                *messages,
                {"role": "assistant", "content": content},
                {"role": "user", "content": f"JSON invàlid per a l'esquema: {e}. Torna-ho a provar."},
            ]
    return None


def _clean(text: str, limit: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _validate(out: _Out, fields: list[FillFieldState]) -> tuple[list[FillGroup], list[str]]:
    """Every pending field in exactly one group, in form order; unknown ids dropped."""
    order = {f.field_id: i for i, f in enumerate(fields)}
    seen: set[str] = set()
    groups: list[FillGroup] = []
    for g in out.groups:
        ids = [i for i in dict.fromkeys(g.field_ids) if i in order and i not in seen]
        title = _clean(g.title, MAX_TITLE)
        if not ids or not title:
            continue
        seen.update(ids)
        groups.append(FillGroup(title=title, why=_clean(g.why, MAX_WHY), field_ids=ids))
    if len(groups) > MAX_GROUPS:  # fold the tail into the last kept group
        extra = [i for g in groups[MAX_GROUPS - 1 :] for i in g.field_ids]
        groups = [*groups[: MAX_GROUPS - 1], FillGroup(title=OTHER, field_ids=extra)]
    rest = [f.field_id for f in fields if f.field_id not in seen]
    if rest:
        other = next((g for g in groups if g.title == OTHER), None)
        if other:
            other.field_ids.extend(rest)
        else:
            groups.append(FillGroup(title=OTHER, field_ids=rest))
    for g in groups:
        g.field_ids.sort(key=order.__getitem__)
    optional = [i for i in dict.fromkeys(out.optional) if i in order]
    return groups, optional


def _fallback(fields: list[FillFieldState]) -> list[FillGroup]:
    """Group by section (the field's context) in form order; one group if that gives too many."""
    groups: dict[str, list[str]] = {}
    for f in fields:
        title = _clean(f.context.split("\n")[0], MAX_TITLE) or OTHER
        groups.setdefault(title, []).append(f.field_id)
    if len(groups) > MAX_GROUPS:
        return [FillGroup(title="Camps per omplir", field_ids=[f.field_id for f in fields])]
    return [FillGroup(title=t, field_ids=ids) for t, ids in groups.items()]


def _message(groups: list[FillGroup], optional: list[str], labels: dict[str, str]) -> str:
    n = sum(len(g.field_ids) for g in groups)
    if n == 0:
        return (
            "Tots els camps del formulari ja tenen valor. Revisa'l i, quan estigui bé, dona el "
            "consentiment per emplenar-lo."
        )
    camps = "1 camp" if n == 1 else f"{n} camps"
    head = f"Falten {camps}" + (f" en {len(groups)} blocs" if len(groups) > 1 else "") + "."
    lines = [head + " Els pots omplir al panell o directament al formulari."]
    for g in groups:
        k = len(g.field_ids)
        why = f": {g.why}" if g.why else ""
        lines.append(f"• {g.title} ({k} {'camp' if k == 1 else 'camps'}){why}")
    if optional:
        names = ", ".join(labels.get(i) or i for i in optional[:8])
        more = f" i {len(optional) - 8} més" if len(optional) > 8 else ""
        lines.append(
            f"Potser no cal que omplis: {names}{more}. Si no t'afecten, marca'ls com a omesos."
        )
    lines.append("No escriguis les dades aquí al xat: posa-les al panell.")
    return "\n".join(lines)


def overview(fill: FillContext, procedure: str | None = None) -> FillOverview:
    """The opening guide for the open form. Never raises: falls back to grouping by section."""
    from app.config import get_settings

    fields = pending(fill)
    key = (fill.form.ref, tuple(f.field_id for f in fields))
    if key in _CACHE:
        return _CACHE[key]
    out: _Out | None = None
    if fields and get_settings().llm_api_key:
        try:
            out = _ask(fields, procedure)
        except Exception:  # network or API errors: the code fallback still guides
            log.exception("fill_overview: LLM call failed")
    if out is not None:
        groups, optional = _validate(out, fields)
    else:
        groups, optional = _fallback(fields), []
    labels = {f.field_id: f.label for f in fields}
    result = FillOverview(
        message=_message(groups, optional, labels), groups=groups, optional=optional
    )
    if out is not None or not fields:
        _CACHE[key] = result
    return result
