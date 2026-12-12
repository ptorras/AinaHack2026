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
(`ChatMessage.procedures`, id, title and official URL, in order). The panel shows them as links and
sends them back in the history, where they are written into the assistant turn for the model, so a
follow-up such as "obre el primer" refers to known ids. `ui_select_procedure` only accepts a
procedure that a tool returned in this turn or that an earlier reply of the thread listed.

Model notes (spike #8): use `llm.chat_model()` with reasoning on (default). Put the workspace state
as explicit ids in the system prompt (open procedure_id, modality_id, step ids, form_refs) and say
"this procedure" / "step sN" refer to them: without that the model asks or re-searches (7/13 vs
11/13 correct tool choices). Redact the user message first: the model echoes pasted IDs."""

from __future__ import annotations

import json
import logging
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
UNKNOWN_PROCEDURE = (
    "Aquest tràmit no ha sortit en aquesta conversa. Busca'l amb find_procedure o tria'n un dels "
    "tràmits llistats."
)
FINAL_NUDGE = (
    "Ja no pots cridar més eines. Respon ara a l'usuari amb el que has trobat; si no has trobat "
    "res, digues-ho i proposa-li com reformular la petició."
)

RULES = """Ets l'assistent d'una aplicació que ajuda la ciutadania a fer tràmits de la \
Generalitat de Catalunya.
- Respon en la llengua de l'usuari (català per defecte), amb frases curtes i clares, en text \
pla (sense markdown).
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
- Busca amb find_procedure, passant-li la petició de l'usuari amb les seves paraules.
- Si find_procedure retorna una pregunta aclaridora, fes-la a l'usuari tal qual.
- Els tràmits que retorna find_procedure es mostren sota la teva resposta, numerats en el mateix \
ordre i amb la seva URL oficial. Si en parles, segueix aquest ordre i aquesta numeració, i no \
repeteixis les URL al text.
- Quan l'usuari triï un tràmit, o n'hi hagi un de clarament adequat, obre'l amb \
ui_select_procedure i el seu id. "El primer", "el segon"... es refereixen a la llista de la teva \
resposta anterior.""",
    ChatScope.PROCEDURE: """ÀMBIT: el tràmit obert. "Aquest tràmit" i "el pas sN" es refereixen a \
l'estat de sota.
- Explica en què consisteix, qui el pot demanar, els passos i què cal per a cadascun \
(get_procedure, get_flow).
- Per anar a un pas, ui_select_step. Per emplenar un formulari d'un pas, ui_open_fill.
- Si l'usuari vol un altre tràmit, crida ui_leave_scope(to="discovery").""",
    ChatScope.FILL: """ÀMBIT: emplenar el formulari obert. "Aquest camp" és el camp en focus.
- No veus mai els valors: només l'estat de cada camp. Els valors es posen al panell \
d'emplenament, al costat del formulari.
- Per demanar els camps que falten, crida request_missing_values (agrupa els relacionats, \
p. ex. tota l'adreça).
- Aquí només es parla del formulari. Preguntes sobre els passos, requisits, terminis o documents \
del tràmit ("quins passos hi ha?", "tornem al tràmit") → ui_leave_scope(to="procedure"). Un altre \
tràmit ("en busco un altre") → ui_leave_scope(to="discovery").""",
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


def system_prompt(scope: ChatScope, ctx: WorkspaceContext) -> str:
    state = {
        ChatScope.DISCOVERY: _discovery_state,
        ChatScope.PROCEDURE: _procedure_state,
        ChatScope.FILL: _fill_state,
    }[scope](ctx)
    return f"{RULES}\n\n{SCOPE_RULES[scope]}\n\nESTAT ACTUAL:\n{state}"


def _discovery_state(ctx: WorkspaceContext) -> str:
    filters = {k: v for k, v in ctx.filters.items() if v not in (None, "", [], {})}
    if not filters:
        return "- Cap tràmit obert. Cap filtre al cercador."
    return f"- Cap tràmit obert. Filtres del cercador: {json.dumps(filters, ensure_ascii=False)}"


def _procedure_state(ctx: WorkspaceContext) -> str:
    lines = [f"- procedure_id: {ctx.procedure_id}"]
    title = _procedure_title(ctx.procedure_id)
    if title:
        lines.append(f"- Títol: {title}")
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


def _procedure_title(procedure_id: str | None) -> str | None:
    if not procedure_id:
        return None
    try:
        from app.catalogue import service

        detail = service.get_procedure(procedure_id)
        return detail.title if detail else None
    except Exception:  # noqa: BLE001 — the prompt works with the bare id
        return None


def _steps(ctx: WorkspaceContext) -> list[tuple[str, str]]:
    try:
        from app.catalogue import service

        flow = service.get_flow(ctx.procedure_id, ctx.modality_id)
        return [(n.step_id, n.title) for n in flow.nodes]
    except Exception:  # noqa: BLE001
        return []


# --- loop ----------------------------------------------------------------------------------


def respond(request: ChatRequest) -> ChatResponse:
    ctx = request.context
    scope = scope_of(ctx)
    text, redacted = redact(request.message)
    tag = {"procedure_id": ctx.procedure_id, "step_id": ctx.step_id}

    found: list[FoundProcedure] = []  # this turn's find_procedure results, in order
    known = {p.id for m in request.history for p in m.procedures}

    def reply(content: str, actions: list[UIAction] | None = None) -> ChatResponse:
        return ChatResponse(
            message=ChatMessage(
                role="assistant", content=content, procedures=found[:MAX_PROCEDURES], **tag
            ),
            ui_actions=_dedupe(actions or []),
            scope=scope,
            redacted=redacted,
        )

    from app.config import get_settings

    if not get_settings().llm_api_key:
        return reply(MSG_ERROR)

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": system_prompt(scope, ctx)},
        *_history(request.history),
        {"role": "user", "content": text},
    ]
    schemas = tool_schemas(scope)
    allowed = {s["function"]["name"] for s in schemas}
    actions: list[UIAction] = []

    from app.agents import llm

    for round_ in range(MAX_ROUNDS):
        last = round_ == MAX_ROUNDS - 1
        if last:
            messages.append({"role": "system", "content": FINAL_NUDGE})
        try:
            resp = llm.client().chat.completions.create(
                model=llm.chat_model(), messages=messages, **({} if last else {"tools": schemas})
            )
        except Exception as e:  # noqa: BLE001 — the chat must answer something
            log.warning("chat: LLM call failed: %s", e)
            return reply(MSG_ERROR, actions)
        msg = resp.choices[0].message
        calls = [] if last else getattr(msg, "tool_calls", None) or []
        if not calls:
            return reply((msg.content or "").strip() or MSG_TOO_LONG, actions)
        messages.append(
            {
                "role": "assistant",
                "content": msg.content or "",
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
        for c in calls:
            if c.function.name not in allowed:
                content = json.dumps({"error": f"{c.function.name} is not available here"})
            elif c.function.name == "ui_select_procedure" and _procedure_arg(c) not in known:
                content = json.dumps({"error": UNKNOWN_PROCEDURE}, ensure_ascii=False)
            else:
                result = tools.call(c.function.name, c.function.arguments, context=ctx)
                content = result.content
                if result.ui_action is not None:
                    actions.append(result.ui_action)
                if c.function.name == "find_procedure":
                    for p in _found_procedures(content):
                        if p.id not in known:
                            known.add(p.id)
                            found.append(p)
            messages.append({"role": "tool", "tool_call_id": c.id, "content": content})
        if any(a.type == UIActionType.LEAVE_SCOPE for a in actions):
            # The user is moving to another thread: answer there, not here.
            return reply((msg.content or "").strip() or MSG_LEAVING, actions)
    return reply(MSG_TOO_LONG, actions)


def _history(history: list[ChatMessage]) -> list[dict[str, str]]:
    """The thread's last turns. Redacted again: the frontend history is not trusted. An assistant
    turn that listed procedures carries their ids, so the model can open the one the user picks."""
    out = []
    for m in history[-MAX_HISTORY:]:
        content = redact(m.content)[0] if m.content.strip() else ""
        if m.role == "assistant" and m.procedures:
            listed = "; ".join(f"{i}. id {p.id}: {p.title}" for i, p in enumerate(m.procedures, 1))
            content = f"{content}\n[Tràmits llistats sota aquesta resposta: {listed}]".strip()
        if content:
            out.append({"role": m.role, "content": content})
    return out


def _procedure_arg(call: Any) -> str | None:
    try:
        args = json.loads(call.function.arguments or "{}")
    except ValueError:
        return None
    return str(args.get("procedure_id")) if isinstance(args, dict) else None


def _found_procedures(content: str) -> list[FoundProcedure]:
    """Procedures in a find_procedure result (FinderResult JSON); none on an error result."""
    try:
        items = json.loads(content).get("procedures") or []
    except (ValueError, AttributeError):
        return []
    out = []
    for p in items:
        if isinstance(p, dict) and p.get("id") and p.get("title"):
            out.append(FoundProcedure(id=str(p["id"]), title=p["title"], url=p.get("url")))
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
