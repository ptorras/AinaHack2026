"""Catalan text normalisation for search: accent folding, stop words and prefix stemming.

Both the index and the queries go through `stems()`, so BM25 (bm25.py) only sees stems. Prefix-6
stemming (keep the first six letters) gave the best recall on the seed queries of the
tramits-assistant evaluation: it joins "subvenció"/"subvencions" and "beca"/"beques" without a
language-specific stemmer.
"""

import re
import unicodedata

STEM_CHARS = 6

# Folded (accent-free) Catalan function words and question phrasing that carry no topic.
STOP = set(
    """
a al als amb an any anys aquest aquesta aquestes aquests aqui aixo aixi altre altres als
cada com contra d de del dels des despres dins durant e el ell ella els em en entre es esta
estan estar ets fa fan fer fins ha han has he hem heu hi ho i jo ja l la les li lo m me meu meus
meva meves mes mi molt n na ni no nos nosaltres o on per pero pel pels perque pot pots pug puc
podeu podem que qual quals qualsevol quan quin quina quins quines s se segons ser seu seus seva
seves si sense sobre son soc t te tinc tens teu teva tot tota totes tots tu un una unes uns
va van vaig vosaltres vull voldria vols necessito necessitem cal haig hauria he de fer saber
informacio tramit tramits tramitar demanar sol licitar sollicitar puc
""".split()  # noqa: SIM905 (a word block is easier to edit than a list literal)
)

# Folded Spanish function words and form boilerplate, for corpora queried in Spanish too (vault
# keys: state forms and documents). Kept apart so the procedure index is unchanged.
SPANISH_STOP = frozenset(
    """
al con como de del dos el en es la las lo los mi mis o para por que se sin su sus un una unos unas
y solicitante interesado interesada titular datos dato persona indique indicar
""".split()  # noqa: SIM905
)
STOP_CA_ES = frozenset(STOP) | SPANISH_STOP

_WORD = re.compile(r"[a-z0-9]+")


def fold(text: str) -> str:
    """Lower case, no accents, `l·l` as `ll`."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    return text.replace("l·l", "ll").replace("l.l", "ll").replace("’", "'")


def stems(text: str, stop: frozenset[str] | set[str] = STOP) -> list[str]:
    """Stems of the content words of `text`, in order."""
    return [w[:STEM_CHARS] for w in _WORD.findall(fold(text)) if len(w) >= 2 and w not in stop]


def stems_ca_es(text: str) -> list[str]:
    """stems() with Catalan and Spanish stop words."""
    return stems(text, STOP_CA_ES)
