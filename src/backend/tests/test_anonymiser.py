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


@pytest.mark.parametrize("value, kind", [
    ("87654321-X", "DNI"), ("12.345.678 Z", "DNI"), ("X-1234567-L", "NIE"),
    ("699.45.12.30", "TELEFON"), ("+34 699 45 12 30", "TELEFON"), ("93 123 45 67", "TELEFON"),
    ("15/01/2019", "DATA"), ("1234 BCD", "MATRICULA"), ("0081 0200 2500", "NUMERO"),
])
def test_identifiers_as_written_on_paper(value, kind):
    r = anonymise(f"Consta: {value}.", [regex_spans])
    assert r.text == f"Consta: [{kind}_1]."


def test_amounts_and_short_numbers_stay_readable():
    text = "Ajut de 2.400,00 euros, base 7.3, exercici 2025, codi postal 08003."
    assert anonymise(text, [regex_spans]).text == "Ajut de 2.400,00 euros, base 7.3, exercici 2025, codi postal [NUMERO_1]."


def test_a_value_found_once_is_redacted_everywhere():
    text = "Sra. MARTA PUIG\nSOLER, amb domicili a Girona.\n\nTitular: D. Marta Puig Soler. Cotitular: Joan Puig."

    def model(t: str) -> list[Span]:  # catches the name only once, with the courtesy title
        i = t.index("D. Marta")
        return [Span(i, i + len("D. Marta Puig Soler"), "NOM")]

    r = anonymise(text, [regex_spans, lambda t: anonymiser._trim(model(t), t)])
    assert r.text == "Sra. [NOM_1], amb domicili a Girona.\n\nTitular: D. [NOM_1]. Cotitular: Joan Puig."


def test_a_specific_kind_wins_over_a_generic_one():
    text = "Nascuda el 21/03/1985."
    r = anonymise(text, [regex_spans, lambda t: [Span(11, 21, "DATA_NAIXEMENT")]])
    assert r.text == "Nascuda el [DATA_NAIXEMENT_1]."


def test_disability_percentages_are_health_data():
    r = anonymise("Té reconegut un grau de discapacitat del 38 %, i un 21 % d'IVA.", [regex_spans])
    assert r.text == "Té reconegut un grau de discapacitat del [SALUT_1], i un 21 % d'IVA."


def test_one_identifier_written_two_ways_is_one_placeholder():
    r = anonymise("DNI 12345678-Z, tel. 699.45.12.30. Titular: 12345678Z, +34 699 45 12 30.", [regex_spans])
    assert r.text == "DNI [DNI_1], tel. [TELEFON_1]. Titular: [DNI_1], [TELEFON_1]."
    assert r.values == {"[DNI_1]": "12345678-Z", "[TELEFON_1]": "699.45.12.30"}


def test_a_configured_model_that_cannot_load_refuses(monkeypatch):
    """Regexes alone miss names and addresses: no silent fallback when a model is configured."""
    import sys

    monkeypatch.setitem(sys.modules, "transformers", None)  # the 'pii' extra is not installed
    monkeypatch.setattr(anonymiser.get_settings(), "pii_model", "some/model")
    anonymiser._pipeline.cache_clear()
    try:
        with pytest.raises(anonymiser.ModelUnavailable, match="make setup"):
            anonymise("Jordi Puig, DNI 47823156K")
    finally:
        anonymiser._pipeline.cache_clear()
