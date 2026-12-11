"""Last line of defence for D7: strip obvious personal identifiers from free text before it is
sent to the LLM. Not a substitute for keeping values out of prompts by design; a local PII model
(overview step 4) can replace or extend this later."""

import re

PATTERNS: dict[str, re.Pattern[str]] = {
    "NIF": re.compile(r"\b\d{8}[A-HJ-NP-TV-Z]\b", re.IGNORECASE),
    "NIE": re.compile(r"\b[XYZ]\d{7}[A-HJ-NP-TV-Z]\b", re.IGNORECASE),
    "IBAN": re.compile(r"\b[A-Z]{2}\d{2}(?:\s?[A-Z0-9]{4}){4,7}\b", re.IGNORECASE),
    "EMAIL": re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b"),
    "PHONE": re.compile(r"(?<!\w)(?:\+34\s?)?[6789]\d{2}(?:\s?\d{3}){2}(?!\w)"),
}


def redact(text: str) -> tuple[str, bool]:
    """Return (redacted_text, changed)."""
    changed = False
    for label, pattern in PATTERNS.items():
        text, n = pattern.subn(f"[{label}]", text)
        changed |= n > 0
    return text, changed
