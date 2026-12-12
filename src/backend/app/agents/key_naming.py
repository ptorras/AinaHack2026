"""Key-naming agent (#86, design/backend/vault-keys.md §3–§5, search.md "Pipeline" step 5).

A Catalan description of a piece of personal data → `reuse | new | ask`, plus a proposed
definition on `new` and `ask`. Nothing is saved: the user confirms in the Vault tab.

1. **Retrieve**: the 5 closest keys (`search_keys`), filtered by value type. An exact alias
   match is `reuse` with no model call.
2. **Decide**: `catdecide-1` picks among the candidates' labels plus "Cap d'aquestes" and
   returns probabilities (a markdown table through /chat/completions). Thresholds:
   a key with p ≥ REUSE_P → reuse; "Cap d'aquestes" with p ≥ NEW_P → new; otherwise ask, with
   the keys whose p ≥ ASK_P. Fallbacks: the chat model with JSON, then `ask` over the top
   candidates (never a guessed `reuse`).
3. **Generate** (new, ask): the chat model writes namespace, name, label, description, value
   type and ca/es aliases. Validated (naming rules, metadata lint, id collisions) with one retry;
   without the model, a slug of the description under `altres`.

No model sees a value: the request carries only the description, and every prompt is built
from it and from key metadata.
"""

import logging
import re

from pydantic import BaseModel, Field, ValidationError

from app.schemas import KeyCandidate, KeySuggestion, KeySuggestRequest, ValueType, VaultKeyCreate
from app.vault import catalog, lint
from app.vault.key_search import search_keys
from app.vault.keys import NAMESPACES

log = logging.getLogger(__name__)

NONE_OPTION = "Cap d'aquestes"
QUESTION = "Quina d'aquestes dades personals descriu el text?"
REUSE_P, NEW_P, ASK_P = 0.90, 0.60, 0.15
TOP_K = 5
ASK_FALLBACK = 3  # candidates offered when no model could decide
DECIDE_TIMEOUT_S = 15.0
GENERATE_TIMEOUT_S = 60.0
FALLBACK_NAME_WORDS = 5


# --- decide -------------------------------------------------------------------------------------


def _options(candidates: list[KeyCandidate]) -> dict[str, str]:
    """Option text → key. Duplicate labels get the id appended so each option is unique."""
    out: dict[str, str] = {}
    for c in candidates:
        text = c.label.replace(";", ",").strip()
        out[f"{text} ({c.key})" if text in out or text == NONE_OPTION else text] = c.key
    return out


_ROW = re.compile(r"^\|\s*(.+?)\s*\|\s*([\d.,]+)\s*%\s*\|\s*$")


def parse_table(text: str, options: dict[str, str]) -> dict[str, float] | None:
    """`| Opció | NN.N % |` rows → {key or "none": p}. None when no row names an option."""
    probs: dict[str, float] = {}
    by_norm = {o.casefold(): k for o, k in options.items()} | {NONE_OPTION.casefold(): "none"}
    for line in (text or "").splitlines():
        m = _ROW.match(line.strip())
        if m and (key := by_norm.get(m.group(1).strip("* ").casefold())) is not None:
            probs[key] = round(float(m.group(2).replace(",", ".")) / 100, 4)
    return probs or None


def _decide_with_decision_model(description: str, options: dict[str, str]) -> dict[str, float] | None:
    from app.agents import llm
    from app.config import get_settings

    model = get_settings().decision_model
    if not model:
        return None
    prompt = f"Text: {description}\nPregunta: {QUESTION}\nOpcions: " + "; ".join([*options, NONE_OPTION])
    resp = llm.client().chat.completions.create(
        model=model, messages=[{"role": "user", "content": prompt}], temperature=0, timeout=DECIDE_TIMEOUT_S
    )
    return parse_table(resp.choices[0].message.content or "", options)


_DECIDE_SYSTEM = (
    "Ets un classificador. Reps la descripció d'una dada personal i una llista numerada de dades "
    "que ja existeixen. Digues si la descripció és la mateixa dada que una de la llista. Respon "
    'només amb JSON: {"choice": <número de l\'opció, o 0 si cap no és la mateixa dada>, '
    '"confidence": <entre 0 i 1>}. Si dubtes, dona una confiança baixa.'
)


class _Choice(BaseModel):
    choice: int
    confidence: float = Field(..., ge=0, le=1)


def _json_object(text: str) -> str:
    """The outermost {...}: tolerates code fences and trailing tokens."""
    text = text or ""
    start, end = text.find("{"), text.rfind("}")
    return text[start : end + 1] if 0 <= start < end else text


def _decide_with_chat_model(description: str, options: dict[str, str]) -> dict[str, float] | None:
    from app.agents import llm

    keys = list(options.values())
    listing = "\n".join(f"{n}. {o}" for n, o in enumerate(options, 1))
    resp = llm.client().chat.completions.create(
        model=llm.chat_model(),
        messages=[{"role": "system", "content": _DECIDE_SYSTEM},
                  {"role": "user", "content": f"Descripció: {description}\nOpcions:\n{listing}"}],
        temperature=0, reasoning_effort="none", timeout=DECIDE_TIMEOUT_S,
    )
    try:
        choice = _Choice.model_validate_json(_json_object(resp.choices[0].message.content or ""))
    except (ValidationError, ValueError):
        return None
    if not 0 <= choice.choice <= len(keys):
        return None
    picked = "none" if choice.choice == 0 else keys[choice.choice - 1]
    return {picked: choice.confidence}


def _llm_ready() -> bool:
    from app.config import get_settings

    return bool(get_settings().llm_api_key)


def decide(description: str, candidates: list[KeyCandidate]) -> tuple[dict[str, float] | None, str]:
    """({key or "none": p}, decided_by). (None, "fallback") when no model answered."""
    if not _llm_ready():
        return None, "fallback"
    options = _options(candidates)
    for name, stage in (("decision_model", _decide_with_decision_model), ("chat_model", _decide_with_chat_model)):
        try:
            probs = stage(description, options)
        except Exception:  # network or API errors: try the next stage
            log.exception("key naming: %s failed", name)
            continue
        if probs:
            return probs, name
        log.warning("key naming: %s gave no usable answer", name)
    return None, "fallback"


def apply_thresholds(probs: dict[str, float]) -> tuple[str, list[str]]:
    """(decision, candidate keys). Candidates: the reused key, or the plausible ones for ask."""
    best = max(probs, key=probs.__getitem__)
    keys = sorted((k for k in probs if k != "none"), key=probs.__getitem__, reverse=True)
    if best != "none" and probs[best] >= REUSE_P:
        return "reuse", [best]
    if best == "none" and probs[best] >= NEW_P:
        return "new", []
    plausible = [k for k in keys if probs[k] >= ASK_P]
    return "ask", plausible or keys[:1]


# --- generate -----------------------------------------------------------------------------------


_GENERATE_SYSTEM = (
    "Defineixes camps d'un dipòsit de dades personals en català. Reps la descripció d'una dada "
    "(mai el seu valor). Respon només amb JSON:\n"
    '{"namespace": <un de: ' + ", ".join(NAMESPACES) + '>, '
    '"name": <2 a 4 paraules catalanes que identifiquin la dada>, '
    '"label": <etiqueta curta en català, com en un formulari>, '
    '"description": <una frase precisa en català que descrigui la dada, sense cap valor concret>, '
    '"value_type": <string, number, date o boolean>, '
    '"aliases": <fins a 6 sinònims catalans i equivalents castellans>}\n'
    "Fes servir `altres` només si cap altre espai no encaixa."
)


class _Generated(BaseModel):
    namespace: str
    name: str
    label: str
    description: str = ""
    value_type: ValueType = ValueType.STRING
    aliases: list[str] = Field(default_factory=list)


def validate_proposal(spec: VaultKeyCreate) -> str | None:
    """Why a proposal can't be offered as is: values in the text. Naming rules are checked by
    VaultKeyCreate itself; id collisions are handled by the caller (they become `ask`)."""
    return lint.problem({"etiqueta": spec.label, "descripció": spec.description,
                         **{f"àlies {n + 1}": a for n, a in enumerate(spec.aliases)}})


def _generate_with_chat_model(description: str, value_type: ValueType | None) -> VaultKeyCreate | None:
    from app.agents import llm

    user = f"Descripció: {description}" + (f"\nTipus de valor: {value_type.value}" if value_type else "")
    messages = [{"role": "system", "content": _GENERATE_SYSTEM}, {"role": "user", "content": user}]
    for attempt in range(2):
        resp = llm.client().chat.completions.create(
            model=llm.chat_model(), messages=messages, temperature=0, reasoning_effort="none",
            timeout=GENERATE_TIMEOUT_S,
        )
        content = resp.choices[0].message.content or ""
        try:
            raw = _Generated.model_validate_json(_json_object(content))
            if value_type is not None:
                raw.value_type = value_type
            if raw.value_type == ValueType.FILE:
                raw.value_type = ValueType.STRING
            spec = VaultKeyCreate(**raw.model_dump())
            error = validate_proposal(spec)
        except (ValidationError, ValueError) as e:
            error = str(e)
        else:
            if error is None:
                return spec
        log.warning("key naming: invalid proposal (attempt %d): %s", attempt + 1, error)
        messages = [*messages, {"role": "assistant", "content": content},
                    {"role": "user", "content": f"La proposta no és vàlida: {error}. Torna-hi."}]
    return None


def fallback_proposal(description: str, value_type: ValueType | None) -> VaultKeyCreate:
    """No model: a slug of the description under `altres`, for the user to edit."""
    text = " ".join(description.split())
    label = text if len(text) <= 60 else text[:60].rsplit(" ", 1)[0]
    words = re.findall(r"\w+", label)[: FALLBACK_NAME_WORDS + 3]
    try:
        return VaultKeyCreate(namespace="altres", name=" ".join(words), label=label,
                              description=text, value_type=value_type or ValueType.STRING)
    except ValidationError:  # nothing usable in the text (only stop words or digits)
        return VaultKeyCreate(namespace="altres", name="dada", label=label or "Dada",
                              description=text, value_type=value_type or ValueType.STRING)


def generate(description: str, value_type: ValueType | None) -> tuple[VaultKeyCreate, str]:
    if _llm_ready():
        try:
            if (spec := _generate_with_chat_model(description, value_type)) is not None:
                return spec, "chat_model"
        except Exception:
            log.exception("key naming: generation failed")
    return fallback_proposal(description, value_type), "slug"


# --- the agent ----------------------------------------------------------------------------------


def suggest(req: KeySuggestRequest) -> KeySuggestion:
    """Raises catalog.MetadataLeak when the description looks like it holds a value: nothing is
    sent to any model then."""
    s = _suggest(req)
    log.info("key naming: %s %s (decided by %s%s)", s.decision, s.key or (s.new.key if s.new else "-"),
             s.decided_by, f", proposal by {s.generated_by}" if s.generated_by else "")
    return s


def _suggest(req: KeySuggestRequest) -> KeySuggestion:
    description = " ".join(req.description.split())
    if (problem := lint.problem({"descripció": description})) is not None:
        raise catalog.MetadataLeak(problem)

    types = {req.value_type} if req.value_type else None
    found = search_keys(description, TOP_K, value_types=types)
    by_key = {c.key: c for c in found}

    if found and found[0].exact:
        return KeySuggestion(decision="reuse", key=found[0].key, candidates=[found[0]], decided_by="exact")

    if not found:
        decision, keys, probs, decided_by = "new", [], {}, "empty"
    else:
        probs, decided_by = decide(description, found)
        if probs is None:
            decision, keys, probs = "ask", [c.key for c in found[:ASK_FALLBACK]], {}
        else:
            decision, keys = apply_thresholds(probs)

    if decision == "reuse":
        return KeySuggestion(decision="reuse", key=keys[0], candidates=[by_key[keys[0]]],
                             probabilities=probs, decided_by=decided_by)

    spec, generated_by = generate(description, req.value_type)
    collides = catalog.resolve(spec.key)
    if collides is not None:  # the proposed id exists: let the user decide (vault-keys.md §5.3)
        decision = "ask"
        if collides not in keys:
            keys = [*keys, collides]
            by_key.setdefault(collides, _as_candidate(collides))
    return KeySuggestion(decision=decision, candidates=[by_key[k] for k in keys], new=spec,
                         probabilities=probs, decided_by=decided_by, generated_by=generated_by)


def _as_candidate(key: str) -> KeyCandidate:
    d = catalog.get(key)
    return KeyCandidate(key=d.key, label=d.label, description=d.description, value_type=d.value_type, score=0.0)

