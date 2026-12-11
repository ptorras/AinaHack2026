"""Vault key naming rules (#83), transliteration and the metadata lint (#84)."""

from typing import get_args

import pytest

from app.schemas import EntrySource
from app.vault import lint
from app.vault.keys import (
    ENTRY_SOURCES,
    MAX_KEY_LENGTH,
    NAMESPACES,
    key_error,
    make_key,
    normalise,
    slug,
)
from app.vault.seed_keys import SEED_KEYS as TAXONOMY


def test_seed_keys_follow_the_naming_rules():
    assert [t.key for t in TAXONOMY if key_error(t.key)] == []
    assert len({t.key for t in TAXONOMY}) == len(TAXONOMY)


@pytest.mark.parametrize("key", ["identitat.nif", "vehicle.matricula", "altres.referencia_antiga", "adreca.codi_postal2"])
def test_valid(key):
    assert key_error(key) is None


@pytest.mark.parametrize(
    "key",
    ["identity.nif", "identitat", "identitat.", ".nif", "identitat.NIF", "identitat.número", "identitat.nif.extra",
     "identitat.codi-postal", "identitat.2nif", "x" * 65],
)
def test_invalid(key):
    assert key_error(key)


def test_closed_lists():
    assert "altres" in NAMESPACES
    assert set(get_args(EntrySource)) == set(ENTRY_SOURCES)


@pytest.mark.parametrize(("words", "expected"), [
    ("Matrícula del vehicle", "matricula_vehicle"),
    ("número d'afiliació", "numero_afiliacio"),
    ("Adreça de notificació", "adreca_notificacio"),
    ("Col·legi professional", "collegi_professional"),
    ("numero_afiliacio", "numero_afiliacio"),
    ("L'IBAN del compte", "iban_compte"),
    ("2a residència", "residencia"),
])
def test_slug_transliterates_catalan_words(words, expected):
    assert slug(words) == expected


def test_make_key_fits_and_validates():
    long = make_key("vehicle", "paraula " * 20)
    assert len(long) <= MAX_KEY_LENGTH and key_error(long) is None and not long.endswith("_")
    assert make_key("vehicle", "Matrícula") == "vehicle.matricula"
    assert key_error(make_key("vehicle", "de la")) is not None  # nothing left of the name
    assert normalise("DNI / NIE del sol·licitant") == "dni nie del sollicitant"


@pytest.mark.parametrize(("text", "kind"), [
    ("El meu DNI, 12345678Z", "NIF"),
    ("NIE X1234567L", "NIE"),
    ("compte ES91 2100 0418 4502 0005 1332", "IBAN"),
    ("marta@example.com", "EMAIL"),
    ("truca'm al 600 000 000", "PHONE"),
    ("nascut el 21/03/1985", "DATA"),
    ("codi 08001", "XIFRES"),
    ("el cotxe 1234 BCD", "MATRICULA"),
])
def test_lint_finds_values(text, kind):
    assert kind in lint.findings(text)
    assert lint.problem({"descripció": text}).startswith("El camp «descripció»")


def test_lint_accepts_descriptions():
    for text in ("Codi postal", "Pis i porta", "Número d'afiliació a la Seguretat Social (NAF/NUSS)",
                 "Data de naixement", "Codi d'activitat econòmica (IAE/CNAE) per a treball autònom"):
        assert lint.findings(text) == [], text
    assert lint.problem({"etiqueta": "Telèfon", "descripció": "Telèfon mòbil"}) is None
