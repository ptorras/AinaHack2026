"""Chat agent loop (#20): scopes, tool loop, UI actions, redaction, limits. The LLM is scripted."""

import json
from types import SimpleNamespace

import pytest

from app.agents import chat, llm
from app.config import get_settings
from app.schemas import (
    ChatMessage,
    ChatRequest,
    ChatScope,
    FillContext,
    FillFieldState,
    FillFieldStatus,
    FormRef,
    ProcedureSummary,
    UIActionType,
    WorkspaceContext,
)


def _call(name, args, i=0):
    return SimpleNamespace(
        id=f"c{i}", function=SimpleNamespace(name=name, arguments=json.dumps(args))
    )


def _msg(content=None, calls=None):
    return SimpleNamespace(content=content, tool_calls=calls)


class FakeLLM:
    """Stands in for llm.client(): returns queued messages and records every request."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.requests = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kw):
        self.requests.append(json.loads(json.dumps(kw, default=str)))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return SimpleNamespace(choices=[SimpleNamespace(message=reply)])

    def tool_names(self, i=0):
        return {t["function"]["name"] for t in self.requests[i]["tools"]}


@pytest.fixture
def fake_llm(monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_api_key", "test")

    def install(*replies):
        fake = FakeLLM(*replies)
        monkeypatch.setattr(llm, "client", lambda: fake)
        return fake

    return install


FORM = FormRef(kind="pdf", ref="f1")


def _fill_ctx():
    return WorkspaceContext(
        procedure_id="p1",
        step_id="s2",
        fill=FillContext(
            form=FORM,
            fields=[
                FillFieldState(field_id="nom", label="Nom", status=FillFieldStatus.AUTOFILL),
                FillFieldState(field_id="cp", label="Codi postal", status="missing_value"),
                FillFieldState(field_id="curs", label="Curs", status="unmapped"),
            ],
        ),
    )


DISCOVERY = WorkspaceContext()
PROCEDURE = WorkspaceContext(procedure_id="p1")


def test_scope_is_derived_from_the_context():
    assert chat.scope_of(DISCOVERY) == ChatScope.DISCOVERY
    assert chat.scope_of(PROCEDURE) == ChatScope.PROCEDURE
    assert chat.scope_of(_fill_ctx()) == ChatScope.FILL


@pytest.mark.parametrize("scope", list(ChatScope))
def test_each_scope_offers_only_its_tools(scope):
    names = {s["function"]["name"] for s in chat.tool_schemas(scope)}
    assert names and names <= set(chat.TOOLS_BY_SCOPE[scope])


def test_only_narrow_scopes_can_leave_and_only_discovery_finds():
    assert "ui_leave_scope" not in chat.TOOLS_BY_SCOPE[ChatScope.DISCOVERY]
    assert "find_procedure" in chat.TOOLS_BY_SCOPE[ChatScope.DISCOVERY]
    for scope in ChatScope:
        assert "search_procedures" not in chat.TOOLS_BY_SCOPE[scope]
    for scope in (ChatScope.PROCEDURE, ChatScope.FILL):
        assert "ui_leave_scope" in chat.TOOLS_BY_SCOPE[scope]
        assert "find_procedure" not in chat.TOOLS_BY_SCOPE[scope]


def test_beca_finds_then_selects_the_procedure(fake_llm, monkeypatch):
    from app.agents import procedure_finder

    searched = []

    def find(request, reasoning=False):
        searched.append(request)
        return {"procedures": [ProcedureSummary(id="beca-1", title="Beques universitàries")]}

    monkeypatch.setattr(procedure_finder, "find_procedure", find)
    fake = fake_llm(
        _msg(calls=[_call("find_procedure", {"request": "beca"})]),
        _msg(calls=[_call("ui_select_procedure", {"procedure_id": "beca-1"}, 1)]),
        _msg("T'he obert les beques universitàries: https://exemple.cat"),
    )
    res = chat.respond(ChatRequest(message="Vull demanar una beca", context=DISCOVERY))
    assert searched == ["beca"]
    assert [a.type for a in res.ui_actions] == [UIActionType.SELECT_PROCEDURE]
    assert res.ui_actions[0].payload == {"procedure_id": "beca-1"}
    assert res.scope == ChatScope.DISCOVERY
    assert res.message.role == "assistant" and "beques" in res.message.content
    assert fake.tool_names() <= set(chat.TOOLS_BY_SCOPE[ChatScope.DISCOVERY])
    # the tool result went back to the model
    tool_msgs = [m for m in fake.requests[1]["messages"] if m["role"] == "tool"]
    assert "beca-1" in tool_msgs[0]["content"]


def test_fill_scope_leaves_instead_of_searching(fake_llm):
    fake = fake_llm(
        _msg("Tornem a la cerca.", calls=[_call("ui_leave_scope", {"to": "discovery"})]),
    )
    res = chat.respond(ChatRequest(message="Vull un altre tràmit", context=_fill_ctx()))
    assert res.message.content == "Tornem a la cerca."
    assert res.scope == ChatScope.FILL
    assert [(a.type, a.payload) for a in res.ui_actions] == [
        (UIActionType.LEAVE_SCOPE, {"to": "discovery"})
    ]
    assert "find_procedure" not in fake.tool_names()


def test_tools_outside_the_scope_are_refused(fake_llm):
    fake = fake_llm(
        _msg(calls=[_call("ui_select_procedure", {"procedure_id": "x"})]),
        _msg("No puc."),
    )
    res = chat.respond(ChatRequest(message="obre x", context=_fill_ctx()))
    assert res.ui_actions == []
    tool_msg = next(m for m in fake.requests[1]["messages"] if m["role"] == "tool")
    assert "not available" in tool_msg["content"]


def test_fill_scope_requests_missing_values(fake_llm):
    fake = fake_llm(
        _msg(calls=[_call("request_missing_values", {"field_ids": ["cp", "curs"]})]),
        _msg("Et falten dos camps."),
    )
    res = chat.respond(ChatRequest(message="què falta?", context=_fill_ctx()))
    assert [a.type for a in res.ui_actions] == [UIActionType.REQUEST_MISSING_VALUE]
    assert [f["field_id"] for f in res.ui_actions[0].payload["fields"]] == ["cp", "curs"]
    system = fake.requests[0]["messages"][0]["content"]
    assert "missing_value: cp (Codi postal)" in system
    assert "unmapped: curs (Curs)" in system
    assert "autofill=1" in system


def test_personal_data_is_redacted_before_the_model(fake_llm):
    fake = fake_llm(_msg("No escriguis el DNI al xat."))
    history = [ChatMessage(role="user", content="el meu correu és a@b.cat")]
    res = chat.respond(
        ChatRequest(message="El meu DNI és 12345678Z", context=DISCOVERY, history=history)
    )
    assert res.redacted
    sent = json.dumps(fake.requests[0]["messages"], ensure_ascii=False)
    assert "12345678Z" not in sent and "a@b.cat" not in sent
    assert "[NIF]" in sent and "[EMAIL]" in sent


def test_history_is_trimmed_to_the_last_turns(fake_llm):
    fake = fake_llm(_msg("ok"))
    history = [ChatMessage(role="user", content=f"m{i}") for i in range(25)]
    chat.respond(ChatRequest(message="hola", context=PROCEDURE, history=history))
    msgs = fake.requests[0]["messages"]
    assert len(msgs) == 1 + chat.MAX_HISTORY + 1
    assert msgs[1]["content"] == f"m{25 - chat.MAX_HISTORY}"


def test_last_round_has_no_tools_and_forces_an_answer(fake_llm):
    calls = [_msg(calls=[_call("get_flow", {"procedure_id": "p1"}, i)]) for i in range(10)]
    fake = fake_llm(*calls[: chat.MAX_ROUNDS - 1], _msg("Aquests són els passos."))
    res = chat.respond(ChatRequest(message="passos?", context=PROCEDURE))
    assert len(fake.requests) == chat.MAX_ROUNDS
    assert "tools" not in fake.requests[-1]
    assert fake.requests[-1]["messages"][-1]["content"] == chat.FINAL_NUDGE
    assert res.message.content == "Aquests són els passos."


def test_tool_calls_in_the_last_round_are_ignored(fake_llm):
    calls = [_msg(calls=[_call("get_flow", {"procedure_id": "p1"}, i)]) for i in range(10)]
    fake = fake_llm(*calls)
    res = chat.respond(ChatRequest(message="passos?", context=PROCEDURE))
    assert len(fake.requests) == chat.MAX_ROUNDS
    assert res.message.content == chat.MSG_TOO_LONG


def test_llm_failure_gives_an_error_message(fake_llm):
    fake_llm(RuntimeError("down"))
    res = chat.respond(ChatRequest(message="hola", context=DISCOVERY))
    assert res.message.content == chat.MSG_ERROR and res.ui_actions == []


def test_no_api_key_gives_an_error_message(monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_api_key", "")
    res = chat.respond(ChatRequest(message="hola", context=DISCOVERY))
    assert res.message.content == chat.MSG_ERROR


def test_repeated_actions_are_dropped(fake_llm):
    fake_llm(
        _msg(
            calls=[
                _call("ui_select_step", {"step_id": "s1"}, 0),
                _call("ui_select_step", {"step_id": "s1"}, 1),
            ]
        ),
        _msg("fet"),
    )
    res = chat.respond(ChatRequest(message="x", context=PROCEDURE))
    assert [(a.type, a.payload) for a in res.ui_actions] == [
        (UIActionType.SELECT_STEP, {"step_id": "s1"})
    ]


def test_leaving_keeps_the_last_leave_and_ends_the_turn(fake_llm):
    fake = fake_llm(
        _msg(
            calls=[
                _call("ui_select_step", {"step_id": "s1"}, 0),
                _call("ui_leave_scope", {"to": "procedure"}, 1),
                _call("ui_leave_scope", {"to": "discovery"}, 2),
            ]
        ),
    )
    res = chat.respond(ChatRequest(message="x", context=_fill_ctx()))
    assert len(fake.requests) == 1
    assert res.message.content == chat.MSG_LEAVING
    assert [(a.type, a.payload) for a in res.ui_actions] == [
        (UIActionType.LEAVE_SCOPE, {"to": "discovery"})
    ]


def test_reply_is_tagged_with_the_workspace_position(fake_llm):
    fake_llm(_msg("hola"))
    res = chat.respond(ChatRequest(message="hola", context=_fill_ctx()))
    assert (res.message.procedure_id, res.message.step_id) == ("p1", "s2")


# --- procedures found, follow-ups (#110) ---------------------------------------------------------

PREE = {"id": "22257", "title": "Ajuts PREE", "url": "https://web.gencat.cat/ca/tramits/22257"}
LLOGUER = {
    "id": "20246",
    "title": "Subvencions lloguer",
    "url": "https://web.gencat.cat/ca/tramits/20246",
}


def _finder_returns(monkeypatch, *procedures):
    from app.agents import procedure_finder

    monkeypatch.setattr(
        procedure_finder,
        "find_procedure",
        lambda request, reasoning=False: {"procedures": list(procedures)},
    )


def test_found_procedures_go_out_with_the_reply_in_order(fake_llm, monkeypatch):
    _finder_returns(monkeypatch, PREE, LLOGUER)
    fake_llm(
        _msg(calls=[_call("find_procedure", {"request": "escalfar la casa"})]),
        _msg("He trobat aquests tràmits. Quin vols obrir?"),
    )
    res = chat.respond(ChatRequest(message="Em costa escalfar la casa", context=DISCOVERY))
    assert [(p.id, p.url) for p in res.message.procedures] == [
        ("22257", PREE["url"]),
        ("20246", LLOGUER["url"]),
    ]
    assert res.ui_actions == []


def test_a_follow_up_opens_a_procedure_listed_in_the_previous_reply(fake_llm, monkeypatch):
    _finder_returns(monkeypatch)
    previous = ChatMessage(
        role="assistant",
        content="1. Ajuts PREE\n2. Subvencions lloguer\nQuin vols obrir?",
        procedures=[PREE, LLOGUER],
    )
    fake = fake_llm(
        _msg(calls=[_call("ui_select_procedure", {"procedure_id": "22257"})]),
        _msg("T'he obert els Ajuts PREE."),
    )
    history = [ChatMessage(role="user", content="Em costa escalfar la casa"), previous]
    res = chat.respond(ChatRequest(message="Obre el primer", context=DISCOVERY, history=history))
    # The model saw the ids of the listed procedures, in order.
    seen = fake.requests[0]["messages"][2]["content"]
    assert "1. id 22257: Ajuts PREE; 2. id 20246: Subvencions lloguer" in seen
    assert [(a.type, a.payload) for a in res.ui_actions] == [
        (UIActionType.SELECT_PROCEDURE, {"procedure_id": "22257"})
    ]


def test_opening_a_procedure_that_was_not_found_is_refused(fake_llm, monkeypatch):
    _finder_returns(monkeypatch)
    fake = fake_llm(
        _msg(calls=[_call("ui_select_procedure", {"procedure_id": "20246"})]),
        _msg("No sé quin tràmit vols dir. Me'l pots descriure?"),
    )
    res = chat.respond(ChatRequest(message="Obre el primer", context=DISCOVERY))
    assert res.ui_actions == []
    tool_msgs = [m for m in fake.requests[1]["messages"] if m["role"] == "tool"]
    assert json.loads(tool_msgs[0]["content"]) == {"error": chat.UNKNOWN_PROCEDURE}


def test_a_procedure_found_in_the_same_turn_can_be_opened(fake_llm, monkeypatch):
    _finder_returns(monkeypatch, LLOGUER)
    fake_llm(
        _msg(calls=[_call("find_procedure", {"request": "lloguer"})]),
        _msg(calls=[_call("ui_select_procedure", {"procedure_id": "20246"}, 1)]),
        _msg("T'he obert les subvencions per al lloguer."),
    )
    res = chat.respond(ChatRequest(message="Ajuda per pagar el lloguer", context=DISCOVERY))
    assert [a.payload for a in res.ui_actions] == [{"procedure_id": "20246"}]
    assert [p.id for p in res.message.procedures] == ["20246"]
