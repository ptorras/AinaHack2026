"""Vault key naming rules (#83)."""

from typing import get_args

import pytest

from app.schemas import EntrySource
from app.vault.keys import ENTRY_SOURCES, NAMESPACES, key_error
from app.vault.taxonomy import TAXONOMY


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
