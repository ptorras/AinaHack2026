import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.agents import llm, mapping
from app.config import get_settings
from app.forms import template as tpl
from app.main import app
from app.schemas import FormField, FormRef

FORM = FormRef(kind="web", ref="http://localhost:8080/")
SECRET = "SECRET-99887766X"


def F(field_id, label, field_type="text", context="", options=None):
    return FormField(
        field_id=field_id, label=label, field_type=field_type, context=context, options=options
    )


# What content.js collectFields() returns for src/extension/mock-form/index.html.
MOCK_FIELDS = [
    F("nom", "Nom", context="Dades de la persona sol·licitant"),
    F("cognom1", "Primer cognom", context="Dades de la persona sol·licitant"),
    F("cognom2", "Segon cognom", context="Dades de la persona sol·licitant"),
    F("doc_identitat", "DNI/NIE", context="Dades de la persona sol·licitant"),
    F("data_naixement", "Data de naixement", "date", "Dades de la persona sol·licitant"),
    F("email", "Adreça electrònica", context="Dades de contacte"),
    F("telefon", "Telèfon", context="Dades de contacte"),
    F("cp", "Codi postal", context="Dades de contacte"),
    F("municipi", "Municipi", context="Dades de contacte"),
    F(
        "provincia",
        "Província",
        "select",
        "Dades de contacte",
        ["Barcelona", "Girona", "Lleida", "Tarragona"],
    ),
    F("sexe", "Sexe", "radio", "Altres dades", ["Dona", "Home", "Altre"]),
    F(
        "aina-1",
        "Nombre de persones a càrrec",
        "number",
        "Altres dades · Inclou fills menors de 18 anys.",
    ),
    F("observacions", "Observacions", context="Altres dades"),
    F("iban", "IBAN", context="Dades bancàries"),
    F("declaracio", "Declaro que les dades són certes", "checkbox"),
]

EXPECTED = {
    "nom": "identitat.nom",
    "cognom1": "identitat.primer_cognom",
    "cognom2": "identitat.segon_cognom",
    "doc_identitat": "identitat.nif",
    "data_naixement": "identitat.data_naixement",
    "email": "contacte.correu_electronic",
    "telefon": "contacte.telefon",
    "cp": "adreca.codi_postal",
    "municipi": "adreca.municipi",
    "provincia": "adreca.provincia",
    "sexe": "identitat.sexe",
    "iban": "banc.iban",
}


class FakeLLM:
    """Stands in for llm.client(): returns queued replies and records every request."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.requests = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kw):
        self.requests.append(kw)
        content = self.replies.pop(0)
        finish = "stop"
        if isinstance(content, tuple):  # (content, finish_reason)
            content, finish = content
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content), finish_reason=finish)])


@pytest.fixture
def fake_llm(monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_api_key", "test")

    def install(*replies):
        fake = FakeLLM(*replies)
        monkeypatch.setattr(llm, "client", lambda: fake)
        return fake

    return install


@pytest.fixture
def no_llm(monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_api_key", "")


def seed(entries):
    with TestClient(app) as c:
        assert c.post("/api/vault/unlock", json={"password": "pw"}).status_code == 200
        for e in entries:
            assert c.post("/api/vault/entries", json=e).status_code == 201


def plan_map(plan):
    return {i.field_id: i.vault_key for i in plan.items}


def test_norm():
    assert mapping._norm("  Adreça  Electrònica: ") == "adreca electronica"
    assert mapping._norm("DNI/NIE") == "dni nie"
    assert mapping._norm("doc_identitat") == "doc identitat"


def test_exact_matcher_maps_core_mock_fields(no_llm):
    plan = mapping.propose_fill_plan(FORM, MOCK_FIELDS)
    assert plan_map(plan) == EXPECTED
    assert all(i.confidence == 1.0 for i in plan.items)
    # Empty vault: every field is missing, and mapped ones keep their key in items.
    assert plan.missing == [f.field_id for f in MOCK_FIELDS]


def test_missing_only_lists_fields_without_usable_value(no_llm):
    seed(
        [
            {"key": "identitat.nom", "value": "Anna"},
            {"key": "identitat.nif", "value": SECRET, "expires_at": "2000-01-01"},  # expired
            {"key": "contacte.correu_electronic", "value": "a@b.cat"},
        ]
    )
    plan = mapping.propose_fill_plan(FORM, MOCK_FIELDS)
    assert "nom" not in plan.missing and "email" not in plan.missing
    assert "doc_identitat" in plan.missing and "doc_identitat" in plan_map(plan)
    assert "observacions" in plan.missing


def test_non_taxonomy_vault_key_is_a_candidate(no_llm):
    define = {"namespace": "vehicle", "name": "matricula", "label": "Matrícula del vehicle",
              "description": "Matrícula del vehicle de la persona.", "aliases": ["matrícula del vehículo"]}
    seed([{"key": "vehicle.matricula", "value": "1234ABC", "define": define}])
    plan = mapping.propose_fill_plan(FORM, [F("mat", "Matrícula del vehicle"), F("m2", "Matrícula del vehículo")])
    assert plan_map(plan) == {"mat": "vehicle.matricula", "m2": "vehicle.matricula"} and plan.missing == []


def test_llm_handles_leftovers_and_output_is_validated(fake_llm):
    fields = [
        F("NOM1", "NOM1", context="Nom de la persona interessada"),
        F("TEL", "Camp 7", context="Telèfon mòbil de contacte"),
        F("X", "Camp 8"),
        F("Y", "Camp 9"),
        F("chk", "Família nombrosa", "checkbox"),
        F("chk2", "Accepto", "checkbox"),
    ]
    reply = {
        "items": [
            {"field_id": "NOM1", "vault_key": "identitat.nom", "confidence": 0.9},
            {"field_id": "NOM1", "vault_key": "identitat.primer_cognom", "confidence": 0.9},  # duplicate
            {"field_id": "TEL", "vault_key": "contacte.telefon", "confidence": 1.7},  # clamped
            {"field_id": "X", "vault_key": "made.up", "confidence": 0.9},  # unknown key
            {"field_id": "nope", "vault_key": "contacte.correu_electronic", "confidence": 0.9},  # unknown field
            {"field_id": "Y", "vault_key": "contacte.correu_electronic", "confidence": 0.6},  # low confidence
            {"field_id": "X", "vault_key": None, "confidence": 0.9},  # explicit "no key"
            {"field_id": "chk", "vault_key": "familia.familia_nombrosa", "confidence": 0.8},
            {"field_id": "chk2", "vault_key": "contacte.correu_electronic", "confidence": 0.9},  # type mismatch
        ]
    }
    fake = fake_llm("```json\n" + json.dumps(reply) + "\n```\n</tool_call>")
    plan = mapping.propose_fill_plan(FORM, fields)
    assert plan_map(plan) == {
        "NOM1": "identitat.nom",
        "TEL": "contacte.telefon",
        "chk": "familia.familia_nombrosa",
    }
    assert {i.field_id: i.confidence for i in plan.items}["TEL"] == 1.0
    assert len(fake.requests) == 1
    assert fake.requests[0]["reasoning_effort"] == "none"


def test_invalid_json_retries_once_then_gives_up(fake_llm):
    fake = fake_llm("not json", '{"items": [{"field_id": 3}]}')
    plan = mapping.propose_fill_plan(FORM, [F("X", "Camp 8")])
    assert len(fake.requests) == 2
    assert "Invalid JSON" in fake.requests[1]["messages"][-1]["content"]
    assert plan.items == [] and plan.missing == ["X"]


def test_retry_can_succeed(fake_llm):
    ok = json.dumps({"items": [{"field_id": "X", "vault_key": "banc.iban", "confidence": 0.8}]})
    fake_llm("oops", ok)
    plan = mapping.propose_fill_plan(FORM, [F("X", "Compte", context="Número de compte bancari")])
    assert plan_map(plan) == {"X": "banc.iban"}


def test_llm_only_sees_leftovers_and_never_values(fake_llm):
    seed([{"key": "identitat.nif", "value": SECRET}, {"key": "contacte.correu_electronic", "value": SECRET}])
    fake = fake_llm('{"items": []}')
    plan = mapping.propose_fill_plan(FORM, MOCK_FIELDS)
    prompt = json.dumps(fake.requests[0]["messages"], ensure_ascii=False)
    assert SECRET not in prompt
    sent = {f["field_id"] for f in json.loads(fake.requests[0]["messages"][1]["content"])["fields"]}
    assert sent == {"aina-1", "observacions", "declaracio"}
    # Accuracy on the mock form: every field right (the three leftovers have no key).
    right = sum(plan_map(plan).get(f.field_id) == EXPECTED.get(f.field_id) for f in MOCK_FIELDS)
    assert right / len(MOCK_FIELDS) >= 0.9


# GenCat web forms (AEM): ~100-character ids that differ only in a number.
LONG = "guideContainer-rootPanel-panel_1287153993-panel_1658981631_cop-guidedropdownlist_co_{}___widget"


def test_long_ids_go_to_the_llm_as_aliases(fake_llm):
    fields = [
        F(LONG.format(1), "Camp 7", context="Telèfon mòbil de contacte"),
        F(LONG.format(2), "Camp 8"),
        F("short", "Camp 9", context="Número de compte bancari"),
    ]
    reply = {
        "items": [
            {"field_id": "f1", "vault_key": "contacte.telefon", "confidence": 0.9},
            {"field_id": "f2", "vault_key": None, "confidence": 0.9},
            {"field_id": "f3", "vault_key": "banc.iban", "confidence": 0.9},
            {"field_id": "f9", "vault_key": "contacte.correu_electronic", "confidence": 0.9},  # no such alias
            {"field_id": LONG.format(2), "vault_key": "contacte.correu_electronic", "confidence": 0.9},  # not an alias
        ]
    }
    fake = fake_llm(json.dumps(reply))
    plan = mapping.propose_fill_plan(FORM, fields)
    sent = [f["field_id"] for f in json.loads(fake.requests[0]["messages"][1]["content"])["fields"]]
    assert sent == ["f1", "f2", "f3"]  # the whole batch, the short id too
    assert plan_map(plan) == {LONG.format(1): "contacte.telefon", "short": "banc.iban"}


def test_short_ids_are_sent_as_they_are(fake_llm):
    fake = fake_llm('{"items": []}')
    mapping.propose_fill_plan(FORM, [F("X", "Camp 8"), F("Y", "Camp 9")])
    sent = [f["field_id"] for f in json.loads(fake.requests[0]["messages"][1]["content"])["fields"]]
    assert sent == ["X", "Y"]


def test_output_is_capped_and_a_cut_off_answer_is_not_retried(fake_llm):
    # A looping model runs to max_tokens: give up at once, as a retry would loop again.
    looping = '{"items": [' + '{"field_id": "f1", "vault_key": "adreca.via", "confidence": 0.9}, ' * 50
    fake = fake_llm((looping, "length"))
    fields = [F(LONG.format(i), f"Camp {i}") for i in range(3)]
    plan = mapping.propose_fill_plan(FORM, fields)
    assert len(fake.requests) == 1
    assert fake.requests[0]["max_tokens"] == mapping.OUT_TOKENS_BASE + 3 * mapping.OUT_TOKENS_PER_FIELD
    assert plan.items == []


def test_llm_errors_do_not_break_the_plan(monkeypatch, fake_llm):
    def boom():
        raise RuntimeError("network down")

    fake_llm()
    monkeypatch.setattr(llm, "client", boom)
    plan = mapping.propose_fill_plan(FORM, MOCK_FIELDS)
    assert plan_map(plan) == EXPECTED


def test_map_endpoint(no_llm):
    with TestClient(app) as c:
        r = c.post(
            "/api/forms/map",
            json={"form": FORM.model_dump(), "fields": [f.model_dump() for f in MOCK_FIELDS]},
        )
    assert r.status_code == 200
    assert {i["field_id"]: i["vault_key"] for i in r.json()["items"]} == EXPECTED


# --- composite fields (#74) -----------------------------------------------------------------

COMPOSITE_FIELDS = [
    F("cognoms", "Cognoms", context="Dades de la persona sol·licitant"),
    F("tipus_doc", "Tipus d'identificació", "select", options=["DNI", "NIE", "Passaport"]),
    F("num_doc", "Núm. d'identificació"),
    F("dia", "Dia", context="Data de naixement"),
    F("mes", "Mes", context="Data de naixement"),
    F("any", "Any", context="Data de naixement"),
    F("sexe", "Sexe", "radio", options=["H", "D"]),
    F("major", "Major d'edat", "checkbox"),
    F("entitat", "Entitat", context="Dades bancàries (IBAN)"),
    F("oficina", "Oficina", context="Dades bancàries (IBAN)"),
    F("dc", "DC", context="Dades bancàries (IBAN)"),
    F("compte", "Número de compte", context="Dades bancàries (IBAN)"),
    F("lloc_data", "Lloc i data"),
    F("motiu", "Motiu de la sol·licitud"),
    F("adreca_completa", "Adreça completa", context="Domicili"),
]


def plan_templates(plan):
    return {i.field_id: i.template or "{" + i.vault_key + "}" for i in plan.items}


def test_presets_produce_templates_without_the_llm(no_llm):
    plan = mapping.propose_fill_plan(FORM, COMPOSITE_FIELDS)
    got = plan_templates(plan)
    assert got["cognoms"] == "{identitat.primer_cognom} {identitat.segon_cognom?}"
    assert got["tipus_doc"] == "{identitat.nif|doc_type}"
    assert got["num_doc"] == "{identitat.nif}"
    assert [got[f] for f in ("dia", "mes", "any")] == [
        "{identitat.data_naixement|day}", "{identitat.data_naixement|month}", "{identitat.data_naixement|year}",
    ]
    assert got["sexe"].startswith("{identitat.sexe|map:Dona=D,") and "Home=H" in got["sexe"]
    assert got["major"] == "{identitat.data_naixement|is_adult}"
    assert [got[f] for f in ("entitat", "oficina", "dc", "compte")] == [
        "{banc.iban|iban:entity}", "{banc.iban|iban:office}", "{banc.iban|iban:dc}", "{banc.iban|iban:account}",
    ]
    assert got["lloc_data"] == "{adreca.municipi}, {today|date:%d/%m/%Y}"
    assert "motiu" not in got and "adreca_completa" not in got
    cognoms = next(i for i in plan.items if i.field_id == "cognoms")
    assert cognoms.vault_key == "identitat.primer_cognom"
    assert cognoms.keys == ["identitat.primer_cognom", "identitat.segon_cognom"]


def test_split_boxes_need_their_siblings(no_llm):
    lone = [F("dia", "Dia", context="Data de naixement"), F("compte", "Compte", context="Dades bancàries")]
    assert mapping.propose_fill_plan(FORM, lone).items == []


def test_today_preset_only_for_explicit_signing_dates(no_llm):
    plan = mapping.propose_fill_plan(FORM, [
        F("a", "Data"),  # any date: not assumed to be today
        F("b", "Data de signatura"),
        F("c", "Data de signatura", context="Data de naixement"),
    ])
    assert plan_templates(plan) == {"b": "{today|date:%d/%m/%Y}"}


def test_sex_radio_with_unrelated_options_is_not_preset(no_llm):
    plan = mapping.propose_fill_plan(FORM, [F("sexe", "Sexe", "radio", options=["Sí", "No"])])
    assert all(not (i.template or "").startswith("{identitat.sexe|map") for i in plan.items)


def test_doc_type_needs_matching_options(no_llm):
    plan = mapping.propose_fill_plan(FORM, [F("t", "Tipus de document", "select", options=["NIF", "Passaport"])])
    assert plan.items == []


def test_missing_keys_and_missing_use_required_keys_only(no_llm):
    seed([{"key": "identitat.primer_cognom", "value": "Puig"}, {"key": "identitat.data_naixement", "value": "1985-03-21", "value_type": "date"}])
    plan = mapping.propose_fill_plan(FORM, [F("cognoms", "Cognoms"), F("nc", "Nom i cognoms"), F("major", "Major d'edat", "checkbox")])
    assert plan.missing_keys == {
        "cognoms": ["identitat.segon_cognom"],
        "nc": ["identitat.nom", "identitat.segon_cognom"],
    }
    assert plan.missing == ["nc"]  # cognoms only lacks the optional second surname


def test_llm_templates_are_validated(fake_llm):
    fields = [
        F("A", "Camp 1", context="Nom i primer cognom"),
        F("B", "Camp 2"),
        F("C", "Camp 3"),
        F("D", "Accepto", "checkbox"),
        F("E", "Camp 5", context="Telèfon mòbil"),  # context is the evidence for the key (#173)
    ]
    reply = {"items": [
        {"field_id": "A", "template": "{identitat.nom} {identitat.primer_cognom}", "confidence": 0.9},
        {"field_id": "B", "template": "{identitat.nom|eval}", "confidence": 0.9},  # unknown filter
        {"field_id": "C", "template": "{made.up} {identitat.nom}", "confidence": 0.9},  # unknown key
        {"field_id": "D", "template": "{identitat.nom|upper}", "confidence": 0.9},  # checkbox needs a boolean
        {"field_id": "E", "template": "{contacte.telefon}", "confidence": 0.9},  # plain key as template
    ]}
    fake_llm(json.dumps(reply))
    plan = mapping.propose_fill_plan(FORM, fields)
    assert plan_templates(plan) == {"A": "{identitat.nom} {identitat.primer_cognom}", "E": "{contacte.telefon}"}
    e = next(i for i in plan.items if i.field_id == "E")
    assert (e.vault_key, e.template) == ("contacte.telefon", None)


def test_composite_prompt_and_context_never_hold_values(fake_llm):
    """Privacy (#74): neither the mapping prompt nor the agent's fill context carry a value."""
    from app.schemas import FillContext

    seed([
        {"key": "identitat.primer_cognom", "value": SECRET},
        {"key": "identitat.segon_cognom", "value": SECRET + "2"},
        {"key": "banc.iban", "value": "ES91 2100 0418 4502 0005 1332"},
    ])
    fake = fake_llm('{"items": []}')
    plan = mapping.propose_fill_plan(FORM, COMPOSITE_FIELDS)
    ctx = FillContext.from_plan(COMPOSITE_FIELDS, plan).model_dump_json()
    prompt = json.dumps(fake.requests[0]["messages"], ensure_ascii=False)
    for text in (prompt, ctx, plan.model_dump_json()):
        assert SECRET not in text and "2100" not in text and "0418" not in text
    assert '"template":"{identitat.primer_cognom} {identitat.segon_cognom?}"' in ctx


# --- saving form answers (#72) --------------------------------------------------------------


def test_saved_form_answer_autofills_the_next_fill(no_llm):
    """The fill panel's save flow: define the proposed key, write the answer (source form), add
    the field label as an alias. The same form then maps the field to that key, with a value."""
    field = F("carnet", "Núm. carnet biblioteca", context="Dades de la persona sol·licitant")
    first = mapping.propose_fill_plan(FORM, [field])
    assert first.items == [] and first.missing == ["carnet"]

    with TestClient(app) as c:
        assert c.post("/api/vault/unlock", json={"password": "pw"}).status_code == 200
        r = c.post("/api/vault/catalog", json={
            "namespace": "altres", "name": "carnet biblioteca", "label": "Carnet de biblioteca",
            "description": "Número del carnet de biblioteca de la persona.",
        })
        assert r.status_code == 201, r.text
        key = r.json()["key"]
        r = c.post("/api/vault/entries", json={"key": key, "value": "B-0042", "source": "form"})
        assert r.status_code == 201 and r.json()["source"] == "form"
        assert c.post(f"/api/vault/catalog/{key}/aliases", json={"text": field.label}).status_code == 200

    second = mapping.propose_fill_plan(FORM, [field])
    assert plan_map(second) == {"carnet": key} and second.missing == []


# --- Evidence check on LLM answers (#173) ------------------------------------------------------


def test_llm_answers_need_evidence_in_the_label(fake_llm):
    """A key the label does not name is dropped: the model fills any date box with the birth date,
    the only date key (20558 Denúncia per irregularitats laborals)."""
    fields = [
        F("DateField1", "Data d'ingrés", "date"),
        F("DateField2", "Data de cessament", "date"),
        F("naix", "Data naixement sol·licitant", "date"),
        F("comarca", "Comarca"),
        F("numero", "Número"),
        F("correu", "Adreça electrònica a l'efecte de notificació"),
        F("naf", "Núm. NAF de la persona treballadora"),
        F("mobil", "Telèfon mòbil de contacte"),
        F("dom", "Domicili habitual"),
        F("t1", "Camp 9"),
        F("t2", "Camp 10", context="Nom i cognoms de qui denuncia"),
    ]
    reply = {"items": [
        {"field_id": "DateField1", "vault_key": "identitat.data_naixement", "confidence": 0.9},
        {"field_id": "DateField2", "vault_key": "identitat.data_naixement", "confidence": 0.9},
        {"field_id": "naix", "vault_key": "identitat.data_naixement", "confidence": 0.9},
        {"field_id": "comarca", "vault_key": "adreca.provincia", "confidence": 0.9},
        {"field_id": "numero", "vault_key": "adreca.pis_porta", "confidence": 0.9},
        {"field_id": "correu", "vault_key": "contacte.correu_electronic", "confidence": 0.9},
        {"field_id": "naf", "vault_key": "seguretat_social.numero_afiliacio", "confidence": 0.9},
        {"field_id": "mobil", "vault_key": "contacte.telefon", "confidence": 0.9},
        {"field_id": "dom", "vault_key": "adreca.via", "confidence": 0.9},
        {"field_id": "t1", "template": "{identitat.nom} {identitat.primer_cognom}", "confidence": 0.9},
        {"field_id": "t2", "template": "{identitat.nom} {identitat.primer_cognom}", "confidence": 0.9},
    ]}
    fake_llm(json.dumps(reply))
    plan = mapping.propose_fill_plan(FORM, fields)
    assert plan_templates(plan) == {
        "naix": "{identitat.data_naixement}",
        "correu": "{contacte.correu_electronic}",
        "naf": "{seguretat_social.numero_afiliacio}",
        "mobil": "{contacte.telefon}",
        "dom": "{adreca.via}",
        "t2": "{identitat.nom} {identitat.primer_cognom}",  # the context names it
    }
    # Dropped fields stay for the user to fill in.
    assert {"DateField1", "DateField2", "comarca", "numero", "t1"} <= set(plan.missing)


def test_evidence_ignores_generic_words():
    keys = mapping._candidates()
    birth = keys["identitat.data_naixement"]
    assert not mapping._supported(F("x", "Data"), birth)
    assert not mapping._supported(F("x", "Data d'ingrés"), birth)
    assert mapping._supported(F("x", "Fecha de nacimiento"), birth)
    assert mapping._supported(F("x", "Camp 3", context="Data de naixement del menor"), birth)


# --- floor and door, document type and number (#173) ----------------------------------------


def test_floor_and_door_boxes_get_their_part(no_llm):
    plan = mapping.propose_fill_plan(FORM, [F("pis1617", "Pis"), F("porta1618", "Porta")])
    assert plan_templates(plan) == {
        "pis1617": "{adreca.pis_porta|pis_porta:pis}",
        "porta1618": "{adreca.pis_porta|pis_porta:porta}",
    }


def test_a_lone_floor_box_gets_the_whole_value(no_llm):
    plan = mapping.propose_fill_plan(FORM, [F("pis", "Pis")])
    assert plan_templates(plan) == {"pis": "{adreca.pis_porta}"}


def test_document_type_is_mapped_onto_the_form_options(no_llm):
    radio = F("tipus_identificacio1586", "tipus_identificacio1586", "radio", options=["DNI/NIF", "NIE"])
    source = plan_templates(mapping.propose_fill_plan(FORM, [radio]))["tipus_identificacio1586"]
    assert source == "{identitat.nif|doc_type|map:DNI=DNI/NIF,NIE=NIE}"
    assert tpl.render(source, {"identitat.nif": "12345678Z"}) == "DNI/NIF"
    assert tpl.render(source, {"identitat.nif": "X1234567L"}) == "NIE"


def test_document_type_with_two_nie_options_maps_the_dni_only(no_llm):
    radio = F("tipus_identificacio2210", "", "radio", options=["DNI", "NIE comunitari", "NIE no comunitari"])
    source = plan_templates(mapping.propose_fill_plan(FORM, [radio]))["tipus_identificacio2210"]
    assert source == "{identitat.nif|doc_type|map:DNI=DNI}"
    assert tpl.render(source, {"identitat.nif": "X1234567L"}) is None  # which NIE is unknown


def test_repeated_document_boxes_fill_the_first_only(fake_llm):
    # 9070: the applicant's pair, then two other people's with the same labels and no context.
    fields = []
    for n in (1586, 1626, 1628):
        fields += [
            F(f"tipus_identificacio{n}", f"tipus_identificacio{n}", "radio", options=["DNI/NIF", "NIE"]),
            F(f"num_identificacio{n + 1}", "Número identificador del document - lletra"),
        ]
    fake = fake_llm(json.dumps({"items": []}))
    plan = mapping.propose_fill_plan(FORM, [*fields, F("obs", "Observacions")])
    assert plan_templates(plan) == {
        "tipus_identificacio1586": "{identitat.nif|doc_type|map:DNI=DNI/NIF,NIE=NIE}",
        "num_identificacio1587": "{identitat.nif}",
    }
    repeats = {"tipus_identificacio1626", "num_identificacio1627", "tipus_identificacio1628", "num_identificacio1629"}
    assert repeats <= set(plan.missing)
    asked = json.loads(fake.requests[0]["messages"][1]["content"])["fields"]
    assert [f["field_id"] for f in asked] == ["obs"]  # the model is not asked about the repeats


# --- whose section (#129, #136) ---------------------------------------------------------------


@pytest.mark.parametrize(
    "context, other",
    [  # section headings read from the hero forms (#10)
        ("Dades de la persona que interposa la denúncia", False),
        ("Dades d’identificació de l’empresa", True),
        ("Dades del/de la propietari/ària o posseïdor/a de l'animal", False),
        ("Dades de l'animal que s'ha d'inscriure", True),
        ("Dades de la persona convivent en parella estable - primera persona sol·licitant › Adreça", False),
        ("Dades de la persona convivent en parella estable - segona persona sol·licitant › Adreça", True),
        ("Fill en comú", True),
        ("Dades de la persona soŀlicitant", False),
        ("Dades del/de la representant legal de la persona sol·licitant", True),
        ("Dades de la persona física que actua en nom de la persona sol·licitant (si escau)", True),
        ("Autorització d'altres membres de la unitat de convivència familiar", True),
        ("Dades generals de la cooperativa o la societat laboral", True),
        ("Objecte de la sol·licitud › Dades bancàries", False),
        ("Dades bancàries · Nom de l'entitat bancària", False),
        ("C) CANVI DE DOMICILI", False),
        ("D) CANVI DE DOCUMENT IDENTIFICATIU · Nou document:", False),
        ("Altres dades · Inclou fills menors de 18 anys.", False),  # help text, not the section
        ("Dades de la persona sol·licitant › Dades del fill", True),  # the inner heading decides
    ],
)
def test_someone_elses_section(context, other):
    assert mapping.someone_else(context) is other


def test_company_section_gets_nothing_from_the_vault(fake_llm):
    # 20558: the same labels in the user's section and in the company's.
    user, company = "Dades de la persona que interposa la denúncia", "Dades d’identificació de l’empresa"
    fields = [
        F("loc1", "Localitat", context=user),
        F("cp1", "Codi postal", context=user),
        F("dom1", "Domicili", context=user),
        F("empresa", "Nom de l'empresa", context=company),
        F("loc2", "Localitat", context=company),
        F("cp2", "Codi postal", context=company),
        F("prov2", "Província", context=company),
        F("dom2", "Domicili social", context=company),
    ]
    fake = fake_llm(json.dumps({"items": []}))
    plan = mapping.propose_fill_plan(FormRef(kind="pdf", ref="20558"), fields)
    assert plan_templates(plan) == {
        "loc1": "{adreca.municipi}", "cp1": "{adreca.codi_postal}", "dom1": "{adreca.via}",
    }
    assert {"empresa", "loc2", "cp2", "prov2", "dom2"} <= set(plan.missing)
    assert not fake.requests  # nothing left for the model: the company fields are not sent


def test_a_pdf_section_heading_is_not_evidence_for_a_key(fake_llm):
    # 9070: "Número" (street number) under "C) CANVI DE DOMICILI"; "domicili" is an alias of adreca.via.
    fake_llm(json.dumps({"items": [{"field_id": "numero", "vault_key": "adreca.via", "confidence": 0.9}]}))
    field = F("numero1614", "Número", context="C) CANVI DE DOMICILI")
    field = field.model_copy(update={"field_id": "numero"})
    assert mapping.propose_fill_plan(FormRef(kind="pdf", ref="9070"), [field]).items == []


def test_full_name_labels_with_a_qualifier(no_llm):
    fields = [
        F("qui", "Nom i cognoms de qui denuncia"),
        F("denunciant", "Nom i cognoms de la persona denunciant"),
        F("repr", "Nom i cognoms de la persona representant"),
    ]
    got = plan_templates(mapping.propose_fill_plan(FORM, fields))
    name = "{identitat.nom} {identitat.primer_cognom} {identitat.segon_cognom?}"
    assert got == {"qui": name, "denunciant": name}
