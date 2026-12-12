"""Local anonymisation of free text before an LLM reads it (#156, for #157).

`anonymise(text)` replaces every personal value with a typed placeholder (`[NOM_1]`, `[DNI_1]`,
`[ADRECA_1]`…) and returns the placeholder → value map. The map stays in memory on this side:
the LLM sees only the placeholders, answers in terms of them, and `restore` puts the values back.
The same value always gets the same placeholder within one text.

Two detectors, merged:
- a local token-classification model (`settings.pii_model`, default the multilingual EU PII
  model, chosen in the #156 spike: all 25 values of four Catalan/Spanish certificates, ~40 ms a
  document on CPU). It needs the optional `pii` dependencies (`make setup` installs them). If
  the model is configured but cannot be loaded, `anonymise` raises: regexes alone miss names and
  addresses, so a document is not read rather than read half-redacted. `PII_MODEL=` empty is the
  explicit choice of regexes only.
  The model reads 512 tokens at a time: longer texts go through in overlapping windows.
- the value regexes of `vault/lint.py` (the chat redactor's NIF, NIE, IBAN, e-mail and phone, plus
  dates, number plates and long digit runs), always: a second pass for what the model misses.
- every value found is also redacted wherever else it appears, whatever its case or line breaks
  (a name the model caught on page 1 and missed on page 2).
- a disability or dependency percentage is health data ("grau de discapacitat del 38 %").

Organisation names and job titles stay readable: they tell the LLM what the document is, and
they are not the user's data. Values are never logged.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache

from app.config import get_settings
from app.vault.lint import PATTERNS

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
_REGEX_KINDS = {
    "NIF": "DNI", "NIE": "NIE", "IBAN": "COMPTE", "EMAIL": "CORREU", "PHONE": "TELEFON",
    "DATA": "DATA", "MATRICULA": "MATRICULA", "XIFRES": "NUMERO",
}
# Generic kinds: when the model tags the same text more precisely (a DATA that is a birth date,
# a NUMERO that is an amount), the model's kind wins.
_GENERIC = {"DATA", "NUMERO"}
# Tokens the model reads at once: a window, and the overlap between windows.
_STRIDE = 128
_HEALTH = re.compile(
    r"\b(?:discapacitat|discapacidad|minusval\w*|disminuci[óo]|incapacitat|incapacidad|"
    r"depend[èe]ncia)\b[^.;\n]{0,40}?(\d{1,3}(?:[.,]\d+)?\s?%)",
    re.IGNORECASE,
)
# A courtesy title the model includes in a name ("D. Joan…"), which would hide a repeat.
_TITLE = re.compile(r"(?:D|Dª|Dña|Dna|Sr|Sra|Srta|En|Na)\.?\s+", re.IGNORECASE)
# Kinds whose separators don't matter: 12345678-Z is 12345678Z, +34 699 45 12 30 is 699.45.12.30.
_CODES = {"DNI", "NIE", "DOCUMENT", "COMPTE", "TELEFON"}
# Shortest value worth searching for elsewhere in the text.
_MIN_REPEAT = 4

# Characters a model span may wrongly include at its edges.
_EDGE = " \t\n,.;:()[]\"'«»"
# Model spans of one kind this close (only spaces or punctuation between) are one value: the
# tokenizer splits values into pieces.
_JOIN = re.compile(r"[\s,./\-º°ª]*")

Detector = Callable[[str], list[Span]]


def regex_spans(text: str) -> list[Span]:
    spans = [
        Span(m.start(), m.end(), _REGEX_KINDS[label])
        for label, pattern in PATTERNS.items()
        for m in pattern.finditer(text)
    ]
    return spans + [Span(m.start(1), m.end(1), "SALUT") for m in _HEALTH.finditer(text)]


class ModelUnavailable(RuntimeError):
    """A PII model is configured but cannot be loaded (missing extra, failed download)."""


@lru_cache(maxsize=1)
def _pipeline():
    model = get_settings().pii_model
    if not model:
        return None  # explicitly off: regexes only
    try:
        from transformers import pipeline
    except ImportError:
        log.error("PII model %s not loaded: the 'pii' extra is not installed", model)
        raise ModelUnavailable(
            "Falta el model local d'anonimització: instal·la'l amb `make setup` "
            "(o `uv sync --inexact --extra pii`) i reinicia el servidor"
        ) from None
    log.info("Loading PII model %s", model)
    try:
        return pipeline(
            "token-classification", model=model, aggregation_strategy="simple", device="cpu", stride=_STRIDE
        )
    except OSError as e:  # not downloaded and no network, or a wrong name
        log.error("PII model %s not loaded: %s", model, type(e).__name__)
        raise ModelUnavailable(f"No s'ha pogut carregar el model local d'anonimització ({model})") from None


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
        if s.kind == "NOM" and (m := _TITLE.match(text, start, end)):
            start = m.end()
        if end > start:
            out.append(Span(start, end, s.kind))
    return out


def _repeats(text: str, spans: list[Span]) -> list[Span]:
    """Every other occurrence of the values found, ignoring case and line breaks."""
    out: list[Span] = []
    seen: set[str] = set()
    for s in spans:
        words = text[s.start:s.end].split()
        key = " ".join(words).casefold()
        if len(key) < _MIN_REPEAT or key in seen:
            continue
        seen.add(key)
        pattern = re.compile(r"(?<!\w)" + r"\s+".join(map(re.escape, words)) + r"(?!\w)", re.IGNORECASE)
        out += [Span(m.start(), m.end(), s.kind) for m in pattern.finditer(text)]
    return out


def _merge(spans: list[Span]) -> list[Span]:
    """Overlapping spans become one, with the kind of the longest; on a tie a specific kind wins
    over a generic one, then the first listed (a regex identifier: regexes run first)."""

    def rank(s: Span) -> tuple[int, bool]:
        return s.end - s.start, s.kind not in _GENERIC

    out: list[Span] = []
    for s in sorted(spans, key=lambda s: (s.start, -(s.end - s.start))):
        if out and s.start < out[-1].end:
            last = out[-1]
            best = last if rank(last) >= rank(s) else s
            out[-1] = Span(last.start, max(last.end, s.end), best.kind)
        else:
            out.append(s)
    return out


def anonymise(text: str, detectors: list[Detector] | None = None) -> Redacted:
    """Replace personal values with placeholders. `detectors` defaults to regexes + local model."""
    detectors = detectors if detectors is not None else [regex_spans, model_spans]
    found = _merge([s for d in detectors for s in d(text)])
    spans = _merge(found + _repeats(text, found))
    by_value: dict[tuple[str, str], str] = {}
    counts: dict[str, int] = {}
    values: dict[str, str] = {}
    parts, pos = [], 0
    for s in spans:
        value = text[s.start:s.end]
        ident = (s.kind, _identity(s.kind, value))
        if (placeholder := by_value.get(ident)) is None:
            counts[s.kind] = counts.get(s.kind, 0) + 1
            placeholder = by_value[ident] = f"[{s.kind}_{counts[s.kind]}]"
            values[placeholder] = value
        parts += [text[pos:s.start], placeholder]
        pos = s.end
    parts.append(text[pos:])
    return Redacted("".join(parts), values)


def _identity(kind: str, value: str) -> str:
    """What makes two values the same one, for one placeholder."""
    if kind in _CODES:
        return re.sub(r"^\+34|[\s./-]", "", value).casefold()
    return " ".join(value.split()).casefold()


_PLACEHOLDER = re.compile(r"\[[A-Z_]+_\d+\]")


def restore(text: str, values: dict[str, str]) -> str:
    """Put the values back. Unknown placeholders are left as they are."""
    return _PLACEHOLDER.sub(lambda m: values.get(m.group(0), m.group(0)), text)
