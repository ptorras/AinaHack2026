import io
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app
from tests.fixtures.make_pdf import write_sample

DEMO_DOCX = Path(__file__).parents[2] / "frontend/public/demo/TEC038_memoriaM1_2026.docx"

DOC = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
  xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml"><w:body>
<w:p><w:r><w:t>Dades de la persona</w:t></w:r></w:p>
<w:p><w:r><w:t>Nom i cognoms</w:t></w:r></w:p>
<w:sdt><w:sdtPr><w:id w:val="11"/></w:sdtPr>
  <w:sdtContent><w:p><w:r><w:t>VALOR-SECRET</w:t></w:r></w:p></w:sdtContent></w:sdt>
<w:p><w:r><w:t>DNI: </w:t></w:r><w:sdt><w:sdtPr><w:id w:val="12"/></w:sdtPr>
  <w:sdtContent><w:r><w:t>12345678Z</w:t></w:r></w:sdtContent></w:sdt></w:p>
<w:sdt><w:sdtPr><w:alias w:val="Data de naixement"/><w:id w:val="13"/><w:date/></w:sdtPr>
  <w:sdtContent><w:p/></w:sdtContent></w:sdt>
<w:sdt><w:sdtPr><w:id w:val="14"/><w:dropDownList>
  <w:listItem w:displayText="Barcelona" w:value="08"/><w:listItem w:displayText="Girona" w:value="17"/>
  </w:dropDownList></w:sdtPr><w:sdtContent><w:p/></w:sdtContent></w:sdt>
<w:sdt><w:sdtPr><w:id w:val="15"/><w14:checkbox/></w:sdtPr><w:sdtContent><w:p/></w:sdtContent></w:sdt>
</w:body></w:document>"""


def docx_bytes(document_xml: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", document_xml)
    return buf.getvalue()


def upload(c: TestClient, name: str, data: bytes):
    return c.post("/api/forms/upload", files={"file": (name, data)})


def test_docx_content_controls():
    with TestClient(app) as c:
        ref = upload(c, "form.docx", docx_bytes(DOC)).json()
        assert ref["kind"] == "docx"
        r = c.post("/api/forms/inspect", json=ref)
    assert r.status_code == 200
    fields = r.json()
    assert "VALOR-SECRET" not in r.text and "12345678Z" not in r.text  # D6: never read values
    assert [(f["field_id"], f["label"], f["field_type"]) for f in fields] == [
        ("sdt:11", "Nom i cognoms", "text"),
        ("sdt:12", "DNI:", "text"),
        ("sdt:13", "Data de naixement", "date"),
        ("sdt:14", "DNI:", "select"),
        ("sdt:15", "DNI:", "checkbox"),
    ]
    assert fields[0]["context"] == "Dades de la persona"
    assert fields[3]["options"] == ["Barcelona", "Girona"]


@pytest.mark.skipif(not DEMO_DOCX.exists(), reason="demo DOCX not present")
def test_demo_docx_has_25_labelled_fields():
    with TestClient(app) as c:
        ref = upload(c, DEMO_DOCX.name, DEMO_DOCX.read_bytes()).json()
        fields = c.post("/api/forms/inspect", json=ref).json()
    assert len(fields) == 25
    assert fields[0]["label"] == "Nom de l’empresa o entitat"
    assert all(f["label"] and not f["label"].startswith("Camp ") for f in fields)


def test_acroform_pdf(tmp_path):
    pdf = tmp_path / "f.pdf"
    write_sample(pdf)
    with TestClient(app) as c:
        ref = upload(c, "f.pdf", pdf.read_bytes()).json()
        r = c.post("/api/forms/inspect", json=ref)
    assert ref["kind"] == "pdf" and r.status_code == 200 and len(r.json()) > 0


def test_rejects_bad_input():
    with TestClient(app) as c:
        assert upload(c, "x.exe", b"MZ").status_code == 400
        assert (
            c.post(
                "/api/forms/inspect", json={"kind": "pdf", "ref": "../../etc/passwd"}
            ).status_code
            == 400
        )
        missing = {"kind": "pdf", "ref": "0" * 32 + ".pdf"}
        assert c.post("/api/forms/inspect", json=missing).status_code == 404
        assert (
            c.post("/api/forms/inspect", json={"kind": "web", "ref": "http://x"}).status_code == 400
        )


def test_stored_form_is_served_back_for_the_viewer():
    with TestClient(app) as c:
        data = docx_bytes(DOC)
        ref = upload(c, "form.docx", data).json()["ref"]
        res = c.get(f"/api/forms/files/{ref}")
        assert res.status_code == 200 and res.content == data
        assert res.headers["content-type"].startswith("application/vnd.openxmlformats")
        assert c.get("/api/forms/files/..%2Fsecret.pdf").status_code in (400, 404)
        assert c.get("/api/forms/files/not-a-ref.pdf").status_code == 400
        assert c.get(f"/api/forms/files/{'0' * 32}.pdf").status_code == 404


# ------------------------------------------------------------------ Word download (#106)


def test_word_download_tags_the_tramit_and_keeps_every_part():
    from app.forms.office import read_custom_properties

    original = DEMO_DOCX.read_bytes()
    with TestClient(app) as c:
        ref = upload(c, DEMO_DOCX.name, original).json()["ref"]
        res = c.get(
            f"/api/forms/files/{ref}/word",
            params={"procedure": "10124", "title": "Memòria «tècnica» & pressupost"},
        )
        assert res.status_code == 200, res.text
        assert res.headers["content-disposition"].startswith("attachment;")
        assert "filename*=UTF-8''Mem%C3%B2ria" in res.headers["content-disposition"]
        assert read_custom_properties(res.content) == {
            "AinaProcedure": "10124",
            "AinaTitle": "Memòria «tècnica» & pressupost",
        }
        # Still the same form: same fields.
        tagged = c.post(
            "/api/forms/upload", files={"file": ("t.docx", res.content)}
        ).json()
        assert len(c.post("/api/forms/inspect", json=tagged).json()) == 25
        # Tagging again replaces the values instead of adding properties.
        again = c.get(f"/api/forms/files/{tagged['ref']}/word", params={"procedure": "7"})
        assert read_custom_properties(again.content) == {
            "AinaProcedure": "7",
            "AinaTitle": "Memòria «tècnica» & pressupost",
        }
    with zipfile.ZipFile(io.BytesIO(original)) as a, zipfile.ZipFile(io.BytesIO(res.content)) as b:
        for name in a.namelist():
            if name not in ("[Content_Types].xml", "_rels/.rels", "docProps/custom.xml"):
                assert a.read(name) == b.read(name), name
        assert "docProps/custom.xml" in b.read("[Content_Types].xml").decode()
        assert "custom-properties" in b.read("_rels/.rels").decode()


def test_word_download_refuses_bad_input():
    with TestClient(app) as c:
        ref = upload(c, "form.docx", docx_bytes(DOC)).json()["ref"]
        assert c.get(f"/api/forms/files/{ref}/word", params={"procedure": "../x"}).status_code == 400
        assert c.get(f"/api/forms/files/{ref}/word").status_code == 200  # no tràmit: still opens
        assert c.get(f"/api/forms/files/{'0' * 32}.docx/word").status_code == 404
        assert upload(c, "fake.docx", b"not a zip").status_code == 400


def test_word_download_lifts_forms_protection_only():
    """"Filling in forms" protection makes Word refuse the add-in's writes (#106): the download
    drops it and keeps every other part; other protections stay."""
    from app.forms.office import unprotect_forms

    def with_settings(xml: bytes) -> bytes:
        out = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(DEMO_DOCX.read_bytes())) as src, zipfile.ZipFile(out, "w") as z:
            for info in src.infolist():
                z.writestr(info, xml if info.filename == "word/settings.xml" else src.read(info.filename))
        return out.getvalue()

    with zipfile.ZipFile(DEMO_DOCX) as z:
        settings = z.read("word/settings.xml")
    lock = b'<w:documentProtection w:edit="forms" w:enforcement="1" w:hash="x" w:salt="y"/>'
    protected = with_settings(settings.replace(b"<w:zoom", lock + b"<w:zoom", 1))
    assert lock in zipfile.ZipFile(io.BytesIO(protected)).read("word/settings.xml")

    lifted = unprotect_forms(protected)
    with zipfile.ZipFile(io.BytesIO(protected)) as a, zipfile.ZipFile(io.BytesIO(lifted)) as b:
        assert b.read("word/settings.xml") == settings
        for name in a.namelist():
            if name != "word/settings.xml":
                assert a.read(name) == b.read(name), name

    read_only = with_settings(settings.replace(b"<w:zoom", lock.replace(b"forms", b"readOnly") + b"<w:zoom", 1))
    assert unprotect_forms(read_only) == read_only
    assert unprotect_forms(DEMO_DOCX.read_bytes()) == DEMO_DOCX.read_bytes()  # nothing to lift
