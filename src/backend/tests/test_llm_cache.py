"""#181: validated fill-panel answers are kept on disk, so a form seen before opens at once."""

import json

import pytest

from app.agents import field_help, llm
from app.config import get_settings
from app.schemas import FormField, FormRef
from tests.test_mapping import FakeLLM

FORM = FormRef(kind="web", ref="https://example.test/doctorat")
FIELDS = [FormField(field_id="cp", label="Codi postal", context="Domicili")]
GOOD = json.dumps({"items": [{"field_id": "cp", "explanation": "Les 5 xifres del teu codi postal."}]})


@pytest.fixture
def cache_on(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "llm_cache", True)
    monkeypatch.setattr(s, "llm_api_key", "test")
    (s.data_path / "llm_cache.json").unlink(missing_ok=True)
    monkeypatch.setattr(llm, "_cache", None)
    field_help._CACHE.clear()
    yield
    (s.data_path / "llm_cache.json").unlink(missing_ok=True)
    field_help._CACHE.clear()


def install(monkeypatch, *replies) -> FakeLLM:
    f = FakeLLM(*replies)
    monkeypatch.setattr(llm, "client", lambda: f)
    return f


def test_repeat_after_restart_skips_the_model(cache_on, monkeypatch):
    f = install(monkeypatch, GOOD)
    first = field_help.explain(FORM, FIELDS)
    assert len(f.requests) == 1
    assert f.requests[0]["timeout"] == llm.PANEL_TIMEOUT_S

    # A restart: in-memory caches gone, the file stays.
    field_help._CACHE.clear()
    monkeypatch.setattr(llm, "_cache", None)
    f = install(monkeypatch)  # no replies queued: any call would fail
    assert field_help.explain(FORM, FIELDS) == first
    assert f.requests == []


def test_invalid_answers_are_not_kept(cache_on, monkeypatch):
    install(monkeypatch, "not json", "still not json")
    assert field_help.explain(FORM, FIELDS) == {}
    assert not (get_settings().data_path / "llm_cache.json").exists()


def test_off_by_setting(cache_on, monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_cache", False)
    install(monkeypatch, GOOD)
    field_help.explain(FORM, FIELDS)
    assert not (get_settings().data_path / "llm_cache.json").exists()
