"""Out-of-term (fora de termini) procedures (#139): kept, marked, ranked last, never filled."""

import json
from datetime import date
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from app.agents import chat, llm
from app.agents.procedure_finder import find_procedure
from app.agents.tools import call
from app.catalogue import ingest, search, service
from app.catalogue.ingest import load_bundle, term_status_of, to_detail
from app.catalogue.search import SearchFilters
from app.config import get_settings
from app.db import catalogue_engine
from app.schemas import FinderResult, FoundProcedure, ProcedureSummary, WorkspaceContext


@pytest.fixture(scope="module", autouse=True)
def catalogue():
    assert load_bundle() > 2000


def ranks(results):
    return [r.term_rank() for r in results]


def test_estat_termini_is_normalised():
    assert [term_status_of({"estat_termini": v}) for v in
            ("obert", "proper", "tancat", "sense_termini", None, "altre")] == [
        "open", "upcoming", "closed", "no_term", "no_term", "no_term"]
    detail = to_detail({"id": 1, "titol": "T", "estat_termini": "proper", "proxima_obertura": "2027-03-20"})
    assert (detail.term_status, detail.next_opening, detail.in_term) == ("upcoming", date(2027, 3, 20), False)
    assert to_detail({"id": 2, "titol": "T", "estat_termini": "obert"}).in_term is True
    assert ProcedureSummary(id="3", title="T").in_term is True  # no term: can apply any time


def test_search_results_carry_the_term_status_and_put_open_ones_first():
    results = search.search("ajuts start-ups tecnològiques", SearchFilters(), 20)
    statuses = {r.term_status for r in results}
    assert "closed" in statuses and statuses & {"open", "no_term"}  # closed ones are kept
    assert ranks(results) == sorted(ranks(results))
    upcoming = service.get_procedure("23604")
    assert (upcoming.term_status, upcoming.next_opening) == ("upcoming", date(2027, 3, 20))


def test_listing_puts_open_ones_first():
    results = search.search(None, SearchFilters(tipus="Ajuts, beques i subvencions"), 500)
    assert {"closed", "open"} <= {r.term_status for r in results}
    assert ranks(results) == sorted(ranks(results))


def test_by_term_keeps_the_order_within_a_status():
    rs = [ProcedureSummary(id=i, title=i, term_status=s) for i, s in
          [("a", "closed"), ("b", "open"), ("c", "upcoming"), ("d", "no_term"), ("e", "closed")]]
    assert [r.id for r in search.by_term(rs)] == ["b", "d", "c", "a", "e"]


def _ids_by_status(query):
    results = search.search(query, SearchFilters(), 8)
    closed = next(r.id for r in results if r.term_status == "closed")
    open_ = next(r.id for r in results if r.in_term)
    return closed, open_


def test_finder_flags_out_of_term_results_and_answers_open_ones_first(monkeypatch):
    query = "ajuts start-ups tecnològiques"
    closed, open_ = _ids_by_status(query)

    def reply(name, **args):
        c = SimpleNamespace(id=f"c-{name}", function=SimpleNamespace(name=name, arguments=json.dumps(args)))
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="", tool_calls=[c]))])

    replies = [reply("search_procedures", query=query),
               reply("answer", procedures=[{"id": closed}, {"id": open_}])]
    seen = []

    def create(**kw):
        seen.append(json.loads(json.dumps(kw, default=str)))
        return replies.pop(0)

    monkeypatch.setattr(get_settings(), "llm_api_key", "test")
    monkeypatch.setattr(llm, "client", lambda: SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create))))
    result = find_procedure(query)
    assert [p.id for p in result.procedures] == [open_, closed]
    assert [p.in_term for p in result.procedures] == [True, False]
    listed = json.loads(seen[1]["messages"][-1]["content"])["results"]
    flags = {r["id"]: r.get("fora_de_termini", False) for r in listed}
    assert flags[closed] is True and flags[open_] is False


def test_chat_reply_says_which_found_procedures_are_out_of_term():
    result = FinderResult(procedures=[
        FoundProcedure(id="1", title="Obert"),
        FoundProcedure(id="2", title="Tancat", term_status="closed"),
        FoundProcedure(id="3", title="Proper", term_status="upcoming", next_opening=date(2027, 3, 20)),
    ], question="Quin?")
    content = chat._render_found(result.model_dump_json())
    assert content.startswith(chat.msg_found(3))
    assert "«Tancat» està fora de termini" in content
    assert "«Proper» encara no està obert (s'obre el 20/03/2027)" in content
    assert "Obert" not in content and content.endswith("\n\nQuin?")
    found = chat._found_procedures(result.model_dump_json())
    assert [f.term_status for f in found] == ["no_term", "closed", "upcoming"]


def test_procedure_prompt_and_fill_tool_respect_the_term():
    closed, open_ = _ids_by_status("ajuts start-ups tecnològiques")
    form = {"form_ref": {"kind": "pdf", "ref": "f1"}}
    ctx = WorkspaceContext(procedure_id=closed)
    assert "fora de termini" in chat._procedure_state(ctx)
    refused = call("ui_open_fill", form, ctx)
    assert refused.ui_action is None and "fora de termini" in json.loads(refused.content)["error"]
    ctx = WorkspaceContext(procedure_id=open_)
    assert "Termini" not in chat._procedure_state(ctx)
    assert call("ui_open_fill", form, ctx).ui_action is not None


def test_an_old_catalogue_db_is_reloaded_at_startup():
    with catalogue_engine.begin() as conn:
        conn.execute(text("ALTER TABLE procedures DROP COLUMN term_status"))
    assert ingest.ensure_current() is True
    assert service.get_procedure("23604").term_status == "upcoming"
    assert search.search(None, SearchFilters(), 1)[0].term_status
    assert ingest.ensure_current() is False
