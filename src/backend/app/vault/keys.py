"""Vault key naming rules (#60, design/backend/vault-keys.md §2). No imports from the rest of the
app, so `schemas.py` can validate with it.

A key is `namespace.nom`: Catalan words in lower snake case ASCII (no accents, `ç` → `c`,
`l·l` → `ll`), under one of a closed set of namespaces. `altres` is for anything that fits nowhere
else; if many keys end up there, add a namespace here.
"""

import re

NAMESPACES: tuple[str, ...] = (
    "identitat",
    "contacte",
    "adreca",
    "familia",
    "feina",
    "formacio",
    "salut",
    "seguretat_social",
    "fiscal",
    "banc",
    "vehicle",
    "habitatge",
    "altres",
)

KEY_RE = re.compile(r"^([a-z][a-z0-9_]*)\.([a-z][a-z0-9_]*)$")
MAX_KEY_LENGTH = 64

# Where an entry's value came from. `form`: saved after filling a form (#72); it gets a case
# reference once cases exist (#15). Documents come later (#31, #67).
ENTRY_SOURCES: tuple[str, ...] = ("manual", "snapshot", "form")


def key_error(key: str) -> str | None:
    """Why `key` is not a valid vault key (in Catalan, shown to the user), or None if it is."""
    if len(key) > MAX_KEY_LENGTH:
        return f"La clau no pot tenir més de {MAX_KEY_LENGTH} caràcters"
    m = KEY_RE.match(key)
    if m is None:
        return "La clau ha de tenir la forma espai_de_noms.nom, en minúscules i sense accents"
    if m.group(1) not in NAMESPACES:
        return f"Espai de noms desconegut: {m.group(1)} (vàlids: {', '.join(NAMESPACES)})"
    return None
