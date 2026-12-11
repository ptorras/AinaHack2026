"""#78: plain-language field explanations."""

import json

import pytest
from fastapi.testclient import TestClient

from app.agents import field_help, llm
from app.config import get_settings
from app.main import app
from app.schemas import FormField, FormRef
from tests.test_mapping import FakeLLM

FORM = FormRef(kind="pdf", ref="/demo/x.pdf")
FIELDS = [
    FormField(field_id="cp", label="C.P.", context="Domicili fiscal"),
    FormField(field_id="iae", label="Epígraf IAE"),
]


@pytest.fixture(autouse=True)
def _clear_cache():
    field_help._CACHE.clear()


@pytest.fixture
def fake(monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_api_key", "test")

    def install(*replies):
        f = FakeLLM(*replies)
        monkeypatch.setattr(llm, "client", lambda: f)
        return f

    return install


def reply(**items):
    return json.dumps({"items": [{"field_id": k, "explanation": v} for k, v in items.items()]})


def test_explains_and_drops_unknown_fields(fake):
    f = fake(reply(cp="El codi postal  del teu domicili fiscal, 5 xifres.", nope="x"))
    got = field_help.explain(FORM, FIELDS, "Ajuts a cooperatives")
    assert got == {"cp": "El codi postal del teu domicili fiscal, 5 xifres."}
    sent = f.requests[0]["messages"][1]["content"]
    assert "Domicili fiscal" in sent and "Ajuts a cooperatives" in sent
    assert f.requests[0]["reasoning_effort"] == "none"


def test_cache_avoids_a_second_call(fake):
    fake(reply(cp="A.", iae="B."))
    first = field_help.explain(FORM, FIELDS)
    f2 = fake()  # no replies queued: any call would fail
    assert field_help.explain(FORM, FIELDS) == first and not f2.requests


def test_invalid_json_is_retried_once(fake):
    f = fake("not json", reply(iae="L'activitat econòmica."))
    assert field_help.explain(FORM, FIELDS) == {"iae": "L'activitat econòmica."}
    assert len(f.requests) == 2


def test_llm_failure_returns_nothing(monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_api_key", "test")

    def boom():
        raise RuntimeError("down")

    monkeypatch.setattr(llm, "client", boom)
    assert field_help.explain(FORM, FIELDS) == {}


def test_no_api_key_means_no_call(monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_api_key", "")
    assert field_help.explain(FORM, FIELDS) == {}


def test_big_forms_are_batched(fake):
    many = [FormField(field_id=f"f{i}", label=f"Camp {i}") for i in range(field_help.BATCH + 5)]
    f = fake(reply(f0="a"), reply(**{f"f{field_help.BATCH}": "b"}))
    got = field_help.explain(FORM, many)
    assert len(f.requests) == 2 and got == {"f0": "a", f"f{field_help.BATCH}": "b"}


def test_endpoint(fake):
    fake(reply(cp="El codi postal."))
    r = TestClient(app).post(
        "/api/forms/explain",
        json={"form": FORM.model_dump(), "fields": [f.model_dump() for f in FIELDS]},
    )
    assert r.status_code == 200 and r.json() == {"explanations": {"cp": "El codi postal."}}
