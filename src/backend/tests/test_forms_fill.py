"""#17: fetch a catalogue PDF, report its kind, and fill it server-side with consented vault
values plus the user's typed answers, without values in logs or error bodies."""

import io
import logging
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader
from sqlalchemy import select

from app.db import AppSession
from app.forms import service as forms
from app.main import app
from app.schemas import FillConsent, FillPlan, FillPlanItem, FormRef, VaultEntryWrite
from app.vault import consent, session
from app.vault import service as vault
from app.vault.models import AuditLog
from tests.fixtures.make_pdf import write_sample

SECRETS = {"identitat.nif": "99887766K", "identitat.nom": "Aina-Secreta"}
ANSWER = "Cognom-Teclejat"


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture
def pdf_bytes(tmp_path: Path) -> bytes:
    return write_sample(tmp_path / "form.pdf").read_bytes()


def _upload(c: TestClient, data: bytes, name: str = "form.pdf"):
    return c.post("/api/forms/upload", files={"file": (name, data)})


@pytest.fixture
def secrets():
    session.unlock("pw")
    for k, v in SECRETS.items():
        vault.create(VaultEntryWrite(key=k, value=v))


def _token(form: FormRef, approved=("nom", "nif")) -> str:
    plan = FillPlan(form=form, items=[
        FillPlanItem(field_id="nom", vault_key="identitat.nom"),
        FillPlanItem(field_id="nif", vault_key="identitat.nif"),
    ], missing=["cognoms"])
    return consent.issue(FillConsent(plan=plan, approved_field_ids=list(approved))).token


# ------------------------------------------------------------------ pdf_kind on upload


@pytest.mark.parametrize("kind", ["acroform", "xfa", "flat"])
def test_upload_reports_pdf_kind(client, tmp_path, kind):
    data = write_sample(tmp_path / "f.pdf", xfa=kind == "xfa", flat=kind == "flat").read_bytes()
    r = _upload(client, data)
    assert r.status_code == 200
    assert r.json()["pdf_kind"] == kind


def test_upload_rejects_non_pdf_and_broken_pdf(client):
    assert _upload(client, b"<html>not a pdf</html>").status_code == 400
    assert _upload(client, b"%PDF-1.7 garbage").status_code == 400


# ------------------------------------------------------------------ fetch


def _mock(monkeypatch, handler):
    monkeypatch.setattr(
        forms, "_client",
        lambda: httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False),
    )


def test_fetch_stores_pdf_and_follows_allowed_redirect(client, monkeypatch, pdf_bytes):
    def handler(req: httpx.Request):
        if req.url.path == "/old.pdf":
            return httpx.Response(302, headers={"location": "https://web.gencat.cat/new.pdf"})
        return httpx.Response(200, content=pdf_bytes)

    _mock(monkeypatch, handler)
    r = client.post("/api/forms/fetch", params={"url": "http://tramits.gencat.cat/old.pdf"})
    assert r.status_code == 200, r.text
    ref = r.json()
    assert ref["kind"] == "pdf" and ref["pdf_kind"] == "acroform"
    assert client.post("/api/forms/inspect", json=ref).status_code == 200


def test_fetch_unwraps_gencat_redirect_links(client, monkeypatch, pdf_bytes):
    def handler(req: httpx.Request):
        assert (req.url.host, req.url.path) == ("web.gencat.cat", "/shared/OVT/f.pdf")
        return httpx.Response(200, content=pdf_bytes)

    _mock(monkeypatch, handler)
    r = client.post("/api/forms/fetch", params={"url": "https://web.gencat.cat/redirect?uri=/shared/OVT/f.pdf"})
    assert r.status_code == 200, r.text


def test_fetch_stores_docx(client, monkeypatch):
    docx = (Path(__file__).parents[2] / "frontend/public/demo/TEC038_memoriaM1_2026.docx").read_bytes()
    _mock(monkeypatch, lambda req: httpx.Response(200, content=docx))
    r = client.post("/api/forms/fetch", params={"url": "https://accio.gencat.cat/f.docx"})
    assert r.status_code == 200, r.text
    assert r.json()["kind"] == "docx" and r.json()["ref"].endswith(".docx")


@pytest.mark.parametrize("url", [
    "https://evil.example.com/f.pdf",
    "https://gencat.cat.evil.com/f.pdf",
    "file:///etc/passwd",
    "ftp://web.gencat.cat/f.pdf",
    "not a url",
])
def test_fetch_refuses_hosts_outside_allow_list(client, monkeypatch, url):
    _mock(monkeypatch, lambda req: pytest.fail(f"request sent to {req.url}"))
    assert client.post("/api/forms/fetch", params={"url": url}).status_code == 400


def test_fetch_refuses_redirect_off_allow_list(client, monkeypatch):
    def handler(req):
        if req.url.host == "web.gencat.cat":
            return httpx.Response(302, headers={"location": "http://169.254.169.254/latest"})
        pytest.fail(f"request sent to {req.url}")

    _mock(monkeypatch, handler)
    r = client.post("/api/forms/fetch", params={"url": "https://web.gencat.cat/f.pdf"})
    assert r.status_code == 400


@pytest.mark.parametrize("response, status", [
    (httpx.Response(200, content=b"<!doctype html><html>Tramit</html>"), 400),
    (httpx.Response(404), 400),
    (httpx.Response(200, content=b"%PDF" + b"0" * (forms.MAX_UPLOAD + 1)), 400),
])
def test_fetch_refuses_bad_responses(client, monkeypatch, response, status):
    _mock(monkeypatch, lambda req: response)
    r = client.post("/api/forms/fetch", params={"url": "https://web.gencat.cat/f.pdf"})
    assert r.status_code == status


def test_fetch_network_error_is_502(client, monkeypatch):
    def handler(req):
        raise httpx.ConnectError("down")

    _mock(monkeypatch, handler)
    r = client.post("/api/forms/fetch", params={"url": "https://web.gencat.cat/f.pdf"})
    assert r.status_code == 502


# ------------------------------------------------------------------ fill


def test_fill_writes_vault_values_and_answers_then_deletes_output(client, secrets, monkeypatch, pdf_bytes):
    form = FormRef(**_upload(client, pdf_bytes).json())
    token = _token(form)
    outputs = []
    real_fill = forms.fill
    monkeypatch.setattr(forms, "fill", lambda *a: outputs.append(real_fill(*a)) or outputs[-1])

    r = client.post("/api/forms/fill", json={
        "consent_token": token,
        "answers": {"cognoms": ANSWER, "nif": "11111111H"},
    })
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["cache-control"] == "no-store"

    fields = PdfReader(io.BytesIO(r.content)).get_fields()
    assert fields["nom"]["/V"] == SECRETS["identitat.nom"]
    assert fields["cognoms"]["/V"] == ANSWER
    assert fields["nif"]["/V"] == "11111111H"  # the typed answer wins over the vault value
    assert outputs and not outputs[0].exists()


def test_fill_token_is_single_use(client, secrets, pdf_bytes):
    form = FormRef(**_upload(client, pdf_bytes).json())
    token = _token(form)
    assert client.post("/api/forms/fill", json={"consent_token": token}).status_code == 200
    assert client.post("/api/forms/fill", json={"consent_token": token}).status_code == 403
    assert client.post("/api/forms/fill", json={"consent_token": "nope"}).status_code == 403


@pytest.mark.parametrize("kind", ["xfa", "flat"])
def test_fill_refuses_non_acroform_without_decrypting(client, secrets, tmp_path, kind):
    data = write_sample(tmp_path / "f.pdf", xfa=kind == "xfa", flat=kind == "flat").read_bytes()
    form = FormRef(**_upload(client, data).json())
    token = _token(form)
    r = client.post("/api/forms/fill", json={"consent_token": token})
    assert r.status_code == 400
    assert kind in r.json()["detail"]
    with AppSession() as db:  # refused before any vault value was decrypted
        assert db.scalars(select(AuditLog)).all() == []


def test_fill_never_echoes_values(client, secrets, pdf_bytes, caplog):
    caplog.set_level(logging.DEBUG)
    form = FormRef(**_upload(client, pdf_bytes).json())
    bad_radio = "Valor-Radio-Secret"
    bodies = [
        client.post("/api/forms/fill", json={
            "consent_token": _token(form), "answers": {"sexe": bad_radio},
        }).text,
        client.post("/api/forms/fill", json={
            "consent_token": _token(form), "answers": {"no_such_field": ANSWER},
        }).text,
    ]
    assert all('"detail"' in b for b in bodies)
    leaked = [*SECRETS.values(), ANSWER, bad_radio]
    for text in [*bodies, *(rec.getMessage() for rec in caplog.records)]:
        assert not any(v in text for v in leaked), text
