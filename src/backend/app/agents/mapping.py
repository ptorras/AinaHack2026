"""Mapping agent (D6): FormField[] + the vault key catalogue → FillPlan.

Inputs to the model: field labels/context/options and key definitions (label, description). No
values. Output is validated: unknown keys and fields are dropped. Deterministic matchers run
first, so the LLM only handles the leftovers (cheaper and more predictable): template presets for
composite fields (#74: "Cognoms", split date, IBAN or floor and door boxes, a sex radio, the document
type, "Major d'edat"), then
the exact matcher (field label = a key's label, description or alias, Catalan or Spanish).
A field maps to a key or to a template over keys (app/forms/template.py); the LLM may answer
either, and its templates are validated like any other output. An LLM answer is kept only if the
field's label, context or id shares a meaningful word with the key (#173): the model otherwise fills
any date box with the birth date, the only date key. Fields whose context (section heading) says the
section is about someone else (the company, a representative, the second applicant, an animal,
children) get nothing from the vault (#129, #136): the vault holds only the user's data.

Candidate keys are the whole catalogue (#84): seed keys and every key defined since. `FillPlan.items` holds every mapped field; `missing` holds the fields with no usable
value: unmapped ones, plus mapped ones whose key has no entry, no value, or an expired one. Those
stay in `items` too, so the fill dialog knows which key to ask for and store.

Model notes (spike #8): `llm.chat_model()` (prelude-9b, 8/8 fields, ~2 s) with
`reasoning_effort="none"`, JSON schema in the system prompt, Pydantic validation, one retry."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from datetime import date

from pydantic import BaseModel, Field, ValidationError

from app.forms import template as tpl
from app.schemas import FillPlan, FillPlanItem, FormField, FormRef, ValueType
from app.vault.keys import normalise

log = logging.getLogger(__name__)

MIN_CONFIDENCE = 0.7

_norm = normalise  # lower case, no accents or punctuation, collapsed spaces


@dataclass(frozen=True)
class _Key:
    key: str
    label: str
    description: str
    value_type: ValueType
    has_entry: bool
    names: frozenset[str] = frozenset()  # normalised label, description and aliases
    words: frozenset[str] = frozenset()  # meaningful words of the label, aliases and key name (#173)


def _candidates() -> dict[str, _Key]:
    """The key catalogue (#84): every active definition, with or without an entry. Metadata
    only, so this works while the vault is locked."""
    from app.vault import catalog
    from app.vault import service as vault

    today = date.today()
    usable = {
        m.key for m in vault.list_keys()
        if m.has_value and (m.expires_at is None or m.expires_at >= today)
    }
    return {
        d.key: _Key(
            d.key, d.label, d.description, d.value_type, d.key in usable,
            frozenset(n for n in map(_norm, (d.label, d.description, *d.aliases)) if n),
            # Not the description: it is too broad ("Adreça" mentions the street name and number).
            _words(d.label, *d.aliases, d.key.split(".", 1)[-1]),
        )
        for d in catalog.catalog()
    }


# --- Evidence for LLM answers (#173) -----------------------------------------------------------
# Words that say nothing about which datum a field asks for on their own: "Data d'ingrés" shares
# only "data" with "Data de naixement".
_GENERIC = frozenset({
    "a", "al", "amb", "con", "d", "de", "del", "dades", "datos", "data", "el", "els", "en",
    "fecha", "i", "l", "la", "las", "les", "lo", "los", "n", "no", "nr", "num", "numero", "o",
    "per", "por", "para", "persona", "sollicitant", "solicitante", "interessat", "interessada",
    "codi", "codigo", "tipus", "tipo", "u", "y",
})


def _words(*texts: str) -> frozenset[str]:
    return frozenset(w for t in texts for w in _norm(t).split() if w not in _GENERIC and not w.isdigit())


def _same_word(a: str, b: str) -> bool:
    """Equal, or sharing the first five letters when both are that long ("electrònica" and
    "electrònic", "telèfon" and "teléfono")."""
    return a == b or (len(a) >= 5 and len(b) >= 5 and a[:5] == b[:5])


def _supported(f: FormField, key: _Key, with_context: bool = True) -> bool:
    """Whether the field's label, context or id shares a meaningful word with the key. A PDF's
    context is its section heading ("C) Canvi de domicili"), which would support any key of the
    section, so it counts only for web forms, where it is the field's own help text."""
    texts = (f.label, f.context, f.field_id) if with_context else (f.label, f.field_id)
    return any(_same_word(w, k) for w in _words(*texts) for k in key.words)


# --- Whose section (#129, #136) -------------------------------------------------------------
# Checked in order on the normalised context. A representative section is always someone else's:
# the vault cannot tell whether the user is the applicant or acts for them, and null beats a
# wrong answer. "Propietari ... de l'animal" is the user (the applicant words come before "animal").
_OTHER_ALWAYS = ("segona persona", "representant", "en nom de", "empresa", "centre de treball")
_APPLICANT = ("sollicitant", "solicitante", "propietari", "propietaria", "titular", "denunciant",
              "interposa", "interessat", "interessada")
_OTHER = ("animal", "fill", "filla", "fills", "filles", "infant", "infants", "menor", "menors", "conjuge",
          "membres", "cooperativa", "societat", "entitat")
_NOT_OTHER = ("entitat bancaria", "entitat financera")  # the user's bank, in a bank section


def _section_words(context: str) -> str:
    # "sol·licitant" and "soŀlicitant" → "sollicitant", padded for whole-phrase matches.
    return f" {_norm(context.replace('ŀ', 'l').replace('·', ''))} "


def someone_else(context: str) -> bool:
    """Whether a field's context says its section asks for someone else's data. Only the section
    part is read (before the first " · "): the rest is help text ("Inclou fills menors de 18 anys").
    A nested heading ("… segona persona sol·licitant › Adreça") is read from the inside out: the
    first part that says whose data it is decides."""
    for part in reversed(context.split(" · ", 1)[0].split(" › ")):
        verdict = _whose(_section_words(part))
        if verdict is not None:
            return verdict
    return False


def _whose(text: str) -> bool | None:
    """True: someone else's section; False: the user's; None: the heading does not say."""

    def has(phrases: tuple[str, ...]) -> bool:
        return any(f" {p} " in text for p in phrases)

    if has(_OTHER_ALWAYS):
        return True
    if has(_APPLICANT):
        return False
    for p in _NOT_OTHER:
        text = text.replace(f" {p} ", " ")
    return True if has(_OTHER) else None


def _compatible(field: FormField, value_type: ValueType) -> bool:
    if field.field_type == "file" or value_type == ValueType.FILE:
        return False
    if field.field_type == "checkbox":
        return value_type == ValueType.BOOLEAN
    if value_type == ValueType.BOOLEAN:
        return field.field_type in ("radio", "select")
    return True


def _match_exact(fields: list[FormField], keys: dict[str, _Key]) -> dict[str, str]:
    """field_id → key for labels (or ids) that equal a key's label, description or alias."""
    by_name: dict[str, str | None] = {}
    for k in keys.values():
        for n in k.names:
            by_name[n] = None if n in by_name and by_name[n] != k.key else k.key  # None: ambiguous
    out = {}
    for f in fields:
        for text in (f.label, f.field_id):
            key = by_name.get(_norm(text))
            if key and key in keys and _compatible(f, keys[key].value_type):
                out[f.field_id] = key
                break
    return out


# --- Templates for composite fields (#74) ---------------------------------------------------
# Deterministic presets, run before the exact matcher and the LLM. Matched on the normalised label;
# the split-box presets also need the field's context (a "Dia" box only means the day of birth in a
# birth-date section). Only templates whose keys are in the catalogue are used.

_NAME = "{identitat.nom} {identitat.primer_cognom} {identitat.segon_cognom?}"
_SURNAMES = "{identitat.primer_cognom} {identitat.segon_cognom?}"
_DOC_TYPE = "{identitat.nif|doc_type}"
_DOC_NUMBER = "{identitat.nif}"

_TEMPLATE_SYNONYMS: dict[str, str] = {
    **dict.fromkeys(("cognoms", "apellidos", "cognoms de la persona sol licitant"), _SURNAMES),
    **dict.fromkeys(
        ("nom i cognoms", "nom complet", "nombre y apellidos", "nombre completo", "nom i cognoms o rao social"),
        _NAME,
    ),
    **dict.fromkeys(("lloc i data", "lugar y fecha", "lloc data"), "{adreca.municipi}, {today|date:%d/%m/%Y}"),
    **dict.fromkeys(
        ("tipus d identificacio", "tipus identificacio", "tipus de document", "tipus de document d identitat",
         "tipo de documento", "tipo de identificacion", "tipus de document identificatiu"),
        _DOC_TYPE,
    ),
    **dict.fromkeys(
        ("num d identificacio", "numero d identificacio", "num identificacio", "numero identificacio",
         "num de document", "numero de document", "num document", "numero de documento",
         "num de identificacion", "numero de identificacion", "numero identificador del document",
         "numero identificador del document lletra", "document d identitat", "dni nie", "nif nie",
         "dni nif nie"),
        _DOC_NUMBER,
    ),
    # Only explicit signing dates: a bare "Data" box may be any date (null beats a wrong answer).
    **dict.fromkeys(("data de signatura", "data de la sol licitud", "fecha de firma"), "{today|date:%d/%m/%Y}"),
}
_DATE_PARTS = {"dia": "day", "dd": "day", "mes": "month", "mm": "month", "any": "year", "aaaa": "year", "ano": "year"}
_BIRTH = ("naixement", "nacimiento")
_IBAN_PARTS = {
    "entitat": "entity", "entidad": "entity", "oficina": "office", "sucursal": "office",
    "dc": "dc", "digit de control": "dc", "digits de control": "dc", "digito de control": "dc",
    "compte": "account", "num de compte": "account", "numero de compte": "account",
    "cuenta": "account", "numero de cuenta": "account",
}
_BANK = ("iban", "bancari", "bancaria", "banc", "compte", "cuenta")
_PIS_PORTA_PARTS = {"pis": "pis", "piso": "pis", "porta": "porta", "puerta": "porta"}
_ADULT = ("major d edat", "majoria d edat", "mayor de edad", "soc major d edat", "es major d edat")
_SEX_LABELS = ("sexe", "sexo", "genere", "genero")
# The vault's sexe value (free text) → which option group it belongs to. Single letters are only
# read on the form's side, and M is left out: Mujer or Masculí.
_FEMALE = ("dona", "mujer", "femeni", "femenino", "femella", "f", "d")
_MALE = ("home", "hombre", "masculi", "masculino", "h", "v")
_VAULT_FEMALE = ("Dona", "Mujer", "Femení", "Femenino")
_VAULT_MALE = ("Home", "Hombre", "Masculí", "Masculino")


def _doc_type_map(options: list[str]) -> str | None:
    """`{identitat.nif|doc_type}` onto this form's options ("DNI/NIF", "NIE"), or None if no
    option is the DNI. An NIE with two NIE options (comunitari or not) is left unmapped."""
    words = {o: set(_norm(o).split()) for o in options}
    dni = [o for o, w in words.items() if "dni" in w and "nie" not in w]
    nie = [o for o, w in words.items() if "nie" in w and "dni" not in w]
    if len(dni) != 1 or any(c in o for o in (*dni, *nie) for c in ",=:|{}"):
        return None
    if _norm(dni[0]) == "dni" and len(nie) == 1 and _norm(nie[0]) == "nie":
        return _DOC_TYPE
    pairs = [f"DNI={dni[0]}"] + ([f"NIE={nie[0]}"] if len(nie) == 1 else [])
    return "{identitat.nif|doc_type|map:" + ",".join(pairs) + "}"


def _sex_map(options: list[str]) -> str | None:
    """`{identitat.sexe|map:...}` onto this form's options, or None if they are not a sex choice."""
    fem = [o for o in options if _norm(o) in _FEMALE]
    male = [o for o in options if _norm(o) in _MALE]
    if len(fem) != 1 or len(male) != 1 or any(c in o for o in (*fem, *male) for c in ",=:|{}"):
        return None
    pairs = [f"{v}={fem[0]}" for v in _VAULT_FEMALE] + [f"{v}={male[0]}" for v in _VAULT_MALE]
    return "{identitat.sexe|map:" + ",".join(pairs) + "}"


# Split boxes only count as such next to their siblings: a lone "Compte" box in a bank section
# most likely wants the whole IBAN, not its last ten digits, and a lone "Pis" box the floor and door.
_MIN_PARTS = {"date": 2, "iban": 3, "pis_porta": 2}
# Groups filled once: the first box in the form is the applicant's. Repeats with the same label
# (another member's document, #173) are left for the user, and the model is not asked about them.
_ONCE = ("doc_type", "doc_number")


def _preset_label(f: FormField) -> str:
    """The normalised label; a field labelled by its id loses the trailing number
    (`tipus_identificacio1586` → `tipus identificacio`)."""
    label = _norm(f.label)
    if not label or label == _norm(f.field_id):
        label = _norm(re.sub(r"\d+$", "", f.field_id))
    return label


def _preset(f: FormField) -> tuple[str, str | None] | None:
    """(template, split-box group or None) for this field, from its label and context."""
    label, ctx = _preset_label(f), _norm(f.context)
    if f.field_type in ("radio", "select") and f.options and label in _SEX_LABELS:
        source = _sex_map(f.options)
        return (source, None) if source else None
    if f.field_type == "checkbox":
        return ("{identitat.data_naixement|is_adult}", None) if label in _ADULT else None
    if label in _DATE_PARTS and any(w in ctx or w in label for w in _BIRTH):
        return f"{{identitat.data_naixement|{_DATE_PARTS[label]}}}", "date"
    if label in _IBAN_PARTS and any(w in ctx for w in _BANK):
        return f"{{banc.iban|iban:{_IBAN_PARTS[label]}}}", "iban"
    if label in _PIS_PORTA_PARTS:
        return f"{{adreca.pis_porta|pis_porta:{_PIS_PORTA_PARTS[label]}}}", "pis_porta"
    source = _TEMPLATE_SYNONYMS.get(label)
    if not source and label.startswith(("nom i cognoms ", "nombre y apellidos ")) and not someone_else(f.label):
        source = _NAME  # "Nom i cognoms de qui denuncia" (a label naming someone else is not the user)
    if not source or ("{today" in source and any(w in ctx for w in _BIRTH)):
        return None  # a "Data" box in a birth-date section is not today's date
    if source == _DOC_TYPE:
        if f.field_type in ("radio", "select") and f.options and not (source := _doc_type_map(f.options)):
            return None
        return source, "doc_type"
    return source, "doc_number" if source == _DOC_NUMBER else None


def _fits(f: FormField, t: tpl.Template, keys: dict[str, _Key]) -> bool:
    """Whether a valid template can fill this field: checkboxes need a boolean result, and
    a doc_type result must be one of the field's options when it has any."""
    if f.field_type == "file":
        return False
    if f.field_type == "checkbox":
        return t.is_boolean or (t.single_key is not None and _compatible(f, keys[t.single_key].value_type))
    if f.options and any(fl.name == "doc_type" for s in t.slots for fl in s.filters):
        opts = {_norm(o) for o in f.options}
        last = t.slots[-1].filters[-1]
        if last.name == "map":  # a mapped doc_type: every target must be an option
            return all(_norm(v) in opts for v in tpl.map_targets(last.args[0]))
        return {"dni", "nie"} <= opts
    return True


def _check_template(f: FormField, source: str, keys: dict[str, _Key]) -> tpl.Template | None:
    try:
        t = tpl.validate(source, keys)
    except tpl.TemplateError as e:
        log.info("mapping: template for %s dropped: %s", f.field_id, e)
        return None
    return t if _fits(f, t, keys) else None


def _match_templates(fields: list[FormField], keys: dict[str, _Key]) -> tuple[dict[str, str], set[str]]:
    """field_id → template from the deterministic presets, and the repeats of a fill-once group
    (left for the user)."""
    found = {f.field_id: (f, p) for f in fields if (p := _preset(f))}
    parts: dict[str, set[str]] = {}
    for _, (source, group) in found.values():
        if group:
            parts.setdefault(group, set()).add(source)
    out: dict[str, str] = {}
    seen: set[str] = set()
    repeats: set[str] = set()
    for fid, (f, (source, group)) in found.items():
        if group in _ONCE:
            if group in seen:
                repeats.add(fid)
                continue
            seen.add(group)
        elif group and len(parts[group]) < _MIN_PARTS[group]:
            continue
        if t := _check_template(f, source, keys):
            out[fid] = t.source
    return out, repeats


# --- LLM step -------------------------------------------------------------------------------


class _LlmItem(BaseModel):
    field_id: str
    vault_key: str | None = Field(None, description="A key from the list, or null if none fits")
    template: str | None = Field(None, description="Instead of vault_key: a template over keys (#74)")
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
- If a field needs several keys, part of one, or a reformatted value, set `template` instead of \
vault_key. A template is text with {key} slots: {key?} marks a key that may be absent, and \
filters follow a |. Filters: upper, lower, title, strip, digits, nospace, slice:a:b, \
date:%d/%m/%Y, day, month, year, age, is_adult, map:A=X,B=Y (vault value → form option), \
doc_type (DNI or NIE from the NIF), iban:entity|office|dc|account, pis_porta:pis|porta (floor \
or door from "3r 2a"). {today} is today's date. \
Examples: {identitat.primer_cognom} {identitat.segon_cognom?} · {identitat.data_naixement|year} \
· {banc.iban|iban:office} · {adreca.municipi}, {today|date:%d/%m/%Y} · \
{identitat.data_naixement|is_adult} (for a "major d'edat" checkbox). \
Use a template only when it clearly fits; null is still better than a wrong answer.

Answer with one JSON object only (no prose, no code fences, do not repeat the input or a \
schema), shaped like this example:
{"items": [{"field_id": "nom", "vault_key": "identitat.nom", "confidence": 0.95}, \
{"field_id": "cognoms", "template": "{identitat.primer_cognom} {identitat.segon_cognom?}", \
"confidence": 0.9}, {"field_id": "observacions", "vault_key": null, "confidence": 0.9}]}
"""


# Web forms (GenCat's AEM pages) have field ids like guideContainer-rootPanel-panel_1287153993-…
# ___widget: ~100 characters, many differing only in a number. Copying them back made the model
# slow (most of the output was ids) and, at temperature 0, loop on one item until cut off. Such a
# batch goes to the LLM with short aliases (f1, f2…) instead, translated back on the way in.
ALIAS_OVER = 32  # ids longer than this: the whole batch is aliased
# A sane answer is one short item per field; a loop runs to the cap and ends in seconds, not at the
# timeout. Items with a template are the longest, ~40 tokens with an alias.
OUT_TOKENS_PER_FIELD = 60
OUT_TOKENS_BASE = 200


def _aliases(fields: list[FormField]) -> dict[str, str]:
    """alias → field_id when the batch has long ids, else {} (the ids are sent as they are)."""
    if all(len(f.field_id) <= ALIAS_OVER for f in fields):
        return {}
    return {f"f{i}": f.field_id for i, f in enumerate(fields, 1)}


def _prompt(fields: list[FormField], keys: dict[str, _Key], aliases: dict[str, str] | None = None) -> list[dict[str, str]]:
    alias_of = {fid: a for a, fid in (aliases or {}).items()}
    payload = {
        "fields": [
            {**f.model_dump(exclude_none=True), "field_id": alias_of.get(f.field_id, f.field_id)} for f in fields
        ],
        "keys": [
            {"key": k.key, "label": k.label, "description": k.description, "value_type": k.value_type.value}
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

    aliases = _aliases(fields)

    def parse(text: str) -> _LlmPlan:
        plan = _parse(text)
        if aliases:  # back to the real ids; an id that is no alias matches no field and is dropped
            for it in plan.items:
                it.field_id = aliases.get(it.field_id, "")
        return plan

    messages = _prompt(fields, keys, aliases)
    key = llm.prompt_key(llm.chat_model(), messages)
    if (hit := llm.cached_answer(key)) is not None:
        try:
            return parse(hit)
        except (ValidationError, ValueError):
            pass  # an answer an older parser accepted: ask again
    for attempt in range(2):
        resp = llm.client().chat.completions.create(
            model=llm.chat_model(),
            messages=messages,
            temperature=0,
            reasoning_effort="none",
            max_tokens=OUT_TOKENS_BASE + OUT_TOKENS_PER_FIELD * len(fields),
            timeout=llm.PANEL_TIMEOUT_S,
        )
        choice = resp.choices[0]
        content = choice.message.content or ""
        if getattr(choice, "finish_reason", None) == "length":
            # Cut off at the cap: the model was looping. Asking again gets the same loop.
            log.warning("mapping: LLM answer cut off at the token cap (%d fields)", len(fields))
            return None
        try:
            out = parse(content)
        except (ValidationError, ValueError) as e:
            log.warning("mapping: invalid LLM output (attempt %d): %s", attempt + 1, e)
            messages = [
                *messages,
                {"role": "assistant", "content": content},
                {"role": "user", "content": f"Invalid JSON for the schema: {e}. Answer again."},
            ]
        else:
            llm.remember_answer(key, content)
            return out
    return None


LLM_BATCH = 25  # leftover fields per call, run in parallel: one call for 100 fields took ~18 s


def _match_llm(
    fields: list[FormField], keys: dict[str, _Key], with_context: bool = True
) -> dict[str, tuple[str, float]]:
    """field_id → (template source, confidence). A plain key comes back as "{key}".
    `with_context`: whether the fields' context counts as evidence (web forms, not PDFs)."""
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
        f = by_id.get(it.field_id)
        conf = min(max(it.confidence, 0.0), 1.0)
        if f is None or it.field_id in out or conf < MIN_CONFIDENCE:  # unknown, duplicate, unsure
            continue
        if it.template:
            t = _check_template(f, it.template, keys)
            if t is not None and any(_supported(f, keys[k], with_context) for k in t.keys):
                out[it.field_id] = (t.source, conf)
            elif t is not None:
                log.info("mapping: %s → %s dropped: the label gives no evidence", f.field_id, t.source)
            continue
        k = keys.get(it.vault_key)
        if k is None or not _compatible(f, k.value_type):  # null or unknown key
            continue
        if not _supported(f, k, with_context):  # e.g. "Data d'ingrés" → the birth date (#173)
            log.info("mapping: %s → %s dropped: the label gives no evidence", f.field_id, k.key)
            continue
        out[it.field_id] = ("{" + k.key + "}", conf)
    return out


def propose_fill_plan(form: FormRef, fields: list[FormField]) -> FillPlan:
    keys = _candidates()
    others = {f.field_id for f in fields if f.context and someone_else(f.context)}
    for section in dict.fromkeys(f.context for f in fields if f.field_id in others):
        log.info("mapping: section %r is about someone else: left for the user", section[:80])
    own = [f for f in fields if f.field_id not in others]
    presets, repeats = _match_templates(own, keys)
    chosen: dict[str, tuple[str, float]] = {f: (t, 1.0) for f, t in presets.items()}
    rest = [f for f in own if f.field_id not in chosen and f.field_id not in repeats]
    chosen |= {f: ("{" + k + "}", 1.0) for f, k in _match_exact(rest, keys).items()}
    leftovers = [f for f in rest if f.field_id not in chosen and f.field_type != "file"]
    chosen |= _match_llm(leftovers, keys, with_context=form.kind != "pdf")

    items: list[FillPlanItem] = []
    missing: list[str] = []
    missing_keys: dict[str, list[str]] = {}
    for f in fields:
        if f.field_id not in chosen:
            missing.append(f.field_id)
            continue
        source, conf = chosen[f.field_id]
        item = FillPlanItem(field_id=f.field_id, template=source, confidence=conf)
        items.append(item)
        t = tpl.parse(source)
        absent = [k for k in t.keys if not keys[k].has_entry]
        if absent:
            missing_keys[f.field_id] = absent
        if any(k in absent for k in t.required_keys):
            missing.append(f.field_id)
    return FillPlan(form=form, items=items, missing=missing, missing_keys=missing_keys)
