"""#69: the chat's opening guide for a form (grouped blanks, never values)."""

import json

import pytest
from fastapi.testclient import TestClient

from app.agents import fill_overview, llm
from app.config import get_settings
from app.main import app
from app.schemas import FillContext, FillFieldState, FormRef
from tests.test_mapping import FakeLLM

FORM = FormRef(kind="pdf", ref="/demo/x.pdf")


def _field(fid, status, label="", context=""):
    return FillFieldState(field_id=fid, label=label, context=context, status=status)


FILL = FillContext(
    form=FORM,
    fields=[
        _field("nif", "autofill", "NIF"),
        _field("via", "missing_value", "Via", "Domicili"),
        _field("cp", "missing_value", "C.P.", "Domicili"),
        _field("iban", "unmapped", "IBAN", "Dades bancàries"),
        _field("fax", "unmapped", "Fax", "Domicili"),
        _field("tel", "answered", "Telèfon"),
        _field("rep", "skipped", "Representant"),
    ],
)
PENDING = ["via", "cp", "iban", "fax"]


@pytest.fixture(autouse=True)
def _clear_cache():
    fill_overview._CACHE.clear()


@pytest.fixture
def fake(monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_api_key", "test")

    def install(*replies):
        f = FakeLLM(*replies)
        monkeypatch.setattr(llm, "client", lambda: f)
        return f

    return install


def reply(groups, optional=()):
    return json.dumps(
        {
            "groups": [{"title": t, "why": w, "field_ids": ids} for t, w, ids in groups],
            "optional": list(optional),
        }
    )


def _ids(ov):
    return [i for g in ov.groups for i in g.field_ids]


def test_groups_pending_fields_and_flags_optional(fake):
    f = fake(
        reply(
            [("Adreça", "On rebràs les cartes.", ["cp", "via", "fax"]), ("Banc", "Pel pagament.", ["iban"])],
            optional=["fax"],
        )
    )
    ov = fill_overview.overview(FILL, "Ajuts")
    assert [(g.title, g.field_ids) for g in ov.groups] == [
        ("Adreça", ["via", "cp", "fax"]),  # form order
        ("Banc", ["iban"]),
    ]
    assert ov.optional == ["fax"]
    assert ov.groups[0].why == "On rebràs les cartes."
    # One line: the groups and the optional fields are shown as cards, not repeated in the text.
    assert ov.message.startswith("Falten 4 camps en 2 blocs") and "\n" not in ov.message
    assert "Adreça" not in ov.message and "Fax" not in ov.message
    sent = f.requests[0]["messages"][1]["content"]
    assert "Ajuts" in sent and f.requests[0]["reasoning_effort"] == "none"
    # Only the blanks go to the model: filled, answered and skipped fields stay out.
    assert all(x not in sent for x in ('"nif"', '"tel"', '"rep"'))


def test_every_pending_field_is_in_exactly_one_group(fake):
    fake(
        reply(
            [
                ("Adreça", "", ["via", "via", "nope", "tel"]),  # dup, unknown, not pending
                ("Altra", "", ["via"]),  # already used
                ("", "", ["cp"]),  # no title
            ],
            optional=["nope", "cp"],
        )
    )
    ov = fill_overview.overview(FILL)
    assert sorted(_ids(ov)) == sorted(PENDING)
    assert len(_ids(ov)) == len(PENDING)
    assert ov.groups[-1].title == fill_overview.OTHER
    assert ov.groups[-1].field_ids == ["cp", "iban", "fax"]
    assert ov.optional == ["cp"]


def test_too_many_groups_are_folded(fake):
    many = [_field(f"f{i}", "unmapped", f"Camp {i}") for i in range(10)]
    fill = FillContext(form=FORM, fields=many)
    fake(reply([(f"G{i}", "", [f"f{i}"]) for i in range(10)]))
    ov = fill_overview.overview(fill)
    assert len(ov.groups) == fill_overview.MAX_GROUPS
    assert sorted(_ids(ov)) == sorted(f.field_id for f in many)


def test_invalid_output_falls_back_to_sections(fake):
    fake("not json", "still not json")
    ov = fill_overview.overview(FILL)
    assert [(g.title, g.field_ids) for g in ov.groups] == [
        ("Domicili", ["via", "cp", "fax"]),
        ("Dades bancàries", ["iban"]),
    ]
    assert ov.optional == []


def test_llm_errors_fall_back_and_are_not_cached(fake, monkeypatch):
    def boom():
        raise RuntimeError("down")

    monkeypatch.setattr(get_settings(), "llm_api_key", "test")
    monkeypatch.setattr(llm, "client", boom)
    assert sorted(_ids(fill_overview.overview(FILL))) == sorted(PENDING)
    f = fake(reply([("Tot", "", PENDING)]))
    assert fill_overview.overview(FILL).groups[0].title == "Tot" and f.requests


def test_nothing_pending_needs_no_llm(fake):
    f = fake()
    done = FillContext(form=FORM, fields=[_field("nif", "autofill"), _field("tel", "answered")])
    ov = fill_overview.overview(done)
    assert ov.groups == [] and "Revisa" in ov.message and not f.requests


def test_route_never_sends_values_to_the_model(fake):
    f = fake(reply([("Adreça", "", PENDING)]))
    raw = {
        "fill": {
            "form": {"kind": "pdf", "ref": "/demo/x.pdf"},
            "fields": [
                {"field_id": "nif", "status": "autofill", "value": "12345678Z"},
                {"field_id": "tel", "status": "answered", "value": "600111222"},
                {"field_id": "via", "label": "Via", "status": "missing_value"},
            ],
        },
        "answers": {"tel": "600111222"},
        "procedure_title": "Ajuts",
    }
    res = TestClient(app).post("/api/forms/overview", json=raw)
    assert res.status_code == 200
    body = res.json()
    assert body["groups"][0]["field_ids"] == ["via"] and body["message"]
    sent = json.dumps(f.requests)
    assert "12345678Z" not in sent and "600111222" not in sent
