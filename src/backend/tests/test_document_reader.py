"""#157: personal data from a document's text; the model sees placeholders only."""

import io
import json

import pytest
from pypdf import PdfWriter

from app.agents import anonymiser, document_reader
from app.agents.anonymiser import regex_spans
from app.vault.documents import InvalidDocument
from tests.test_mapping import fake_llm  # noqa: F401  (fixture)
from tests.test_vault_crud import unlocked_client

TEXT = ("CERTIFICAT D'EMPADRONAMENT. La senyora Montserrat Vilaplana, amb DNI 47823156K i telèfon "
        "634 218 907, consta inscrita a Sabadell. Signat: el secretari, DNI 39184527L.")


@pytest.fixture(autouse=True)
def regexes_and_a_fake_name_model(monkeypatch):
    """No real PII model in tests: regexes plus a name 'model'."""
    def names(text):
        i = text.find("Montserrat Vilaplana")
        return [anonymiser.Span(i, i + 20, "NOM")] if i >= 0 else []

    monkeypatch.setattr(anonymiser, "model_spans", names)
    monkeypatch.setattr(anonymiser, "regex_spans", regex_spans)


def reply(*items):
    return json.dumps({"items": [dict(zip(("marker", "label", "field_type", "context"), i)) for i in items]})


def test_reads_the_subjects_data_and_the_model_sees_no_value(fake_llm):  # noqa: F811
    llm = fake_llm(reply(
        ("[NOM_1]", "Nom i cognoms", "text", "Certificat d'empadronament, persona inscrita"),
        ("[DNI_1]", "DNI", "text", "Persona inscrita"),
        ("[TELEFON_1]", "Telèfon 634 218 907", "text", ""),  # carries a value: dropped
        ("[NOM_7]", "Inventat", "text", ""),  # no such marker: dropped
    ))
    got = document_reader.read_text(TEXT)
    sent = json.dumps(llm.requests, ensure_ascii=False)
    for value in ["Montserrat", "47823156K", "634 218 907", "39184527L"]:
        assert value not in sent
    assert "[NOM_1]" in sent and "Sabadell" in sent
    assert [(f.field_id, f.label) for f in got.fields] == [("[NOM_1]", "Nom i cognoms"), ("[DNI_1]", "DNI")]
    assert got.values == {"[NOM_1]": "Montserrat Vilaplana", "[DNI_1]": "47823156K"}


def test_a_scan_has_no_text():
    with pytest.raises(InvalidDocument, match="escanejat"):
        document_reader.read_text("  \n \n")


def test_endpoint_reads_a_stored_pdf(fake_llm):  # noqa: F811
    llm = fake_llm(reply(("[DNI_1]", "DNI", "text", "")))
    w = PdfWriter()
    w.add_blank_page(200, 200)
    buf = io.BytesIO()
    w.write(buf)
    with unlocked_client() as c:
        doc = c.post("/api/vault/documents", files={"file": ("x.pdf", buf.getvalue(), "application/pdf")}).json()
        r = c.post(f"/api/vault/documents/{doc['id']}/read-text")
        assert r.status_code == 422 and "escanejat" in r.json()["detail"]  # a blank page: no text
    # With text (the PDF text layer is stubbed: writing one with pypdf needs fonts).
    with unlocked_client() as c, pytest.MonkeyPatch.context() as mp:
        mp.setattr(document_reader, "extract_text", lambda data, mime: "Sol·licitant amb DNI 47823156K i més text.")
        doc = c.post("/api/vault/documents", files={"file": ("y.pdf", buf.getvalue() + b" ", "application/pdf")}).json()
        r = c.post(f"/api/vault/documents/{doc['id']}/read-text")
        assert r.status_code == 200, r.text
        assert r.json()["values"] == {"[DNI_1]": "47823156K"}
        # The local model can't be loaded: refused with how to fix it, nothing sent to the LLM.
        def missing(_text):
            raise anonymiser.ModelUnavailable("Falta el model local d'anonimització: make setup")

        mp.setattr(anonymiser, "model_spans", missing)
        sent = len(llm.requests)
        r = c.post(f"/api/vault/documents/{doc['id']}/read-text")
        assert r.status_code == 503 and "make setup" in r.json()["detail"]
        assert len(llm.requests) == sent


def test_types_and_honorifics(fake_llm, monkeypatch):  # noqa: F811
    # The model's name span includes the honorific.
    monkeypatch.setattr(anonymiser, "model_spans", lambda t: [anonymiser.Span(t.find("Sra."), t.find(","), "NOM")])
    fake_llm(reply(("[NOM_1]", "Nom i cognoms", "text", ""), ("[DNI_1]", "DNI", "number", "")))
    got = document_reader.read_text("Dades de la Sra. Montserrat Vilaplana, amb DNI 47823156K, interessada.")
    assert got.values["[NOM_1]"] == "Montserrat Vilaplana"
    assert [f.field_type for f in got.fields] == ["text", "text"]  # a DNI is not a number


def test_repeated_labels_and_codes(fake_llm):  # noqa: F811
    fake_llm(reply(("[NOM_1]", "Nom i cognoms", "text", ""), ("[DNI_1]", "Nom i cognoms", "text", ""),
                   ("[TELEFON_1]", "Telèfon", "number", "")))
    got = document_reader.read_text(TEXT)
    assert [f.field_id for f in got.fields] == ["[NOM_1]", "[TELEFON_1]"]  # the repeated label is dropped
    assert document_reader._NUMBER.fullmatch("08003") is None and document_reader._NUMBER.fullmatch("28415.62")


def test_values_read_in_clear_must_be_in_the_text(fake_llm):  # noqa: F811
    fake_llm(json.dumps({"items": [
        {"text": "inscrita a Sabadell", "label": "Inscrita a"},  # the printed label is stripped
        {"text": "Terrassa", "label": "Lloc de naixement"},  # not in the text: invented
        {"text": "[DNI_1]", "label": "DNI"},  # a marker is not a value
    ]}))
    got = document_reader.read_text(TEXT)
    assert got.values == {"[TEXT_1]": "Sabadell"}
