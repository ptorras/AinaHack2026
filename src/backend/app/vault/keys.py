"""Vault key naming rules (#60, design/backend/vault-keys.md §2). No imports from the rest of the
app, so `schemas.py` can validate with it.

A key is `namespace.nom`: Catalan words in lower snake case ASCII (no accents, `ç` → `c`,
`l·l` → `ll`), under one of a closed set of namespaces. `altres` is for anything that fits nowhere
else; if many keys end up there, add a namespace here.
"""

import re
import unicodedata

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
    "documents",  # `file` keys: scans, photos, certificates (#67)
    "altres",
)

KEY_RE = re.compile(r"^([a-z][a-z0-9_]*)\.([a-z][a-z0-9_]*)$")
MAX_KEY_LENGTH = 64

# Where an entry's value came from. `form`: saved after filling a form (#72); it gets a case
# reference once cases exist (#15). `document`: read from a stored document (#31), whose id is
# in `source_document_id` (#67).
ENTRY_SOURCES: tuple[str, ...] = ("manual", "snapshot", "form", "document")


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


# Articles, prepositions and conjunctions left out of generated ids ("número d'afiliació" →
# numero_afiliacio), so ids stay short and predictable.
_ID_STOP = frozenset("a al als amb d de del dels el els en i l la les o per pel pels un una".split())  # noqa: SIM905


def fold(text: str) -> str:
    """Lower case ASCII: accents dropped (`ç` → `c`), `l·l` → `ll`."""
    text = (text or "").replace("l·l", "ll").replace("L·L", "LL").replace("·", "")
    text = unicodedata.normalize("NFKD", text)
    return "".join(c for c in text if not unicodedata.combining(c)).lower()


def normalise(text: str) -> str:
    """Folded, punctuation as spaces, spaces collapsed: for exact label and alias matches."""
    return " ".join(re.sub(r"[^a-z0-9]+", " ", fold(text)).split())


def slug(words: str) -> str:
    """Catalan words → the `nom` part of an id (`Matrícula del vehicle` → `matricula_vehicle`).
    An id that is already a slug is returned unchanged, minus any stop word."""
    parts = [w for w in re.split(r"[^a-z0-9]+", fold(words)) if w and w not in _ID_STOP]
    while parts and parts[0][0].isdigit():  # ids start with a letter
        parts.pop(0)
    return "_".join(parts)


def make_key(namespace: str, name: str) -> str:
    """`namespace.slug(name)`, cut at a word boundary to fit MAX_KEY_LENGTH. The caller still
    validates the result with key_error (unknown namespace, empty name)."""
    key = f"{namespace}.{slug(name)}"
    while len(key) > MAX_KEY_LENGTH and "_" in key.split(".", 1)[1]:
        key = key.rsplit("_", 1)[0]
    return key[:MAX_KEY_LENGTH]
