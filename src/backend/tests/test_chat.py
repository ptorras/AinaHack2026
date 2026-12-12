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
        if kw.get("stream"):
            return _chunks(reply)
        return SimpleNamespace(choices=[SimpleNamespace(message=reply)])

    def tool_names(self, i=0):
        return {t["function"]["name"] for t in self.requests[i]["tools"]}


def _chunks(msg):
    """A scripted message as a stream: its text word by word, each tool call in two fragments."""

    def chunk(content=None, tool_calls=None):
        delta = SimpleNamespace(content=content, tool_calls=tool_calls)
        return SimpleNamespace(choices=[SimpleNamespace(delta=delta)])

    yield SimpleNamespace(choices=[])  # usage-only chunk
    for word in (msg.content or "").split(" "):
        yield chunk(word + " ")
    for i, c in enumerate(msg.tool_calls or []):
        fn = SimpleNamespace(name=c.function.name, arguments=c.function.arguments[:3])
        yield chunk(tool_calls=[SimpleNamespace(index=i, id=c.id, function=fn)])
        rest = SimpleNamespace(name=None, arguments=c.function.arguments[3:])
        yield chunk(tool_calls=[SimpleNamespace(index=i, id=None, function=rest)])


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


def test_beca_find_lists_the_finder_answer_as_is(fake_llm, monkeypatch):
    from app.agents import procedure_finder
    from app.schemas import FinderResult, FoundProcedure

    searched = []
    url = "https://web.gencat.cat/ca/seu-electronica/tramitacio/111-beques"

    def find(request, reasoning=False, message=None):
        searched.append((request, message))
        return FinderResult(procedures=[
            FoundProcedure(
                id="111", title="Beques universitàries", url=url, reason="Per estudiar.",
                organism="Departament de Recerca i Universitats",
            ),
            FoundProcedure(id="222", title="Beques de música"),
        ])

    monkeypatch.setattr(procedure_finder, "find_procedure", find)
    fake = fake_llm(_msg(calls=[_call("find_procedure", {"request": "beca"})]))
    res = chat.respond(ChatRequest(message="Vull demanar una beca", context=DISCOVERY))
    # The model's rewrite and the user's own words both reach the finder (#111).
    assert searched == [("beca", "Vull demanar una beca")]
    # The first call must be a tool call; the reply is the finder's answer, not the model's prose.
    assert fake.requests[0]["tool_choice"] == "required" and len(fake.requests) == 1
    # The chat says where the procedures are; the main window shows them as cards (#131).
    assert res.message.content == chat.msg_found(2)
    first = res.message.procedures[0]
    assert (first.id, first.url, first.reason, first.organism) == (
        "111", url, "Per estudiar.", "Departament de Recerca i Universitats")
    assert [p.id for p in res.message.procedures] == ["111", "222"]
    assert res.ui_actions == [] and res.scope == ChatScope.DISCOVERY
    assert fake.tool_names() <= set(chat.TOOLS_BY_SCOPE[ChatScope.DISCOVERY])


def test_find_shows_the_finder_question_or_says_nothing_was_found(fake_llm, monkeypatch):
    from app.agents import procedure_finder
    from app.schemas import FinderResult, FoundProcedure

    results = [
        FinderResult(procedures=[FoundProcedure(id="1", title="A")], question="Per a quins estudis?"),
        FinderResult(),
    ]
    monkeypatch.setattr(procedure_finder, "find_procedure", lambda *a, **k: results.pop(0))
    fake_llm(_msg(calls=[_call("find_procedure", {"request": "beca"})]))
    assert chat.respond(ChatRequest(message="beca", context=DISCOVERY)).message.content.endswith(
        "\n\nPer a quins estudis?")
    fake_llm(_msg(calls=[_call("find_procedure", {"request": "xyz"})]))
    assert chat.respond(ChatRequest(message="xyz", context=DISCOVERY)).message.content == (
        chat.MSG_NOT_FOUND)


def test_a_pick_from_the_list_opens_the_procedure(fake_llm):
    history = [
        ChatMessage(role="user", content="Vull demanar una beca"),
        ChatMessage(role="assistant", content=(
            "He trobat aquests tràmits:\n1. Títol de família nombrosa\n"
            "   https://web.gencat.cat/ca/seu-electronica/tramitacio/8624-titol-de-familia-nombrosa")),
    ]
    fake = fake_llm(
        _msg(calls=[_call("ui_select_procedure", {"procedure_id": "8624"})]),
        _msg("T'he obert el tràmit."),
    )
    res = chat.respond(ChatRequest(message="Obre el primer", history=history, context=DISCOVERY))
    assert [a.type for a in res.ui_actions] == [UIActionType.SELECT_PROCEDURE]
    assert res.ui_actions[0].payload == {"procedure_id": "8624"}
    # Only the first round is forced to call a tool.
    assert fake.requests[0]["tool_choice"] == "required" and "tool_choice" not in fake.requests[1]


def test_a_procedure_never_shown_cannot_be_opened(fake_llm):
    """#111: with a tool call required, the model opened a random procedure for "Hola"."""
    fake = fake_llm(
        _msg(calls=[_call("ui_select_procedure", {"procedure_id": "8624"})]),
        _msg("Hola! Què vols fer?"),
    )
    res = chat.respond(ChatRequest(message="Hola", context=DISCOVERY))
    assert res.ui_actions == [] and res.message.content == "Hola! Què vols fer?"
    tool_msg = fake.requests[1]["messages"][-1]
    assert "find_procedure" in json.loads(tool_msg["content"])["error"]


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
        lambda request, reasoning=False, message=None: {"procedures": list(procedures)},
    )


def test_found_procedures_go_out_with_the_reply_in_order(fake_llm, monkeypatch):
    _finder_returns(monkeypatch, PREE, LLOGUER)
    fake_llm(
        _msg(calls=[_call("find_procedure", {"request": "escalfar la casa"})]),
    )
    res = chat.respond(ChatRequest(message="Em costa escalfar la casa", context=DISCOVERY))
    assert res.message.content == chat.msg_found(2)
    assert [(p.id, p.url) for p in res.message.procedures] == [
        ("22257", PREE["url"]),
        ("20246", LLOGUER["url"]),
    ]
    assert res.ui_actions == []


def test_the_procedures_sent_with_the_reply_are_the_ones_its_text_lists(fake_llm, monkeypatch):
    # Two searches in one round: the reply carries the last result, numbered as the cards (#121).
    from app.agents import procedure_finder

    results = [{"procedures": [LLOGUER]}, {"procedures": [PREE]}]
    monkeypatch.setattr(procedure_finder, "find_procedure", lambda *a, **k: results.pop(0))
    fake_llm(
        _msg(calls=[
            _call("find_procedure", {"request": "lloguer"}, 0),
            _call("find_procedure", {"request": "escalfar la casa"}, 1),
        ]),
    )
    res = chat.respond(ChatRequest(message="Em costa escalfar la casa", context=DISCOVERY))
    assert res.message.content == chat.msg_found(1)
    assert [p.id for p in res.message.procedures] == ["22257"]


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
    assert "error" in json.loads(tool_msgs[0]["content"])


def test_a_procedure_found_in_the_same_turn_can_be_opened(fake_llm, monkeypatch):
    _finder_returns(monkeypatch, LLOGUER)
    fake_llm(
        _msg(
            calls=[
                _call("find_procedure", {"request": "lloguer"}),
                _call("ui_select_procedure", {"procedure_id": "20246"}, 1),
            ]
        ),
        _msg("T'he obert les subvencions per al lloguer."),
    )
    res = chat.respond(ChatRequest(message="Ajuda per pagar el lloguer", context=DISCOVERY))
    assert [a.payload for a in res.ui_actions] == [{"procedure_id": "20246"}]
    assert [p.id for p in res.message.procedures] == ["20246"]


# --- streaming (#112) ------------------------------------------------------------------------


def test_stream_reports_progress_then_the_same_reply(fake_llm):
    fake = fake_llm(
        _msg("Un moment", calls=[_call("get_procedure", {"procedure_id": "p1"})]),
        _msg(calls=[_call("ui_select_step", {"step_id": "s2"}, 1)]),
        _msg("Mira el pas s2."),
    )
    out = list(chat.events(ChatRequest(message="i el pas 2?", context=PROCEDURE)))
    kinds = [e["type"] for e in out]
    assert kinds[0] == "thinking" and kinds[-1] == "done"
    assert [e["name"] for e in out if e["type"] == "tool"] == ["get_procedure", "ui_select_step"]
    # text of a round that ends in tool calls is withdrawn
    assert kinds.index("reset") < kinds.index("tool")
    last_round = out[len(kinds) - 1 - kinds[::-1].index("thinking") :]
    text = "".join(e["text"] for e in last_round if e["type"] == "delta")
    assert text.strip() == "Mira el pas s2."
    res = out[-1]["response"]
    assert res.message.content == "Mira el pas s2."
    assert [a.type for a in res.ui_actions] == [UIActionType.SELECT_STEP]
    # fragments were joined into whole calls
    assistant = [m for m in fake.requests[1]["messages"] if m.get("tool_calls")]
    assert json.loads(assistant[0]["tool_calls"][0]["function"]["arguments"]) == {
        "procedure_id": "p1"
    }
    assert all(r["stream"] for r in fake.requests)


def test_stream_failure_still_ends_with_done(fake_llm):
    fake_llm(RuntimeError("boom"))
    out = list(chat.events(ChatRequest(message="hola", context=DISCOVERY)))
    assert [e["type"] for e in out] == ["thinking", "done"]
    assert out[-1]["response"].message.content == chat.MSG_ERROR


def test_stream_endpoint_sends_server_sent_events(fake_llm):
    from fastapi.testclient import TestClient

    from app.main import app

    fake_llm(_msg("Hola, què necessites?"))
    body = ChatRequest(message="hola", context=DISCOVERY).model_dump(mode="json")
    with TestClient(app) as client:
        r = client.post("/api/chat/stream", json=body)
    assert r.headers["content-type"].startswith("text/event-stream")
    events = [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")]
    assert events[0] == {"type": "thinking"}
    assert "".join(e["text"] for e in events if e["type"] == "delta").strip() == "Hola, què necessites?"
    assert events[-1]["type"] == "done"
    assert events[-1]["response"]["message"]["content"] == "Hola, què necessites?"


def test_stream_done_says_whether_the_message_was_redacted(fake_llm):
    """The chat panel shows a note under the user's message from this flag (#25)."""
    from fastapi.testclient import TestClient

    from app.main import app

    fake_llm(_msg("No cal el DNI."), _msg("D'acord."))
    with TestClient(app) as client:
        flags = []
        for message in ("Vull una beca, el meu DNI és 00000000T", "Vull una beca"):
            body = ChatRequest(message=message, context=PROCEDURE).model_dump(mode="json")
            r = client.post("/api/chat/stream", json=body)
            done = [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")][-1]
            flags.append(done["response"]["redacted"])
    assert flags == [True, False]


# --- follow-ups on the listed procedures (#152) ---------------------------------------------


def _listed_history():
    return [
        ChatMessage(role="user", content="Em costa escalfar la casa"),
        ChatMessage(role="assistant", content=chat.msg_found(2), procedures=[PREE, LLOGUER]),
    ]


def test_the_listed_procedures_are_in_the_discovery_state(fake_llm):
    fake = fake_llm(_msg(calls=[_call("reply", {"text": "De res!"})]))
    chat.respond(ChatRequest(message="Gràcies", context=DISCOVERY, history=_listed_history()))
    system = fake.requests[0]["messages"][0]["content"]
    assert "1. id 22257: Ajuts PREE" in system and "2. id 20246: Subvencions lloguer" in system


def test_reply_is_offered_only_once_procedures_are_listed(fake_llm):
    fake = fake_llm(_msg(calls=[_call("reply", {"text": "De res!"})]))
    res = chat.respond(ChatRequest(message="Gràcies", context=DISCOVERY, history=_listed_history()))
    # A tool is still required: without it the model said "I open it" without opening.
    assert "reply" in fake.tool_names() and fake.requests[0]["tool_choice"] == "required"
    # A "thanks" neither searches again nor opens a listed procedure.
    assert res.message.content == "De res!" and res.ui_actions == [] and res.message.procedures == []
    assert len(fake.requests) == 1

    fake = fake_llm(_msg(calls=[_call("reply", {"text": "Hola"})]), _msg("Hola! Què necessites?"))
    res = chat.respond(ChatRequest(message="Hola", context=DISCOVERY))
    assert "reply" not in fake.tool_names()
    assert "not available" in json.loads(fake.requests[1]["messages"][-1]["content"])["error"]


def test_a_question_on_the_listed_procedures_is_answered_not_searched(fake_llm, monkeypatch):
    _finder_returns(monkeypatch)
    monkeypatch.setattr(chat.tools, "call", lambda name, args, context=None: SimpleNamespace(
        content=json.dumps({"id": "22257", "deadline": "31 de maig"}), ui_action=None))
    fake = fake_llm(
        _msg(calls=[_call("get_procedure", {"procedure_id": "22257"})]),
        _msg(calls=[_call("reply", {"text": "Els PREE es poden demanar fins al 31 de maig."})]),
    )
    res = chat.respond(
        ChatRequest(message="Fins quan puc demanar el primer?", context=DISCOVERY,
                    history=_listed_history())
    )
    assert res.message.content == "Els PREE es poden demanar fins al 31 de maig."
    # No procedures go out: the cards on screen stay as they are.
    assert res.message.procedures == [] and res.ui_actions == []
    assert len(fake.requests) == 2


def test_reply_beside_other_tools_waits_for_their_results(fake_llm, monkeypatch):
    monkeypatch.setattr(chat.tools, "call", lambda name, args, context=None: SimpleNamespace(
        content=json.dumps({"id": "22257"}), ui_action=None))
    fake = fake_llm(
        _msg(calls=[_call("get_procedure", {"procedure_id": "22257"}),
                    _call("reply", {"text": "Massa d'hora"}, 1)]),
        _msg(calls=[_call("reply", {"text": "Ara sí."})]),
    )
    res = chat.respond(ChatRequest(message="Què és el primer?", context=DISCOVERY,
                                   history=_listed_history()))
    assert res.message.content == "Ara sí." and len(fake.requests) == 2
