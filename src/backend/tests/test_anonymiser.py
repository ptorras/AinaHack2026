"""#156: placeholders for personal values; the values stay on this side."""

import re

import pytest

from app.agents import anonymiser
from app.agents.anonymiser import Span, anonymise, regex_spans, restore

TEXT = ("La senyora Montserrat Vilaplana i Rius, amb DNI 47823156K, viu al Carrer Major 3, 08201 Sabadell. "
        "Telèfon 634 218 907. Montserrat Vilaplana i Rius signa a Sabadell (Ajuntament de Sabadell).")


def fake_model(text: str) -> list[Span]:
    """What the model returns: pieces of values, with stray punctuation."""
    spans = [
        (m.start(), m.end(), kind)
        for pattern, kind in [(r"Montserrat Vilaplana i Rius,?", "NOM"), (r"Carrer Major 3,", "ADRECA"), (r"08201", "ADRECA")]
        for m in re.finditer(pattern, text)
    ]
    return anonymiser._trim(anonymiser._join(text, sorted(spans)), text)


def test_values_become_stable_typed_placeholders():
    r = anonymise(TEXT, [regex_spans, fake_model])
    assert "47823156K" not in r.text and "634 218 907" not in r.text and "Vilaplana" not in r.text
    assert r.text.count("[NOM_1]") == 2  # same value, same placeholder
    assert "[DNI_1]" in r.text and "[TELEFON_1]" in r.text
    assert "[ADRECA_1] Sabadell" in r.text  # street and postcode joined into one value
    assert "Ajuntament de Sabadell" in r.text  # public names stay readable
    assert r.values["[NOM_1]"] == "Montserrat Vilaplana i Rius"
    assert r.values["[ADRECA_1]"] == "Carrer Major 3, 08201"
    assert restore(r.text, r.values) == TEXT


def test_regexes_alone_still_redact_identifiers():
    r = anonymise("NIF 39184527L, IBAN ES91 2100 0418 4502 0005 1332", [regex_spans])
    assert r.text == "NIF [DNI_1], IBAN [COMPTE_1]"


def test_overlaps_merge_and_unknown_placeholders_survive():
    spans = anonymiser._merge([Span(0, 9, "DNI"), Span(0, 9, "DOCUMENT"), Span(5, 15, "ADRECA")])
    assert spans == [Span(0, 15, "ADRECA")]
    assert restore("[NOM_1] i [NOM_9]", {"[NOM_1]": "Anna"}) == "Anna i [NOM_9]"


def test_no_model_configured_means_regexes_only(monkeypatch):
    monkeypatch.setattr(anonymiser, "_pipeline", lambda: None)
    r = anonymise("Jordi Puig, DNI 47823156K")
    assert r.text == "Jordi Puig, DNI [DNI_1]"


@pytest.mark.skipif(not anonymiser.get_settings().pii_model, reason="no PII model configured")
def test_local_model_on_a_catalan_certificate():
    pytest.importorskip("transformers")
    pytest.importorskip("torch")
    r = anonymise(TEXT)
    for value in ["Montserrat Vilaplana i Rius", "47823156K", "Carrer Major 3", "634 218 907"]:
        assert value not in r.text, r.text
