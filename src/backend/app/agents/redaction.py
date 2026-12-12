"""Last line of defence for D7: strip obvious personal identifiers from free text before it is
sent to the LLM. Not a substitute for keeping values out of prompts by design; a local PII model
(overview step 4) can replace or extend this later."""

import re

PATTERNS: dict[str, re.Pattern[str]] = {
    # As written on paper too: 12345678Z, 12345678-Z, 12.345.678 Z.
    "NIF": re.compile(r"\b\d{2}\.?\d{3}\.?\d{3}[\s.-]?[A-HJ-NP-TV-Z]\b", re.IGNORECASE),
    "NIE": re.compile(r"\b[XYZ][\s.-]?\d{7}[\s.-]?[A-HJ-NP-TV-Z]\b", re.IGNORECASE),
    "IBAN": re.compile(r"\b[A-Z]{2}\d{2}(?:\s?[A-Z0-9]{4}){4,7}\b", re.IGNORECASE),
    "EMAIL": re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b"),
    # Nine digits from 6-9 in any grouping (699 451 230, 699.45.12.30, 93 123 45 67), +34 optional.
    "PHONE": re.compile(r"(?<![\w+])(?<!\d[\s.-])(?:\+34[\s.-]?)?[6789](?:[\s.-]?\d){8}(?![\s.-]?\d)(?!\w)"),
}


def redact(text: str) -> tuple[str, bool]:
    """Return (redacted_text, changed)."""
    changed = False
    for label, pattern in PATTERNS.items():
        text, n = pattern.subn(f"[{label}]", text)
        changed |= n > 0
    return text, changed
