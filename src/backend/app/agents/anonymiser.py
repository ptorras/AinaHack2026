"""Local anonymisation of free text before an LLM reads it (#156, for #157).

`anonymise(text)` replaces every personal value with a typed placeholder (`[NOM_1]`, `[DNI_1]`,
`[ADRECA_1]`…) and returns the placeholder → value map. The map stays in memory on this side:
the LLM sees only the placeholders, answers in terms of them, and `restore` puts the values back.
The same value always gets the same placeholder within one text.

Two detectors, merged:
- a local token-classification model (`settings.pii_model`, default the multilingual EU PII
  model, chosen in the #156 spike: all 25 values of four Catalan/Spanish certificates, ~40 ms a
  document on CPU). It needs the optional `pii` dependencies (`uv sync --extra pii`); without
  them, or with `PII_MODEL=` empty, only the regexes run.
- the identifier regexes of `agents/redaction.py` (NIF, NIE, IBAN, e-mail, phone), always: a
  second pass for what the model misses.

Organisation names and job titles stay readable: they tell the LLM what the document is, and
they are not the user's data. Values are never logged.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache

from app.agents.redaction import PATTERNS
from app.config import get_settings

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Span:
    start: int
    end: int
    kind: str  # one of PLACEHOLDER_KINDS' values


@dataclass
class Redacted:
    text: str
    values: dict[str, str] = field(default_factory=dict)  # placeholder → original value

    def restore(self, text: str) -> str:
        return restore(text, self.values)


# Model label → placeholder kind. Labels not listed are left readable.
PLACEHOLDER_KINDS: dict[str, str] = {
    "PERSON_NAME": "NOM",
    "PERSON_ALIAS": "NOM",
    "PROPER_NAME": "NOM",
    "PERSON_IDENTIFIER": "DOCUMENT",
    "DOCUMENT_IDENTIFIER": "DOCUMENT",
    "ACCOUNT_IDENTIFIER": "COMPTE",
    "BANK_ACCOUNT_IDENTIFIER": "COMPTE",
    "PAYMENT_CARD": "COMPTE",
    "PAYMENT_CARD_SECURITY": "SECRET",
    "AUTH_SECRET": "SECRET",
    "DATE_OF_BIRTH": "DATA_NAIXEMENT",
    "DATE": "DATA",
    "POSTAL_ADDRESS": "ADRECA",
    "LOCATION": "LLOC",
    "GEO_LOCATION": "LLOC",
    "PHONE_NUMBER": "TELEFON",
    "EMAIL_ADDRESS": "CORREU",
    "CONTACT_HANDLE": "CONTACTE",
    "IDENTIFYING_LINK": "ENLLAC",
    "IP_ADDRESS": "ENLLAC",
    "DEVICE_IDENTIFIER": "DOCUMENT",
    "VEHICLE_IDENTIFIER": "MATRICULA",
    "DOCUMENT_REFERENCE": "REFERENCIA",
    "FINANCIAL_AMOUNT": "IMPORT",
    "PERSON_ATTRIBUTE": "ATRIBUT",
    "HEALTH_DATA": "SALUT",
    "BIOMETRIC_DATA": "SALUT",
    "ETHNIC_ORIGIN": "SENSIBLE",
    "POLITICAL_OPINION": "SENSIBLE",
    "RELIGION_OR_BELIEF": "SENSIBLE",
    "SEXUAL_ORIENTATION": "SENSIBLE",
    "TRADE_UNION_MEMBERSHIP": "SENSIBLE",
    "CRIMINAL_OFFENCE_DATA": "SENSIBLE",
}
_REGEX_KINDS = {"NIF": "DNI", "NIE": "NIE", "IBAN": "COMPTE", "EMAIL": "CORREU", "PHONE": "TELEFON"}

# Characters a model span may wrongly include at its edges.
_EDGE = " \t\n,.;:()[]\"'«»"
# Model spans of one kind this close (only spaces or punctuation between) are one value: the
# tokenizer splits values into pieces.
_JOIN = re.compile(r"[\s,./\-º°ª]*")

Detector = Callable[[str], list[Span]]


def regex_spans(text: str) -> list[Span]:
    return [
        Span(m.start(), m.end(), _REGEX_KINDS[label])
        for label, pattern in PATTERNS.items()
        for m in pattern.finditer(text)
    ]


@lru_cache(maxsize=1)
def _pipeline():
    model = get_settings().pii_model
    if not model:
        return None
    try:
        from transformers import pipeline
    except ImportError:
        log.warning("PII model %s not loaded: install the 'pii' extra; using regexes only", model)
        return None
    log.info("Loading PII model %s", model)
    return pipeline("token-classification", model=model, aggregation_strategy="simple", device="cpu")


def model_spans(text: str) -> list[Span]:
    """The local model's spans, joined and trimmed. Empty when no model is available."""
    clf = _pipeline()
    if clf is None:
        return []
    raw = sorted(
        (int(e["start"]), int(e["end"]), PLACEHOLDER_KINDS[e["entity_group"]])
        for e in clf(text)
        if e["entity_group"] in PLACEHOLDER_KINDS
    )
    return _trim(_join(text, raw), text)


def _join(text: str, spans: list[tuple[int, int, str]]) -> list[Span]:
    out: list[Span] = []
    for start, end, kind in spans:
        last = out[-1] if out else None
        if last and last.kind == kind and start >= last.end and _JOIN.fullmatch(text[last.end:start]):
            out[-1] = Span(last.start, max(end, last.end), kind)
        else:
            out.append(Span(start, end, kind))
    return out


def _trim(spans: list[Span], text: str) -> list[Span]:
    out = []
    for s in spans:
        start, end = s.start, s.end
        while start < end and text[start] in _EDGE:
            start += 1
        while end > start and text[end - 1] in _EDGE:
            end -= 1
        if end > start:
            out.append(Span(start, end, s.kind))
    return out


def _merge(spans: list[Span]) -> list[Span]:
    """Overlapping spans become one, with the kind of the longest (a regex identifier wins a tie:
    it is listed first)."""
    out: list[Span] = []
    for s in sorted(spans, key=lambda s: (s.start, -(s.end - s.start))):
        if out and s.start < out[-1].end:
            last = out[-1]
            longest = last if last.end - last.start >= s.end - s.start else s
            out[-1] = Span(last.start, max(last.end, s.end), longest.kind)
        else:
            out.append(s)
    return out


def anonymise(text: str, detectors: list[Detector] | None = None) -> Redacted:
    """Replace personal values with placeholders. `detectors` defaults to regexes + local model."""
    detectors = detectors if detectors is not None else [regex_spans, model_spans]
    spans = _merge([s for d in detectors for s in d(text)])
    by_value: dict[tuple[str, str], str] = {}
    counts: dict[str, int] = {}
    values: dict[str, str] = {}
    parts, pos = [], 0
    for s in spans:
        value = text[s.start:s.end]
        ident = (s.kind, " ".join(value.split()).casefold())
        if (placeholder := by_value.get(ident)) is None:
            counts[s.kind] = counts.get(s.kind, 0) + 1
            placeholder = by_value[ident] = f"[{s.kind}_{counts[s.kind]}]"
            values[placeholder] = value
        parts += [text[pos:s.start], placeholder]
        pos = s.end
    parts.append(text[pos:])
    return Redacted("".join(parts), values)


_PLACEHOLDER = re.compile(r"\[[A-Z_]+_\d+\]")


def restore(text: str, values: dict[str, str]) -> str:
    """Put the values back. Unknown placeholders are left as they are."""
    return _PLACEHOLDER.sub(lambda m: values.get(m.group(0), m.group(0)), text)
