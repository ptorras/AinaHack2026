"""Templates over vault keys (#74): parsing, validation, every filter, optional parts."""

from datetime import date

import pytest

from app.forms.template import TemplateError, parse, render, validate

TODAY = date(2026, 12, 12)
V = {
    "identitat.nom": "Marta",
    "identitat.primer_cognom": "Puig",
    "identitat.segon_cognom": "Soler",
    "identitat.nif": "12345678Z",
    "identitat.data_naixement": "1985-03-21",
    "identitat.sexe": "Dona",
    "adreca.municipi": "Barcelona",
    "banc.iban": "ES91 2100 0418 4502 0005 1332",
    "contacte.telefon": "+34 600 000 000",
}
KNOWN = set(V) | {"adreca.pis_porta"}


def r(t: str, values=V) -> str | None:
    return render(validate(t, KNOWN), values, TODAY)


# --- parsing and validation -----------------------------------------------------------------


def test_parse_keys_and_required_keys():
    t = parse("{identitat.primer_cognom} {identitat.segon_cognom?}, {today|date:%d/%m/%Y}")
    assert t.keys == ["identitat.primer_cognom", "identitat.segon_cognom"]
    assert t.required_keys == ["identitat.primer_cognom"]


def test_single_key_and_boolean():
    assert parse("{identitat.nif}").single_key == "identitat.nif"
    assert parse("{identitat.nif|upper}").single_key is None
    assert parse("{identitat.data_naixement|is_adult}").is_boolean
    assert not parse("{identitat.data_naixement|age}").is_boolean
    assert not parse("Sí: {identitat.data_naixement|is_adult}").is_boolean


@pytest.mark.parametrize(
    "bad",
    [
        "no slots here",
        "{identitat.nom",
        "identitat.nom}",
        "{Identitat.Nom}",
        "{nom}",
        "{identitat.nom; drop table}",
    ],
)
def test_malformed_rejected(bad):
    with pytest.raises(TemplateError):
        validate(bad, KNOWN)


@pytest.mark.parametrize(
    "bad",
    [
        "{identitat.inventada}",  # unknown key
        "{identitat.nom|eval}",  # unknown filter
        "{identitat.nom|__class__}",
        "{identitat.nom|upper:x}",  # args on a no-arg filter
        "{identitat.nom|slice:a:b}",
        "{identitat.nom|slice:1}",
        "{identitat.data_naixement|date}",
        "{identitat.data_naixement|date:%H}",  # only %d %m %Y %y
        "{identitat.sexe|map:Dona}",
        "{banc.iban|iban:bic}",
    ],
)
def test_unknown_key_or_filter_rejected(bad):
    with pytest.raises(TemplateError):
        validate(bad, KNOWN)


def test_literal_braces():
    assert r("{{{identitat.nom}}}") == "{Marta}"


# --- filters --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("t", "out"),
    [
        ("{identitat.nom|upper}", "MARTA"),
        ("{identitat.nom|lower}", "marta"),
        ("{adreca.municipi|lower|title}", "Barcelona"),
        ("{identitat.nom|strip}", "Marta"),
        ("{contacte.telefon|digits}", "34600000000"),
        ("{contacte.telefon|nospace}", "+34600000000"),
        ("{identitat.nif|slice:0:8}", "12345678"),
        ("{identitat.nif|slice:-1:}", "Z"),
        ("{identitat.data_naixement|date:%d/%m/%Y}", "21/03/1985"),
        ("{identitat.data_naixement|date:%d-%m-%y}", "21-03-85"),
        ("{identitat.data_naixement|day} / {identitat.data_naixement|month} / {identitat.data_naixement|year}", "21 / 03 / 1985"),
        ("{identitat.data_naixement|age}", "41"),
        ("{identitat.data_naixement|is_adult}", "true"),
        ("{identitat.sexe|map:Home=H,Dona=D}", "D"),
        ("{identitat.sexe|map:home=Masculí,dona=Femení}", "Femení"),  # case-insensitive match
        ("{identitat.nif|doc_type}", "DNI"),
        ("{banc.iban|iban:country}", "ES"),
        ("{banc.iban|iban:check}", "91"),
        ("{banc.iban|iban:entity}", "2100"),
        ("{banc.iban|iban:office}", "0418"),
        ("{banc.iban|iban:dc}", "45"),
        ("{banc.iban|iban:account}", "0200051332"),
        ("{today}", "2026-12-12"),
        ("{adreca.municipi}, {today|date:%d/%m/%Y}", "Barcelona, 12/12/2026"),
    ],
)
def test_filters(t, out):
    assert r(t) == out


def test_age_counts_birthday_not_yet_reached():
    assert r("{identitat.data_naixement|age}", {"identitat.data_naixement": "2008-12-13"}) == "17"
    assert r("{identitat.data_naixement|is_adult}", {"identitat.data_naixement": "2008-12-13"}) == "false"
    assert r("{identitat.data_naixement|is_adult}", {"identitat.data_naixement": "2008-12-12"}) == "true"


def test_date_accepts_day_month_year():
    assert r("{identitat.data_naixement|year}", {"identitat.data_naixement": "21/03/1985"}) == "1985"


def test_doc_type_nie():
    assert r("{identitat.nif|doc_type}", {"identitat.nif": "X1234567L"}) == "NIE"


@pytest.mark.parametrize(
    ("t", "values"),
    [
        ("{identitat.sexe|map:Home=H}", V),  # no map match
        ("{identitat.nif|doc_type}", {"identitat.nif": "PAA000000"}),  # not a DNI/NIE shape
        ("{banc.iban|iban:entity}", {"banc.iban": "DE89 3704 0044 0532 0130 00"}),  # not Spanish
        ("{identitat.data_naixement|year}", {"identitat.data_naixement": "fa temps"}),
        ("{identitat.data_naixement|day}", {"identitat.data_naixement": "1985-02-30"}),
        ("{contacte.telefon|digits}", {"contacte.telefon": "cap"}),  # filter leaves nothing
    ],
)
def test_filter_that_cannot_apply_makes_field_missing(t, values):
    assert r(t, values) is None


# --- missing and optional values ------------------------------------------------------------


def test_required_key_missing_makes_field_missing():
    assert r("{identitat.nom} {adreca.pis_porta}") is None
    assert r("{identitat.nom}", {"identitat.nom": "  "}) is None


def test_optional_part_dropped_and_separators_tidied():
    no_second = {**V, "identitat.segon_cognom": ""}
    assert r("{identitat.primer_cognom} {identitat.segon_cognom?}", no_second) == "Puig"
    assert r("{identitat.nom} {identitat.primer_cognom} {identitat.segon_cognom?}", no_second) == "Marta Puig"
    assert r("{identitat.primer_cognom} {identitat.segon_cognom?}, {identitat.nom}", no_second) == "Puig, Marta"
    assert r("{adreca.municipi}, {adreca.pis_porta?}, {today|year}") == "Barcelona, 2026"
    assert r("{adreca.municipi} ({adreca.pis_porta?})") == "Barcelona"


def test_present_optional_kept_and_no_tidying_otherwise():
    assert r("{identitat.primer_cognom} {identitat.segon_cognom?}") == "Puig Soler"
    assert r("{identitat.nom}  -  {identitat.primer_cognom}") == "Marta  -  Puig"  # nothing dropped


def test_only_optional_parts_all_missing_is_missing():
    assert r("{adreca.pis_porta?}") is None


# --- floor and door (#173) ------------------------------------------------------------------


@pytest.mark.parametrize(
    "value, pis, porta",
    [("3r 2a", "3r", "2a"), ("3r, 2a", "3r", "2a"), (" Baixos  1a ", "Baixos", "1a"), ("Àtic", "Àtic", None)],
)
def test_pis_porta_splits_floor_and_door(value, pis, porta):
    v = {"adreca.pis_porta": value}
    assert r("{adreca.pis_porta|pis_porta:pis}", v) == pis
    assert r("{adreca.pis_porta|pis_porta:porta}", v) == porta


@pytest.mark.parametrize("bad", ["{adreca.pis_porta|pis_porta}", "{adreca.pis_porta|pis_porta:escala}"])
def test_pis_porta_needs_a_part(bad):
    with pytest.raises(TemplateError):
        validate(bad, KNOWN)
