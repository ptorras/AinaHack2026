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
