"""Agent tool registry (D4). Each tool: an OpenAI function schema + a Python handler that
returns JSON-serialisable data. Tools may only call metadata functions of the vault (see
vault/service.py). `ui_*` tools (and `request_missing_values`) do not act; they are collected and
returned to the frontend as UIAction objects.

The chat loop uses `schemas()` for the `tools=` argument and `call()` to run a tool call; `call()`
never raises, so a failing tool becomes an error result the model can recover from. The loop passes
the request's `WorkspaceContext` to `call()`; tools that need it (e.g. `request_missing_values`,
which builds its payload from `context.fill`) read it with `current_context()`. It is not a tool
parameter, so the model cannot forge it.
"""

import json
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from app.catalogue.search import PROCEDURE_TYPES
from app.schemas import (
    FormField,
    FormRef,
    MissingValueRequest,
    StepStatus,
    UIAction,
    UIActionType,
    WorkspaceContext,
)
from app.vault.keys import NAMESPACES

_CONTEXT: ContextVar[WorkspaceContext | None] = ContextVar("workspace_context", default=None)


def current_context() -> WorkspaceContext | None:
    """The WorkspaceContext of the chat request whose tool call is running."""
    return _CONTEXT.get()


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[..., Any]
    ui_action: UIActionType | None = None

    @property
    def is_ui_action(self) -> bool:
        return self.ui_action is not None

    def schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


REGISTRY: dict[str, Tool] = {}


def tool(
    name: str,
    description: str,
    parameters: dict[str, Any],
    *,
    ui_action: UIActionType | None = None,
):
    def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
        REGISTRY[name] = Tool(name, description, parameters, fn, ui_action)
        return fn

    return decorator


def schemas(names: list[str] | None = None) -> list[dict[str, Any]]:
    """Tool schemas for `tools=`: all of them, or only `names` (a chat scope's toolset)."""
    if names is None:
        return [t.schema() for t in REGISTRY.values()]
    return [REGISTRY[n].schema() for n in names if n in REGISTRY]


@dataclass
class ToolResult:
    content: str  # JSON string for the `tool` message
    ui_action: UIAction | None = None


def call(
    name: str,
    arguments: str | dict[str, Any] | None,
    context: WorkspaceContext | None = None,
) -> ToolResult:
    """Run one tool call from the model. Errors become `{"error": ...}` results."""
    token = _CONTEXT.set(context)
    try:
        return _call(name, arguments)
    finally:
        _CONTEXT.reset(token)


def _call(name: str, arguments: str | dict[str, Any] | None) -> ToolResult:
    t = REGISTRY.get(name)
    if t is None:
        return _error(f"unknown tool {name!r}")
    try:
        args = json.loads(arguments) if isinstance(arguments, str) else dict(arguments or {})
    except ValueError as e:
        return _error(f"invalid arguments: {e}")
    if not isinstance(args, dict):
        return _error("invalid arguments: must be a JSON object")
    try:
        result = t.handler(**args)
    except (TypeError, ValueError) as e:
        return _error(f"invalid arguments: {e}")
    except NotImplementedError:
        return _error(f"{name} is not available yet")
    except Exception as e:  # noqa: BLE001 — surface to the model, keep the loop alive
        return _error(f"{name} failed: {type(e).__name__}")
    if isinstance(result, UIAction):
        return ToolResult(json.dumps({"ok": True, "ui_action": result.type.value}), result)
    return ToolResult(json.dumps(_jsonable(result), ensure_ascii=False))


def _error(msg: str) -> ToolResult:
    return ToolResult(json.dumps({"error": msg}, ensure_ascii=False))


def _jsonable(x: Any) -> Any:
    if isinstance(x, BaseModel):
        return x.model_dump(mode="json", exclude_none=True)
    if isinstance(x, list | tuple):
        return [_jsonable(i) for i in x]
    if isinstance(x, dict):
        return {k: _jsonable(v) for k, v in x.items()}
    return x


# --- shared schema fragments ----------------------------------------------------------------

_STR = {"type": "string"}
_FORM_REF = {
    "type": "object",
    "description": "A form: kind + stored file id, download URL or page URL (from get_flow)",
    "properties": {
        "kind": {"type": "string", "enum": ["pdf", "web", "docx", "xlsx"]},
        "ref": _STR,
    },
    "required": ["kind", "ref"],
}
_FILTERS = {
    "category": {
        "type": "array",
        "items": _STR,
        "description": "Category path prefix, e.g. ['Educació', 'Beques']",
    },
    "profile": {"type": "string", "description": "Audience profile, e.g. 'Ciutadania'"},
    "online": {"type": "boolean", "description": "Only procedures that can be done online"},
    "organism": {"type": "string", "description": "Responsible body"},
}


def _obj(properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {"type": "object", "properties": properties, "required": required or []}


# --- data tools ----------------------------------------------------------------------------


@tool(
    "search_procedures",
    "Search the catalogue of Generalitat de Catalunya procedures (tràmits). Returns summaries "
    "with id, title and categories, best match first; editions of a yearly call appear once, as "
    "the latest edition. Use it before answering any question about a procedure. Filters are "
    "optional: add `tipus` or `profile` only when the user's request makes them clear.",
    _obj(
        {
            "query": {"type": "string", "description": "Free text in Catalan"},
            **_FILTERS,
            "tipus": {
                "type": "string",
                "enum": list(PROCEDURE_TYPES),
                "description": "Procedure type, e.g. 'Ajuts, beques i subvencions' for grants",
            },
            "limit": {
                "type": "integer",
                "minimum": 1,
                "maximum": 20,
                "default": 8,
                "description": "Number of results",
            },
        },
        ["query"],
    ),
)
def search_procedures(
    query: str,
    category: list[str] | None = None,
    profile: str | None = None,
    online: bool | None = None,
    organism: str | None = None,
    tipus: str | None = None,
    limit: int = 8,
):
    from app.catalogue import service
    from app.catalogue.search import SearchFilters

    if tipus is not None and tipus not in PROCEDURE_TYPES:
        raise ValueError(f"unknown tipus {tipus!r}")
    filters = SearchFilters(
        category=category, profile=profile, online=online, organism=organism, tipus=tipus
    )
    return service.search_procedures(query, filters, min(max(int(limit), 1), 20))


@tool(
    "get_procedure",
    "Full detail of one procedure: description, audience, official source URLs and modalities "
    "with their steps, deadlines, fees and required documentation.",
    _obj({"procedure_id": _STR}, ["procedure_id"]),
)
def get_procedure(procedure_id: str):
    from app.catalogue import service

    detail = service.get_procedure(procedure_id)
    return detail if detail is not None else {"error": f"procedure {procedure_id!r} not found"}


@tool(
    "get_flow",
    "Structured flow of a procedure modality: ordered steps with their requirements (forms to "
    "fill, documents to present, payments, appointments). Defaults to the first modality.",
    _obj({"procedure_id": _STR, "modality_id": _STR}, ["procedure_id"]),
)
def get_flow(procedure_id: str, modality_id: str | None = None):
    from app.catalogue import service

    return service.get_flow(procedure_id, modality_id)


@tool(
    "find_procedure",
    "Find the procedure for a request in the user's own words (e.g. 'Ha mort el meu pare'). Runs "
    "several literal searches with official wording and returns up to 3 procedures with their "
    "official URL and why each fits, or a clarifying question when the request is ambiguous. "
    "Prefer it to search_procedures for requests that do not name the procedure.",
    _obj({"request": {"type": "string", "description": "The user's request, as written"}}, ["request"]),
)
def find_procedure(request: str, message: str | None = None):
    # `message` is not in the schema: the chat adds the user's literal message (#111).
    from app.agents.procedure_finder import find_procedure as run

    return run(request, message=message)


@tool(
    "list_vault_keys",
    "The personal data the vault knows about (e.g. identitat.nif, «DNI/NIF o NIE») and whether "
    "the user has it: status present, missing (no value yet) or expired (expiry date passed). "
    "Never returns the values themselves. Filter by status or namespace to keep the list short.",
    _obj({
        "status": {"type": "string", "enum": ["present", "missing", "expired"],
                   "description": "Only keys with this status"},
        "namespace": {"type": "string", "enum": list(NAMESPACES),
                      "description": "Only keys in this namespace (the part before the dot)"},
    }),
)
def list_vault_keys(status: str | None = None, namespace: str | None = None):
    from app.vault import service

    return service.key_statuses(status, namespace)


@tool(
    "propose_fill_plan",
    "Map the fields of a form to the user's vault keys. Returns a value-free plan "
    "(field_id → vault key) and the fields with no stored data (missing). Follow it with "
    "ui_open_fill so the user can review and approve.",
    _obj({"form_ref": _FORM_REF}, ["form_ref"]),
)
def propose_fill_plan(form_ref: dict[str, Any]):
    from app.forms import service

    form = FormRef.model_validate(form_ref)
    return service.propose_plan(form, service.inspect(form))


# --- UI actions (D10): the handler only validates and packs the payload -------------------


def _ui(action: UIActionType, **payload: Any) -> UIAction:
    return UIAction(type=action, payload={k: v for k, v in payload.items() if v is not None})


@tool(
    "request_missing_values",
    "Ask the user for fields of the open form that the vault could not fill (status "
    "missing_value or unmapped in the workspace context). Highlights them in the fill panel "
    "next to the form, where the user types the values; you never see them, only the new statuses. "
    "Group related fields (e.g. the whole address) in one call. Never ask for personal data in "
    "the chat text itself.",
    _obj(
        {
            "field_ids": {
                "type": "array",
                "items": _STR,
                "minItems": 1,
                "description": "field_ids from the open form in the workspace context",
            },
            "reason": {
                "type": "string",
                "description": "Short Catalan explanation shown on the card",
            },
        },
        ["field_ids"],
    ),
    ui_action=UIActionType.REQUEST_MISSING_VALUE,
)
def request_missing_values(field_ids: list[str], reason: str | None = None):
    if not field_ids:
        raise ValueError("field_ids must not be empty")
    ctx = current_context()
    if ctx is None or ctx.fill is None:
        raise ValueError("no form is open in the workspace")
    askable = {f.field_id: f for f in ctx.fill.pending()}
    unknown = [i for i in field_ids if i not in askable]
    if unknown:
        raise ValueError(f"not pending fields of the open form: {unknown}")
    fields = [
        FormField.model_validate(askable[i].model_dump(include=set(FormField.model_fields)))
        for i in dict.fromkeys(field_ids)
    ]
    req = MissingValueRequest(form=ctx.fill.form, fields=fields, reason=reason)
    return UIAction(type=UIActionType.REQUEST_MISSING_VALUE, payload=req.model_dump(mode="json"))


@tool(
    "ui_select_procedure",
    "Open a procedure in the user's workspace.",
    _obj({"procedure_id": _STR, "modality_id": _STR}, ["procedure_id"]),
    ui_action=UIActionType.SELECT_PROCEDURE,
)
def ui_select_procedure(procedure_id: str, modality_id: str | None = None):
    return _ui(UIActionType.SELECT_PROCEDURE, procedure_id=procedure_id, modality_id=modality_id)


@tool(
    "ui_select_step",
    "Focus one step of the open procedure's flow.",
    _obj({"step_id": _STR}, ["step_id"]),
    ui_action=UIActionType.SELECT_STEP,
)
def ui_select_step(step_id: str):
    return _ui(UIActionType.SELECT_STEP, step_id=step_id)


@tool(
    "ui_set_filters",
    "Set the filters of the procedure browser.",
    _obj(dict(_FILTERS)),
    ui_action=UIActionType.SET_FILTERS,
)
def ui_set_filters(
    category: list[str] | None = None,
    profile: str | None = None,
    online: bool | None = None,
    organism: str | None = None,
):
    return _ui(
        UIActionType.SET_FILTERS,
        category=category,
        profile=profile,
        online=online,
        organism=organism,
    )


@tool(
    "ui_set_step_status",
    "Mark a step of the user's case as pending, in progress, done or skipped.",
    _obj(
        {"step_id": _STR, "status": {"type": "string", "enum": [s.value for s in StepStatus]}},
        ["step_id", "status"],
    ),
    ui_action=UIActionType.SET_STEP_STATUS,
)
def ui_set_step_status(step_id: str, status: str):
    return _ui(UIActionType.SET_STEP_STATUS, step_id=step_id, status=StepStatus(status).value)


@tool(
    "ui_open_fill",
    "Open the fill dialog for a form so the user reviews the plan and consents to filling it.",
    _obj({"form_ref": _FORM_REF, "step_id": _STR}, ["form_ref"]),
    ui_action=UIActionType.OPEN_FILL,
)
def ui_open_fill(form_ref: dict[str, Any], step_id: str | None = None):
    form = FormRef.model_validate(form_ref)
    ctx = current_context()
    if ctx is not None and ctx.procedure_id:
        from app.catalogue import service

        procedure = service.get_procedure(ctx.procedure_id)
        if procedure is not None and not procedure.in_term:
            # #139: out-of-term procedures can be read, not filled in.
            return {"error": "Aquest tràmit està fora de termini: no es pot emplenar ara. "
                             "Digues-ho a l'usuari."}
    return _ui(UIActionType.OPEN_FILL, form_ref=form.model_dump(exclude_none=True), step_id=step_id)


@tool(
    "ui_leave_scope",
    "Move the user out of the current conversation when the request belongs elsewhere: "
    "to='procedure' closes the open form and goes back to its procedure; to='discovery' closes "
    "the procedure to search for another one. Use it instead of handling an out-of-scope request.",
    _obj(
        {
            "to": {"type": "string", "enum": ["procedure", "discovery"]},
            "reason": {"type": "string", "description": "Short Catalan explanation for the user"},
        },
        ["to"],
    ),
    ui_action=UIActionType.LEAVE_SCOPE,
)
def ui_leave_scope(to: str, reason: str | None = None):
    if to not in ("procedure", "discovery"):
        raise ValueError(f"unknown scope {to!r}")
    return _ui(UIActionType.LEAVE_SCOPE, to=to, reason=reason)
