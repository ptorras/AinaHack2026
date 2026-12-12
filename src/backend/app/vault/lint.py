"""Metadata lint (vault-keys.md §6): key labels, descriptions and aliases are not encrypted and
are sent to the models, so they must describe the data, never contain it. A user might write
"El meu DNI, 12345678Z" as a description: on a match the API refuses it and asks the user to put
the value in the value field instead.

Same identifier patterns as the chat redactor (agents/redaction.py), plus dates, number plates
and long digit runs. Deliberately strict: a false positive costs the user a rewording, a false negative leaks a
value into every prompt.
"""

import re

from app.agents.redaction import PATTERNS as _IDENTIFIERS

PATTERNS: dict[str, re.Pattern[str]] = {
    **_IDENTIFIERS,
    "DATA": re.compile(r"\b(?:\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}|\d{4}-\d{2}-\d{2})\b"),
    "MATRICULA": re.compile(r"\b\d{4}[\s-]?[BCDFGHJKLMNPRSTVWXYZ]{3}\b"),  # current Spanish plates
    "XIFRES": re.compile(r"\d(?:[\s./-]?\d){4,}"),  # five or more digits: postcodes, numbers
}

LABELS = {
    "NIF": "un DNI/NIF",
    "NIE": "un NIE",
    "IBAN": "un IBAN",
    "EMAIL": "una adreça electrònica",
    "PHONE": "un telèfon",
    "DATA": "una data",
    "MATRICULA": "una matrícula",
    "XIFRES": "un número llarg",
}


def findings(text: str) -> list[str]:
    """Which kinds of value `text` seems to contain (PATTERNS names), in PATTERNS order."""
    return [name for name, pattern in PATTERNS.items() if pattern.search(text or "")]


def problem(texts: dict[str, str]) -> str | None:
    """A Catalan message for the first field (name → text) that seems to contain a value."""
    for field, text in texts.items():
        if found := findings(text):
            kinds = ", ".join(LABELS[f] for f in found)
            return (f"El camp «{field}» sembla contenir una dada ({kinds}). Descriu quina dada és "
                    "i escriu el valor al camp del valor.")
    return None
