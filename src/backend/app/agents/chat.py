"""Chat agent (D10, #20). Loop: system prompt + WorkspaceContext summary + thread history +
redacted user message → tool calls (max MAX_ROUNDS) → final answer + collected UI actions.

Scoped threads (#20 📐 DECISION): the conversation is split by what the user is doing, and each
scope has its own history (sent by the frontend), prompt and toolset. Nothing crosses scopes except
the WorkspaceContext ids and state:

- discovery: no procedure open. Find the right procedure.
- procedure: a procedure is open. Explain it, walk its steps, open a form.
- fill: a form is open in the fill panel. Help complete it (D7: never sees values).
- field: the "?" block about one field. Served by `/forms/ask` (#80), not here.

When a request belongs to another scope the agent says so in one line and calls `ui_leave_scope`;
it never acts outside its scope.

Procedures found (#110): the procedures that `find_procedure` returns in a turn go out with the reply
(`ChatMessage.procedures`: id, title, organism, reason and official URL, in order). The main window
shows them as cards and the reply text is a fixed line pointing there (#131). The panel sends them
back in the history, where they
are written into the assistant turn for the model, so a follow-up such as "obre el primer" refers to
known ids. `ui_select_procedure` only accepts a
procedure that a tool returned in this turn or that an earlier reply of the thread listed.

Follow-ups (#152): the last listed procedures (the cards on screen) also go into the discovery
state, so a question about them is answered with get_procedure instead of a new search. The first
discovery round still requires a tool call; once procedures are listed, `reply` is offered so the
model can answer without one.

Model notes (spike #8): use `llm.chat_model()` with reasoning on (default). Put the workspace state
as explicit ids in the system prompt (open procedure_id, modality_id, step ids, form_refs) and say
"this procedure" / "step sN" refer to them: without that the model asks or re-searches (7/13 vs
11/13 correct tool choices). Redact the user message first: the model echoes pasted IDs."""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Generator, Iterator
from types import SimpleNamespace
from typing import Any

from app.agents import tools
from app.agents.redaction import redact
from app.schemas import (
    ChatMessage,
    ChatRequest,
    ChatResponse,
    ChatScope,
    FillFieldStatus,
    FoundProcedure,
    ProcedureDetail,
    ProcedureSummary,
    UIAction,
    UIActionType,
    WorkspaceContext,
)

log = logging.getLogger(__name__)

MAX_ROUNDS = 5  # model calls per user message; the last one has no tools, to force an answer
MAX_HISTORY = 10  # earlier messages of the thread sent to the model
MAX_FIELDS_LISTED = 40  # per status, in the fill scope block
MAX_PROCEDURES = 5  # procedures listed under one reply

TOOLS_BY_SCOPE: dict[ChatScope, list[str]] = {
    ChatScope.DISCOVERY: [
        "find_procedure",  # #93: iterative search; plain search_procedures is not offered
        "get_procedure",
        "ui_select_procedure",
        "ui_set_filters",
    ],
    ChatScope.PROCEDURE: [
        "get_procedure",
        "get_flow",
        "ui_select_step",
        "ui_set_step_status",
        "ui_open_fill",
        "ui_leave_scope",
    ],
    ChatScope.FILL: [
        "request_missing_values",
        "list_vault_keys",
        "ui_leave_scope",
    ],
}

# At most one of these per reply: the last one wins (they all move the workspace somewhere).
_NAVIGATION = {UIActionType.SELECT_PROCEDURE, UIActionType.LEAVE_SCOPE}
# Actions on the scope being left: dropped when the reply also leaves it.
_IN_SCOPE = {
    UIActionType.SELECT_STEP,
    UIActionType.SET_STEP_STATUS,
    UIActionType.OPEN_FILL,
    UIActionType.REQUEST_MISSING_VALUE,
}

MSG_ERROR = "Ara mateix no puc respondre. Torna-ho a provar d'aquí a una estona."
MSG_TOO_LONG = "No he pogut acabar la resposta. Pots reformular la pregunta?"
MSG_LEAVING = "D'acord, et porto on ho podem fer."
FINAL_NUDGE = (
    "Ja no pots cridar més eines. Respon ara a l'usuari amb el que has trobat; si no has trobat "
    "res, digues-ho i proposa-li com reformular la petició."
)

RULES = """Ets l'assistent d'una aplicació que ajuda la ciutadania a fer tràmits de la \
Generalitat de Catalunya.
- Respon en la llengua de l'usuari (català per defecte), en text pla (sense markdown). Sigues \
breu: com a molt 3 frases curtes. L'aplicació ja mostra botons per obrir tràmits i camps; no els \
expliquis pas a pas.
- Basa't només en el que retornen les eines; cita la URL oficial quan parlis d'un tràmit. \
No t'inventis terminis, taxes ni requisits.
- No demanis mai dades personals al xat (DNI, adreça, IBAN...). Si l'usuari n'escriu, digues-li \
que les introdueixi al panell d'emplenament o a la Caixa forta, no al xat.
- Només pots canviar la pantalla de l'usuari amb les eines ui_*; no diguis que has fet un canvi \
si no has cridat l'eina.
- Aquesta conversa té un àmbit concret (a sota). Si la petició és d'un altre àmbit, respon en una \
línia i crida ui_leave_scope (si està disponible) en lloc de resoldre-la tu. Després de cridar-la \
digues només on portes l'usuari; no demanis res més."""

SCOPE_RULES = {
    ChatScope.DISCOVERY: """ÀMBIT: trobar el tràmit adequat.
- Per a qualsevol petició nova, crida find_procedure abans de dir res, passant-li la petició de \
l'usuari amb les seves paraules, sense resumir-la ni treure'n detalls (la seva situació, per \
exemple "soc una noia trans", és important). Si és una resposta a una pregunta teva, ajunta-la \
amb la petició anterior. No responguis mai de memòria.
- La llista de tràmits trobats la mostra l'aplicació, numerada i amb la URL oficial: no la repeteixis.
- Quan l'usuari triï un tràmit d'una llista anterior ("obre el primer", "vull el de la \
targeta"), crida ui_select_procedure: només així s'obre, no diguis que l'obres sense cridar-la. L'id és el de la llista de tràmits de la teva resposta anterior, o el \
número de l'enllaç del tràmit (…/tramitacio/<id>-…).
- Si hi ha tràmits a la finestra principal (a l'estat de sota), les preguntes sobre ells \
(terminis, requisits, documents, qui els pot demanar, quin li convé, si n'hi ha algun per al seu \
cas) NO són una petició nova: crida get_procedure amb els seus ids i respon a partir del que \
retorni. No tornis a cercar ni obris cap tràmit si l'usuari no ho demana. Crida find_procedure \
només si demana una cosa diferent o diu que cap no li serveix. Per respondre sense cap altra eina \
(un agraïment, una salutació, o quan ja tens la informació), crida reply amb la resposta.""",
    ChatScope.PROCEDURE: """ÀMBIT: el tràmit obert. "Aquest tràmit" i "el pas sN" es refereixen a \
l'estat de sota.
- Explica en què consisteix, qui el pot demanar, els passos i què cal per a cadascun \
(get_procedure, get_flow).
- Per anar a un pas, ui_select_step. Per emplenar un formulari d'un pas, ui_open_fill.
- Si l'estat diu que el tràmit està fora de termini o encara no és obert, digues-ho quan en \
parlis i no n'ofereixis emplenar res: es pot consultar, però no sol·licitar.
- Si l'usuari vol un altre tràmit, crida ui_leave_scope(to="discovery").""",
    ChatScope.FILL: """ÀMBIT: emplenar el formulari obert. "Aquest camp" és el camp en focus.
- No veus mai els valors: només l'estat de cada camp. Els valors es posen al panell \
d'emplenament, al costat del formulari.
- El panell ja mostra tots els camps buits: no els preguntis un per un ni en repeteixis la \
llista. Si l'usuari pregunta què falta o on és un camp, crida request_missing_values (agrupa els \
relacionats, p. ex. tota l'adreça) i digues en una frase per què calen.
- Aquí només es parla del formulari. Preguntes sobre els passos, requisits, terminis o documents \
del tràmit ("quins passos hi ha?", "tornem al tràmit") → ui_leave_scope(to="procedure"). Un altre \
tràmit ("en busco un altre") → ui_leave_scope(to="discovery").""",
}


# Answer without another tool (#152). Discovery forces a tool call on the first round (#111); once
# procedures are listed this is the way to answer a question about them, or a "thanks", instead of
# being forced into a new search or into opening one of them. Handled by the loop, not a registry
# tool: it only ends the turn.
REPLY = "reply"
REPLY_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": REPLY,
        "description": "Respon a l'usuari amb aquest text, sense cap altra eina.",
        "parameters": {
            "type": "object",
            "properties": {"text": {"type": "string", "description": "La resposta, en text pla."}},
            "required": ["text"],
        },
    },
}


def scope_of(ctx: WorkspaceContext) -> ChatScope:
    if ctx.fill is not None:
        return ChatScope.FILL
    if ctx.procedure_id:
        return ChatScope.PROCEDURE
    return ChatScope.DISCOVERY


def tool_schemas(scope: ChatScope) -> list[dict[str, Any]]:
    return tools.schemas(TOOLS_BY_SCOPE[scope])


# --- system prompt -------------------------------------------------------------------------


def system_prompt(
    scope: ChatScope, ctx: WorkspaceContext, listed: list[FoundProcedure] | None = None
) -> str:
    """`listed`: the procedures the main window shows as cards (discovery only, #152)."""
    if scope == ChatScope.DISCOVERY:
        state = _discovery_state(ctx, listed or [])
    else:
        state = {ChatScope.PROCEDURE: _procedure_state, ChatScope.FILL: _fill_state}[scope](ctx)
    return f"{RULES}\n\n{SCOPE_RULES[scope]}\n\nESTAT ACTUAL:\n{state}"


def _discovery_state(ctx: WorkspaceContext, listed: list[FoundProcedure]) -> str:
    filters = {k: v for k, v in ctx.filters.items() if v not in (None, "", [], {})}
    lines = [
        "- Cap tràmit obert. "
        + (f"Filtres del cercador: {json.dumps(filters, ensure_ascii=False)}" if filters
           else "Cap filtre al cercador.")
    ]
    if listed:
        lines.append("- Tràmits a la finestra principal (de la teva última cerca):")
        lines += [f"  {i}. id {p.id}: {p.title}" for i, p in enumerate(listed, 1)]
    return "\n".join(lines)


def _listed(history: list[ChatMessage]) -> list[FoundProcedure]:
    """The procedures of the thread's last search: the cards on screen (#131)."""
    return next((m.procedures for m in reversed(history) if m.procedures), [])


def _procedure_state(ctx: WorkspaceContext) -> str:
    lines = [f"- procedure_id: {ctx.procedure_id}"]
    detail = _procedure(ctx.procedure_id)
    if detail is not None:
        lines.append(f"- Títol: {detail.title}")
        note = term_note(detail)
        if note:
            lines.append(f"- Termini: {note} No n'ofereixis emplenar ni obrir formularis.")
    if ctx.modality_id:
        lines.append(f"- modality_id: {ctx.modality_id}")
    steps = _steps(ctx)
    if steps:
        lines.append("- Passos: " + "; ".join(f"{sid} = {t}" for sid, t in steps))
    lines.append(f"- Pas seleccionat: {ctx.step_id or 'cap'}")
    if ctx.case_id is not None:
        lines.append(f"- case_id: {ctx.case_id}")
    return "\n".join(lines)


def _fill_state(ctx: WorkspaceContext) -> str:
    fill = ctx.fill
    assert fill is not None
    lines = [f"- Formulari obert: kind={fill.form.kind} ref={fill.form.ref}"]
    if ctx.procedure_id:
        title = _procedure_title(ctx.procedure_id)
        lines.append(f"- Del tràmit: {ctx.procedure_id}" + (f" ({title})" if title else ""))
    if ctx.step_id:
        lines.append(f"- Pas: {ctx.step_id}")
    counts = {s: 0 for s in FillFieldStatus}
    for f in fill.fields:
        counts[f.status] += 1
    summary = ", ".join(f"{s.value}={n}" for s, n in counts.items() if n)
    lines.append(f"- Camps: {summary or 'cap'}")
    for status in _LISTED:
        fields = [f for f in fill.fields if f.status == status]
        if fields:
            head = fields[:MAX_FIELDS_LISTED]
            shown = "; ".join(f"{f.field_id} ({f.label or '-'})" for f in head)
            extra = len(fields) - len(head)
            more = f"; … i {extra} més" if extra else ""
            lines.append(f"- {status.value}: {shown}{more}")
    if fill.focus_field_id:
        focus = next((f for f in fill.fields if f.field_id == fill.focus_field_id), None)
        label = f" ({focus.label})" if focus and focus.label else ""
        lines.append(f"- Camp en focus: {fill.focus_field_id}{label}")
    return "\n".join(lines)


_LISTED = (FillFieldStatus.MISSING_VALUE, FillFieldStatus.UNMAPPED, FillFieldStatus.SKIPPED)


def _procedure(procedure_id: str | None) -> ProcedureDetail | None:
    if not procedure_id:
        return None
    try:
        from app.catalogue import service

        return service.get_procedure(procedure_id)
    except Exception:  # noqa: BLE001 — the prompt works with the bare id
        return None


def _procedure_title(procedure_id: str | None) -> str | None:
    detail = _procedure(procedure_id)
    return detail.title if detail else None


def _steps(ctx: WorkspaceContext) -> list[tuple[str, str]]:
    try:
        from app.catalogue import service

        flow = service.get_flow(ctx.procedure_id, ctx.modality_id)
        return [(n.step_id, n.title) for n in flow.nodes]
    except Exception:  # noqa: BLE001
        return []


# --- loop ----------------------------------------------------------------------------------


def respond(request: ChatRequest) -> ChatResponse:
    """One turn, not streamed: the last event of `events` carries the reply."""
    *_, done = events(request, stream=False)
    return done["response"]


def events(request: ChatRequest, stream: bool = True) -> Iterator[dict[str, Any]]:
    """One turn as progress events (#112), for `/chat/stream`:

    - {"type": "thinking"}: a model call started (the model reasons before it answers).
    - {"type": "tool", "name": ...}: the agent is running this tool.
    - {"type": "delta", "text": ...}: more answer text (only when `stream`).
    - {"type": "reset"}: drop the text streamed so far: that round ended in tool calls.
    - {"type": "done", "response": ChatResponse}: always last; its message is authoritative.
    """
    ctx = request.context
    scope = scope_of(ctx)
    text, redacted = redact(request.message)
    tag = {"procedure_id": ctx.procedure_id, "step_id": ctx.step_id}

    procedures: list[FoundProcedure] = []  # this turn's find_procedure results, in order (#110)

    def reply(content: str, actions: list[UIAction] | None = None) -> dict[str, Any]:
        response = ChatResponse(
            message=ChatMessage(
                role="assistant", content=content, procedures=procedures[:MAX_PROCEDURES], **tag
            ),
            ui_actions=_dedupe(actions or []),
            scope=scope,
            redacted=redacted,
        )
        return {"type": "done", "response": response}

    from app.config import get_settings

    if not get_settings().llm_api_key:
        yield reply(MSG_ERROR)
        return

    listed = _listed(request.history) if scope == ChatScope.DISCOVERY else []
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": system_prompt(scope, ctx, listed)},
        *_history(request.history),
        {"role": "user", "content": text},
    ]
    schemas = tool_schemas(scope) + ([REPLY_SCHEMA] if listed else [])
    allowed = {s["function"]["name"] for s in schemas}
    actions: list[UIAction] = []

    for round_ in range(MAX_ROUNDS):
        last = round_ == MAX_ROUNDS - 1
        if last:
            messages.append({"role": "system", "content": FINAL_NUDGE})
        yield {"type": "thinking"}
        kwargs: dict[str, Any] = {"messages": messages, **({} if last else {"tools": schemas})}
        if scope == ChatScope.DISCOVERY and round_ == 0:
            # Search before answering (#111): the model otherwise asks questions from memory.
            # Without it the model also says "I open it" without calling the tool (#152).
            kwargs["tool_choice"] = "required"
        try:
            if stream:
                content, calls = yield from _complete_streamed(kwargs)
            else:
                content, calls = _complete(kwargs)
        except Exception as e:  # noqa: BLE001 — the chat must answer something
            log.warning("chat: LLM call failed: %s", e)
            yield reply(MSG_ERROR, actions)
            return
        if last:
            calls = []
        if not calls:
            yield reply(content.strip() or MSG_TOO_LONG, actions)
            return
        if stream and content:
            yield {"type": "reset"}
        messages.append(
            {
                "role": "assistant",
                "content": content,
                "tool_calls": [
                    {
                        "id": c.id,
                        "type": "function",
                        "function": {"name": c.function.name, "arguments": c.function.arguments},
                    }
                    for c in calls
                ],
            }
        )
        found: str | None = None
        answer: str | None = None
        for c in calls:
            unseen = _unseen_procedure(c, messages)
            if c.function.name == REPLY and REPLY in allowed and len(calls) > 1:
                # Written before the other tools' results: answer once they are in.
                result_content = json.dumps({"error": "Crida reply sola, amb els resultats."})
            elif c.function.name == REPLY and REPLY in allowed:
                answer = _reply_text(c)
                result_content = "{}"
            elif unseen:
                result_content = json.dumps({"error": unseen}, ensure_ascii=False)
            elif c.function.name in allowed:
                yield {"type": "tool", "name": c.function.name}
                result = tools.call(c.function.name, _arguments(c, text), context=ctx)
                result_content = result.content
                if result.ui_action is not None:
                    actions.append(result.ui_action)
                if c.function.name == "find_procedure":
                    found = result_content
                    seen = {p.id for p in procedures}
                    procedures += [p for p in _found_procedures(found) if p.id not in seen]
            else:
                result_content = json.dumps({"error": f"{c.function.name} is not available here"})
            messages.append({"role": "tool", "tool_call_id": c.id, "content": result_content})
        if found is not None and not any(a.type in _NAVIGATION for a in actions):
            # The finder's answer is shown as it is (#111): the model reworded it, dropped URLs
            # and added questions of its own.
            listed = _render_found(found)
            if listed:
                # The panel numbers its open buttons as the text numbers the procedures (#121).
                procedures[:] = _found_procedures(found)
                yield reply(listed, actions)
                return
        if any(a.type == UIActionType.LEAVE_SCOPE for a in actions):
            # The user is moving to another thread: answer there, not here.
            yield reply(content.strip() or MSG_LEAVING, actions)
            return
        if answer:
            yield reply(answer, actions)
            return
    yield reply(MSG_TOO_LONG, actions)


def _reply_text(call: Any) -> str:
    try:
        args = json.loads(call.function.arguments or "{}")
    except ValueError:
        return ""
    return str(args.get("text") or "").strip() if isinstance(args, dict) else ""


def _complete(kwargs: dict[str, Any]) -> tuple[str, list[Any]]:
    from app.agents import llm

    resp = llm.client().chat.completions.create(model=llm.chat_model(), **kwargs)
    msg = resp.choices[0].message
    return msg.content or "", getattr(msg, "tool_calls", None) or []


def _complete_streamed(
    kwargs: dict[str, Any],
) -> Generator[dict[str, Any], None, tuple[str, list[Any]]]:
    """Stream one model call: yield its text as `delta` events, return (text, tool calls) with
    the tool-call fragments joined by index."""
    from app.agents import llm

    chunks = llm.client().chat.completions.create(model=llm.chat_model(), stream=True, **kwargs)
    text: list[str] = []
    parts: dict[int, dict[str, str]] = {}
    for chunk in chunks:
        if not chunk.choices:
            continue
        delta = chunk.choices[0].delta
        if delta.content:
            text.append(delta.content)
            yield {"type": "delta", "text": delta.content}
        for tc in delta.tool_calls or []:
            p = parts.setdefault(tc.index, {"id": "", "name": "", "arguments": ""})
            p["id"] = tc.id or p["id"]
            if tc.function is not None:
                p["name"] += tc.function.name or ""
                p["arguments"] += tc.function.arguments or ""
    calls = [
        SimpleNamespace(
            id=p["id"] or f"call{i}",
            function=SimpleNamespace(name=p["name"], arguments=p["arguments"] or "{}"),
        )
        for i, p in sorted(parts.items())
    ]
    return "".join(text), calls


def _unseen_procedure(call: Any, messages: list[dict[str, Any]]) -> str | None:
    """An error when ui_select_procedure names an id that no earlier message or tool result of this
    thread shows (#111, #110): the model otherwise opens a procedure it never searched for."""
    if call.function.name != "ui_select_procedure":
        return None
    try:
        pid = str(json.loads(call.function.arguments or "{}").get("procedure_id", "")).strip()
    except (ValueError, AttributeError):
        return None  # the tool reports bad arguments itself
    shown = (m.get("content") or "" for m in messages if m["role"] != "system")
    if pid and any(re.search(rf"(?<![\w-]){re.escape(pid)}(?![\w])", c) for c in shown):
        return None
    return (
        f"El tràmit {pid!r} no ha sortit en aquesta conversa. Crida find_procedure amb la "
        "petició de l'usuari abans d'obrir-ne cap."
    )


MSG_NOT_FOUND = "No he trobat cap tràmit per a això. Pots explicar-ho amb altres paraules?"


def msg_found(n: int) -> str:
    """The chat line for a search that found procedures: the main window shows them as cards (#131)."""
    found = "1 tràmit que pot encaixar" if n == 1 else f"{n} tràmits que poden encaixar"
    return (
        f"He trobat {found}: els tens a la finestra principal. Si cap no és el que busques, "
        "explica'm més el teu cas o demana'm una altra cerca."
    )


def term_note(p: FoundProcedure | ProcedureSummary) -> str | None:
    """One fixed line for a procedure that cannot be applied for now (#139); None when it can."""
    name = f"«{p.title}»"
    if p.term_status == "closed":
        return f"{name} està fora de termini: el pots consultar, però ara no es pot sol·licitar."
    if p.term_status == "upcoming":
        when = f" (s'obre el {p.next_opening:%d/%m/%Y})" if p.next_opening else ""
        return f"{name} encara no està obert{when}: el pots consultar, però encara no es pot sol·licitar."
    return None


def _render_found(content: str) -> str | None:
    """The reply for a find_procedure result: a fixed line pointing to the cards in the main
    window (#131), then the finder's question if any. None if not a result."""
    try:
        data = json.loads(content)
    except ValueError:
        return None
    if not isinstance(data, dict) or "procedures" not in data:
        return None  # an error: the model explains it
    procedures = data.get("procedures") or []
    question = (data.get("question") or "").strip()
    if not procedures:
        return question or MSG_NOT_FOUND
    notes = [n for f in _found_procedures(content) if (n := term_note(f))]
    lines = [msg_found(len(procedures)), *notes, question]
    return "\n\n".join(x for x in lines if x)


def _arguments(call: Any, user_text: str) -> Any:
    """The model's tool arguments; find_procedure also gets the user's own words (#111): the model
    rewrites the request and drops the words that identify the procedure (e.g. "trans")."""
    if call.function.name != "find_procedure":
        return call.function.arguments
    try:
        args = json.loads(call.function.arguments or "{}")
    except ValueError:
        return call.function.arguments
    if not isinstance(args, dict):
        return call.function.arguments
    args.setdefault("request", user_text)
    return {**args, "message": user_text}


def _history(history: list[ChatMessage]) -> list[dict[str, str]]:
    """The thread's last turns. Redacted again: the frontend history is not trusted. An assistant
    turn that listed procedures carries their ids, so the model can open the one the user picks."""
    out = []
    for m in history[-MAX_HISTORY:]:
        content = redact(m.content)[0] if m.content.strip() else ""
        if m.role == "assistant" and m.procedures:
            listed = "; ".join(
                f"{i}. id {p.id}: {p.title}" + ("" if p.in_term else " (fora de termini)")
                for i, p in enumerate(m.procedures, 1)
            )
            content = f"{content}\n[Tràmits llistats sota aquesta resposta: {listed}]".strip()
        if content:
            out.append({"role": m.role, "content": content})
    return out


def _found_procedures(content: str) -> list[FoundProcedure]:
    """Procedures in a find_procedure result (FinderResult JSON); none on an error result."""
    try:
        items = json.loads(content).get("procedures") or []
    except (ValueError, AttributeError):
        return []
    out = []
    for p in items:
        if isinstance(p, dict) and p.get("id") and p.get("title"):
            out.append(
                FoundProcedure(
                    id=str(p["id"]),
                    title=p["title"],
                    url=p.get("url"),
                    reason=p.get("reason") or "",
                    organism=p.get("organism") or "",
                    term_status=p.get("term_status") or "no_term",
                    next_opening=p.get("next_opening"),
                )
            )
    return out


def _dedupe(actions: list[UIAction]) -> list[UIAction]:
    """Drop repeated actions; keep only the last navigation (select_procedure / leave_scope), and
    when the reply leaves the scope, drop the actions on the scope being left."""
    last_nav = max((i for i, a in enumerate(actions) if a.type in _NAVIGATION), default=None)
    leaving = last_nav is not None and actions[last_nav].type == UIActionType.LEAVE_SCOPE
    seen: set[str] = set()
    out = []
    for i, a in enumerate(actions):
        if a.type in _NAVIGATION and i != last_nav:
            continue
        if leaving and a.type in _IN_SCOPE:
            continue
        key = json.dumps(a.model_dump(mode="json"), sort_keys=True)
        if key not in seen:
            seen.add(key)
            out.append(a)
    return out
