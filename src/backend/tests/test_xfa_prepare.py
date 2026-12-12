"""#165: blank XFA forms are prepared so that pdf.js can save every field."""

import io
from pathlib import Path

from pypdf import PdfReader

from app.forms import service, xfa

DEMO = Path(__file__).resolve().parents[2] / "frontend/public/demo/capitalcoop-sollicitud.pdf"


def packets(data: bytes) -> dict[str, str]:
    r = PdfReader(io.BytesIO(data))
    if r.is_encrypted:
        r.decrypt("")
    arr = r.trailer["/Root"]["/AcroForm"]["/XFA"]
    return {str(arr[i]): arr[i + 1].get_object().get_data().decode() for i in range(0, len(arr) - 1, 2)}


def test_template_and_datasets_rules():
    tpl = '<field name="a"><bind match="none"\n/></field><field name="b"><bind match="dataRef" ref="$.X.Y"\n/></field>'
    assert xfa.prepare_template(tpl) == ('<field name="a"></field><field name="b"></field>', 2)
    blank = '<xfa:datasets><xfa:data><F><a/><chk>0</chk></F></xfa:data></xfa:datasets>'
    assert xfa.prepare_datasets(blank) == ('<xfa:datasets><xfa:data></xfa:data></xfa:datasets>', True)
    filled = '<xfa:datasets><xfa:data><F><a>Marta</a></F></xfa:data></xfa:datasets>'
    assert xfa.prepare_datasets(filled) == (filled, False)


def test_the_original_capitalcoop_form_is_prepared_once():
    prepared = xfa.prepare(DEMO.read_bytes())
    assert prepared is not None
    p = packets(prepared)
    assert 'match="none"' not in p["template"] and 'match="dataRef"' not in p["template"]
    assert "<TXT_Nom" not in p["datasets"]  # the empty skeleton is gone
    assert not PdfReader(io.BytesIO(prepared)).is_encrypted
    assert xfa.prepare(prepared) is None  # idempotent


def test_other_pdfs_are_left_alone():
    acro = Path(__file__).resolve().parents[2] / "frontend/public/demo/test-acroform.pdf"
    assert xfa.prepare(acro.read_bytes()) is None
    assert xfa.prepare(b"%PDF-1.4 not really") is None


def test_uploads_are_prepared():
    form = service.store_upload("x.pdf", DEMO.read_bytes())
    assert form.pdf_kind == "xfa"
    assert 'match="none"' not in packets(service.stored_path(form.ref).read_bytes())["template"]


def test_prepare_endpoint_stores_nothing(tmp_path):
    from fastapi.testclient import TestClient

    from app.main import app

    before = set(service._forms_dir().iterdir())
    with TestClient(app) as c:
        r = c.post("/api/forms/prepare", files={"file": ("mine.pdf", DEMO.read_bytes(), "application/pdf")})
        assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
        assert 'match="none"' not in packets(r.content)["template"]
        assert c.post("/api/forms/prepare", files={"file": ("x.pdf", b"nope", "application/pdf")}).status_code == 400
    assert set(service._forms_dir().iterdir()) == before


def test_forms_stored_before_are_prepared_when_served():
    from fastapi.testclient import TestClient

    from app.main import app

    ref = f"{'a' * 32}.pdf"
    path = service._forms_dir() / ref
    path.write_bytes(DEMO.read_bytes())  # as stored before #165
    try:
        with TestClient(app) as c:
            r = c.get(f"/api/forms/files/{ref}")
        assert r.status_code == 200 and 'match="none"' not in packets(r.content)["template"]
    finally:
        path.unlink()
