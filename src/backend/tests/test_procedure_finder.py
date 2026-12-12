"""Procedure finder (#93) on the bundled catalogue, with a scripted fake model (no network)."""

import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.agents import llm, procedure_finder
from app.agents.procedure_finder import MAX_SEARCHES, find_procedure
from app.agents.tools import call
from app.catalogue.ingest import load_bundle
from app.config import get_settings
from app.main import app


@pytest.fixture(scope="module", autouse=True)
def catalogue():
    assert load_bundle() > 2000


def tool_call(name, **args):
    return SimpleNamespace(
        id=f"call-{name}", function=SimpleNamespace(name=name, arguments=json.dumps(args))
    )


def reply(*calls, content=""):
    message = SimpleNamespace(content=content, tool_calls=list(calls) or None)
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


class FakeLLM:
    """Stands in for llm.client(): returns queued replies and records every request."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.requests = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kw):
        self.requests.append(json.loads(json.dumps(kw, default=str)))
        return self.replies.pop(0)


@pytest.fixture
def fake_llm(monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_api_key", "test")

    def install(*replies):
        fake = FakeLLM(*replies)
        monkeypatch.setattr(llm, "client", lambda: fake)
        return fake

    return install


def test_search_then_answer(fake_llm):
    fake = fake_llm(
        reply(tool_call("search_procedures", query="títol família nombrosa")),
        reply(tool_call("answer", procedures=[{"id": "8624", "reason": "És el carnet per a famílies grans."}])),
    )
    result = find_procedure("Som cinc germans a casa, hi ha algun carnet?")
    assert [p.id for p in result.procedures] == ["8624"]
    assert result.procedures[0].title == "Títol de família nombrosa"
    assert result.procedures[0].url.startswith("https://")
    assert result.procedures[0].reason == "És el carnet per a famílies grans."
    # The request's own words are searched first; then the model's search.
    assert [s.query for s in result.searches] == [
        "Som cinc germans a casa, hi ha algun carnet?", "títol família nombrosa"]
    assert "8624" in result.searches[1].results
    assert "Resultats de la cerca literal" in fake.requests[0]["messages"][1]["content"]
    assert result.fallback is None and result.question is None
    # The search results go back to the model as a tool message.
    tool_msg = fake.requests[1]["messages"][-1]
    assert tool_msg["role"] == "tool" and "8624" in tool_msg["content"]


def test_only_ids_from_the_searches_are_accepted(fake_llm):
    fake_llm(
        reply(tool_call("search_procedures", query="títol família nombrosa")),
        reply(tool_call("answer", procedures=[{"id": "8821"}, {"id": "8624"}, {"id": "8624"}])),
    )
    result = find_procedure("xyzzy")
    assert [p.id for p in result.procedures] == ["8624"]  # 8821 never appeared; duplicates dropped


def test_reasons_with_amounts_or_deadlines_are_dropped(fake_llm):
    fake_llm(
        reply(tool_call("search_procedures", query="títol família nombrosa")),
        reply(tool_call("answer", procedures=[{"id": "8624", "reason": "Dona 250 EUR al mes."}])),
    )
    assert find_procedure("família nombrosa").procedures[0].reason == ""
    assert procedure_finder._safe_reason("Dona 250 EUR al mes.") == ""
    assert procedure_finder._safe_reason("El termini acaba aviat.") == ""
    assert procedure_finder._safe_reason("Costa 10 €") == ""
    assert procedure_finder._safe_reason("  És per pagar\n el lloguer. ") == "És per pagar el lloguer."


def test_search_limit_then_forced_answer(fake_llm):
    searches = [reply(tool_call("search_procedures", query=f"cerca {n}")) for n in range(MAX_SEARCHES)]
    fake = fake_llm(*searches, reply(tool_call("answer", procedures=[], question="Per a quins estudis?")))
    result = find_procedure("Vull una beca")
    assert len(result.searches) == MAX_SEARCHES + 1  # the literal search does not count
    assert result.question == "Per a quins estudis?" and result.procedures == []
    assert fake.requests[0]["tool_choice"] == "auto"
    assert fake.requests[-1]["tool_choice"] == {"type": "function", "function": {"name": "answer"}}


def test_prose_reply_is_nudged_to_answer(fake_llm):
    fake = fake_llm(
        reply(content="Crec que és la llicència de caça."),
        reply(tool_call("answer", procedures=[])),
    )
    result = find_procedure("Vull caçar senglars")
    assert result.fallback is None and result.procedures == []
    assert fake.requests[1]["messages"][-1]["content"] == procedure_finder.NUDGE
    assert fake.requests[1]["tool_choice"]["function"]["name"] == "answer"


def test_get_procedure_only_for_searched_ids(fake_llm):
    fake = fake_llm(
        reply(tool_call("get_procedure", procedure_id="8624")),
        reply(tool_call("search_procedures", query="família nombrosa")),
        reply(tool_call("get_procedure", procedure_id="8624")),
        reply(tool_call("answer", procedures=[{"id": "8624"}])),
    )
    find_procedure("xyzzy")  # its literal search finds nothing
    first, second = (json.loads(fake.requests[i]["messages"][-1]["content"]) for i in (1, 3))
    assert "error" in first
    assert second["id"] == "8624" and second["title"] == "Títol de família nombrosa"


def test_request_is_redacted(fake_llm):
    fake = fake_llm(reply(tool_call("answer", procedures=[])))
    find_procedure("El meu DNI és 12345678Z, vull el títol de família nombrosa")
    user = fake.requests[0]["messages"][1]["content"]
    assert "12345678Z" not in user and "[NIF]" in user


def test_model_failure_falls_back_to_bm25(monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_api_key", "test")

    def boom():
        raise ConnectionError("down")

    monkeypatch.setattr(llm, "client", boom)
    result = find_procedure("títol de família nombrosa")
    assert result.fallback == "model_unavailable"
    assert result.procedures and result.procedures[0].id == "8624"


def test_no_api_key_falls_back_without_calling(monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_api_key", "")
    monkeypatch.setattr(llm, "client", lambda: pytest.fail("model must not be called"))
    result = find_procedure("títol de família nombrosa")
    assert result.fallback == "model_unavailable" and result.procedures[0].id == "8624"


def test_no_answer_uses_the_last_search(fake_llm):
    rounds = [reply(tool_call("get_procedure", procedure_id="x"))] * procedure_finder.MAX_ROUNDS
    fake_llm(reply(tool_call("search_procedures", query="títol família nombrosa")), *rounds)
    result = find_procedure("família nombrosa")
    assert result.fallback == "no_answer" and result.procedures[0].id == "8624"


def test_endpoint_and_tool(monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_api_key", "")
    with TestClient(app) as client:
        body = client.post("/api/procedures/find", json={"request": "títol de família nombrosa"}).json()
    assert body["procedures"][0]["id"] == "8624" and body["fallback"] == "model_unavailable"
    out = json.loads(call("find_procedure", {"request": "títol de família nombrosa"}).content)
    assert out["procedures"][0]["id"] == "8624"
    assert find_procedure("   ").question


def test_an_early_answer_is_refused_once(fake_llm):
    fake = fake_llm(
        reply(tool_call("answer", procedures=[{"id": "8624"}])),
        reply(tool_call("answer", procedures=[{"id": "8624"}])),
    )
    result = find_procedure("títol de família nombrosa")
    assert json.loads(fake.requests[1]["messages"][-1]["content"]) == {"error": procedure_finder.SEARCH_FIRST}
    # Insisting is accepted; the literal search's ids are valid answers.
    assert [p.id for p in result.procedures] == ["8624"] and len(fake.requests) == 2
    assert [s.query for s in result.searches] == ["títol de família nombrosa"]


def test_the_users_own_words_reach_the_finder(fake_llm):
    """#111: the chat's rewrite dropped "trans"; the literal message keeps it, and the literal
    search with both finds the procedure the rewrite alone misses."""
    fake = fake_llm(
        reply(tool_call("search_procedures", query="nom sentit persones trans")),
        reply(tool_call("answer", procedures=[{"id": "21484"}])),
    )
    message = "Soc una noia trans i vull canviar el nom a la targeta sanitaria"
    result = find_procedure("Canviar el nom a la targeta sanitària", message=message)
    assert result.searches[0].results[0] == "21484"
    asked = fake.requests[0]["messages"][1]["content"]
    assert message in asked and "Canviar el nom a la targeta sanitària" in asked
    assert [p.id for p in result.procedures] == ["21484"]
    # A message that adds nothing to the request is not repeated.
    fake_llm(reply(tool_call("answer", procedures=[])), reply(tool_call("answer", procedures=[])))
    again = find_procedure("títol de família nombrosa", message="Títol de família nombrosa")
    assert [s.query for s in again.searches] == ["títol de família nombrosa"]


def test_a_wrong_filter_does_not_hide_the_results(fake_llm):
    fake_llm(
        reply(tool_call("search_procedures", query="nom sentit persones trans", tipus="Registres")),
        reply(tool_call("answer", procedures=[{"id": "21484"}])),
    )
    result = find_procedure("nom sentit")
    assert result.searches[1].results[0] == "21484" and result.searches[1].tipus == "Registres"
    assert [p.id for p in result.procedures] == ["21484"]


def test_the_question_is_dropped_when_model_and_search_agree(fake_llm):
    """#111: the model asked in most answers; it may ask only when its first pick is not the
    literal search's first result."""
    def run(first):
        fake_llm(
            reply(tool_call("search_procedures", query="títol família nombrosa")),
            reply(tool_call("answer", procedures=[{"id": first}], question="Quin carnet vols?")),
        )
        return find_procedure("títol de família nombrosa")

    agree = run("8624")
    assert agree.searches[0].results[0] == "8624" and agree.question is None
    disagree = run(agree.searches[1].results[1])
    assert disagree.question == "Quin carnet vols?"


def test_small_talk_gets_a_question_without_the_model(fake_llm):
    fake = fake_llm()
    for message in ("Hola", "Hola, bon dia!", "Moltes gràcies"):
        result = find_procedure(message)
        assert result.procedures == [] and result.question == procedure_finder.ASK_WHAT
    assert fake.requests == []
    # One content word is a request.
    fake_llm(reply(tool_call("answer", procedures=[])), reply(tool_call("answer", procedures=[])))
    assert find_procedure("Hola, vull una beca").searches
