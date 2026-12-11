"""Mapping agent (D6): FormField[] + vault key metadata + taxonomy → FillPlan.

Inputs to the model: field labels/context/options and taxonomy + existing key metadata. No
values. Output is validated: unknown keys and fields are dropped. A deterministic exact-label
matcher runs first, so the LLM only handles the leftovers (cheaper and more predictable).

Candidate keys are the taxonomy plus every key already in the vault (so non-taxonomy keys work,
see #60). `FillPlan.items` holds every mapped field; `missing` holds the fields with no usable
value: unmapped ones, plus mapped ones whose key has no entry, no value, or an expired one. Those
stay in `items` too, so the fill dialog knows which key to ask for and store.

Model notes (spike #8): `llm.chat_model()` (prelude-9b, 8/8 fields, ~2 s) with
`reasoning_effort="none"`, JSON schema in the system prompt, Pydantic validation, one retry."""

from __future__ import annotations

import json
import logging
import re
import unicodedata
from dataclasses import dataclass
from datetime import date

from pydantic import BaseModel, Field, ValidationError

from app.schemas import FillPlan, FillPlanItem, FormField, FormRef, ValueType

log = logging.getLogger(__name__)

MIN_CONFIDENCE = 0.7

# Extra label (or field_id) spellings → key, for labels that don't equal a taxonomy description.
# Written naturally; normalised at import. Keep entries unambiguous: exact match only.
_SYNONYMS_RAW: dict[str, str] = {
    "nom": "identitat.nom",
    "nom de pila": "identitat.nom",
    "nombre": "identitat.nom",
    "cognom 1": "identitat.primer_cognom",
    "cognom1": "identitat.primer_cognom",
    "primer apellido": "identitat.primer_cognom",
    "cognom 2": "identitat.segon_cognom",
    "cognom2": "identitat.segon_cognom",
    "segundo apellido": "identitat.segon_cognom",
    "dni": "identitat.nif",
    "nif": "identitat.nif",
    "nie": "identitat.nif",
    "dni/nie": "identitat.nif",
    "dni/nif": "identitat.nif",
    "nif/nie": "identitat.nif",
    "dni/nif/nie": "identitat.nif",
    "document d'identitat": "identitat.nif",
    "passaport": "identitat.passaport",
    "data naixement": "identitat.data_naixement",
    "fecha de nacimiento": "identitat.data_naixement",
    "nacionalitat": "identitat.nacionalitat",
    "sexe": "identitat.sexe",
    "sexo": "identitat.sexe",
    "email": "contacte.correu_electronic",
    "e-mail": "contacte.correu_electronic",
    "correu electronic": "contacte.correu_electronic",
    "adreca electronica": "contacte.correu_electronic",
    "correo electronico": "contacte.correu_electronic",
    "telefon": "contacte.telefon",
    "telefon mobil": "contacte.telefon",
    "mobil": "contacte.telefon",
    "telefono": "contacte.telefon",
    "adreca": "adreca.via",
    "domicili": "adreca.via",
    "pis": "adreca.pis_porta",
    "cp": "adreca.codi_postal",
    "codigo postal": "adreca.codi_postal",
    "localitat": "adreca.municipi",
    "poblacio": "adreca.municipi",
    "provincia": "adreca.provincia",
    "pais": "adreca.pais",
    "naf": "seguretat_social.numero_afiliacio",
    "nuss": "seguretat_social.numero_afiliacio",
    "cip": "salut.cip",
    "iban": "banc.iban",
}


def _norm(s: str) -> str:
    """Lowercase, strip accents and punctuation, collapse spaces."""
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    return " ".join(re.sub(r"[^\w]+", " ", s).replace("_", " ").split())


_SYNONYMS = {_norm(k): v for k, v in _SYNONYMS_RAW.items()}


@dataclass(frozen=True)
class _Key:
    key: str
    description: str
    value_type: ValueType
    has_entry: bool


def _candidates() -> dict[str, _Key]:
    """Taxonomy ∪ vault keys. Metadata only, so this works while the vault is locked."""
    from app.vault import service as vault

    today = date.today()
    keys = {t.key: _Key(t.key, t.description, t.value_type, False) for t in vault.taxonomy()}
    for m in vault.list_keys():
        usable = m.has_value and (m.expires_at is None or m.expires_at >= today)
        prev = keys.get(m.key)
        keys[m.key] = _Key(
            m.key,
            m.description or (prev.description if prev else ""),
            m.value_type,
            usable or (prev.has_entry if prev else False),
        )
    return keys


def _compatible(field: FormField, value_type: ValueType) -> bool:
    if field.field_type == "file" or value_type == ValueType.FILE:
        return False
    if field.field_type == "checkbox":
        return value_type == ValueType.BOOLEAN
    if value_type == ValueType.BOOLEAN:
        return field.field_type in ("radio", "select")
    return True


def _match_exact(fields: list[FormField], keys: dict[str, _Key]) -> dict[str, str]:
    """field_id → key for labels (or ids) that equal a description or a synonym."""
    by_desc: dict[str, str | None] = {}
    for k in keys.values():
        d = _norm(k.description)
        if d:
            by_desc[d] = None if d in by_desc and by_desc[d] != k.key else k.key  # None: ambiguous
    out = {}
    for f in fields:
        for text in (f.label, f.field_id):
            n = _norm(text)
            key = by_desc.get(n) or _SYNONYMS.get(n)
            if key and key in keys and _compatible(f, keys[key].value_type):
                out[f.field_id] = key
                break
    return out


# --- LLM step -------------------------------------------------------------------------------


class _LlmItem(BaseModel):
    field_id: str
    vault_key: str | None = Field(None, description="A key from the list, or null if none fits")
    confidence: float = Field(1.0, description="0..1: how sure you are of this mapping")


class _LlmPlan(BaseModel):
    items: list[_LlmItem] = Field(default_factory=list)


_SYSTEM = """You map the fields of an administrative form (usually in Catalan or Spanish) to the keys \
of a personal data vault. You see only field descriptions and key descriptions, never data.

Rules:
- Return one item per field. Set vault_key only if the field clearly asks for exactly the data \
the key describes; otherwise set it to null. A wrong key is much worse than null.
- Use only vault_key values from the given list. Never invent keys.
- Many fields have no key: declarations, signatures, remarks, counts, vehicle or company data, \
data about other people. Use null for them.
- `context` is nearby text (section title, help text) and often tells whose data a field is.

Answer with one JSON object only (no prose, no code fences, do not repeat the input or a \
schema), shaped like this example:
{"items": [{"field_id": "nom", "vault_key": "identitat.nom", "confidence": 0.95}, \
{"field_id": "observacions", "vault_key": null, "confidence": 0.9}]}
"""


def _prompt(fields: list[FormField], keys: dict[str, _Key]) -> list[dict[str, str]]:
    payload = {
        "fields": [f.model_dump(exclude_none=True) for f in fields],
        "keys": [
            {"key": k.key, "description": k.description, "value_type": k.value_type.value}
            for k in keys.values()
        ],
    }
    return [
        {"role": "system", "content": _SYSTEM},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
    ]


def _parse(text: str) -> _LlmPlan:
    """Tolerates code fences and trailing tokens such as `</tool_call>`: the outermost {...}."""
    text = text or ""
    start, end = text.find("{"), text.rfind("}")
    return _LlmPlan.model_validate_json(text[start : end + 1] if 0 <= start < end else text)


def _ask_llm(fields: list[FormField], keys: dict[str, _Key]) -> _LlmPlan | None:
    from app.agents import llm

    messages = _prompt(fields, keys)
    for attempt in range(2):
        resp = llm.client().chat.completions.create(
            model=llm.chat_model(),
            messages=messages,
            temperature=0,
            reasoning_effort="none",
        )
        content = resp.choices[0].message.content or ""
        try:
            return _parse(content)
        except (ValidationError, ValueError) as e:
            log.warning("mapping: invalid LLM output (attempt %d): %s", attempt + 1, e)
            messages = [
                *messages,
                {"role": "assistant", "content": content},
                {"role": "user", "content": f"Invalid JSON for the schema: {e}. Answer again."},
            ]
    return None


LLM_BATCH = 25  # leftover fields per call, run in parallel: one call for 100 fields took ~18 s


def _match_llm(fields: list[FormField], keys: dict[str, _Key]) -> dict[str, tuple[str, float]]:
    from app.agents import llm
    from app.config import get_settings

    if not fields or not get_settings().llm_api_key:
        return {}

    def batch(chunk: list[FormField]) -> _LlmPlan | None:
        try:
            return _ask_llm(chunk, keys)
        except Exception:  # network or API errors: the deterministic plan still stands
            log.exception("mapping: LLM call failed")
            return None

    chunks = [fields[i : i + LLM_BATCH] for i in range(0, len(fields), LLM_BATCH)]
    items = [it for plan in llm.parallel_map(batch, chunks) if plan for it in plan.items]
    by_id = {f.field_id: f for f in fields}
    out: dict[str, tuple[str, float]] = {}
    for it in items:
        f, k = by_id.get(it.field_id), keys.get(it.vault_key)
        conf = min(max(it.confidence, 0.0), 1.0)
        if f is None or k is None or it.field_id in out:  # null, unknown or duplicate
            continue
        if conf < MIN_CONFIDENCE or not _compatible(f, k.value_type):
            continue
        out[it.field_id] = (it.vault_key, conf)
    return out


def propose_fill_plan(form: FormRef, fields: list[FormField]) -> FillPlan:
    keys = _candidates()
    exact = _match_exact(fields, keys)
    leftovers = [f for f in fields if f.field_id not in exact and f.field_type != "file"]
    guessed = _match_llm(leftovers, keys)

    items: list[FillPlanItem] = []
    missing: list[str] = []
    for f in fields:
        if f.field_id in exact:
            key, conf = exact[f.field_id], 1.0
        elif f.field_id in guessed:
            key, conf = guessed[f.field_id]
        else:
            missing.append(f.field_id)
            continue
        items.append(FillPlanItem(field_id=f.field_id, vault_key=key, confidence=conf))
        if not keys[key].has_entry:
            missing.append(f.field_id)
    return FillPlan(form=form, items=items, missing=missing)
