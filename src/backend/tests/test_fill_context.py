"""#68: value-free fill state in the chat context, and the request_missing_values payload."""

import json
import typing

from pydantic import BaseModel

from app.agents.tools import call, current_context
from app.schemas import (
    ChatRequest,
    FillContext,
    FillFieldState,
    FillFieldStatus,
    FillOverviewRequest,
    FillPlan,
    FillPlanItem,
    FormField,
    FormFillRequest,
    FormRef,
    MissingValueRequest,
    UIActionType,
    WorkspaceContext,
)

FORM = FormRef(kind="pdf", ref="f1")
FIELDS = [
    FormField(field_id="nif", label="NIF"),
    FormField(field_id="cp", label="Codi postal", context="Adreça"),
    FormField(field_id="plate", label="Matrícula"),
    FormField(field_id="kind", label="Tipus", field_type="select", options=["A", "B"]),
]
PLAN = FillPlan(
    form=FORM,
    items=[
        FillPlanItem(field_id="nif", vault_key="identity.nif"),
        FillPlanItem(field_id="cp", vault_key="address.postal_code"),
    ],
    missing=["cp", "plate", "kind"],
)


def _ctx(**status: FillFieldStatus) -> WorkspaceContext:
    fill = FillContext.from_plan(FIELDS, PLAN)
    for f in fill.fields:
        f.status = status.get(f.field_id, f.status)
    return WorkspaceContext(fill=fill)


def test_from_plan_statuses():
    fill = FillContext.from_plan(FIELDS, PLAN)
    got = {f.field_id: (f.status, f.vault_key) for f in fill.fields}
    assert got == {
        "nif": (FillFieldStatus.AUTOFILL, "identity.nif"),
        "cp": (FillFieldStatus.MISSING_VALUE, "address.postal_code"),
        "plate": (FillFieldStatus.UNMAPPED, None),
        "kind": (FillFieldStatus.UNMAPPED, None),
    }
    assert fill.form == FORM
    assert [f.field_id for f in fill.pending()] == ["cp", "plate", "kind"]


def test_request_missing_values_builds_payload_from_context():
    r = call(
        "request_missing_values",
        {"field_ids": ["plate", "kind", "plate"], "reason": "Cal per al formulari"},
        context=_ctx(),
    )
    assert r.ui_action is not None and r.ui_action.type == UIActionType.REQUEST_MISSING_VALUE
    req = MissingValueRequest.model_validate(r.ui_action.payload)
    assert req.form == FORM and req.reason == "Cal per al formulari"
    assert [f.field_id for f in req.fields] == ["plate", "kind"]  # deduplicated, in order
    assert req.fields[1].options == ["A", "B"] and req.fields[1].field_type == "select"
    assert "status" not in r.ui_action.payload["fields"][0]
    # The model only learns that the card was shown.
    assert json.loads(r.content) == {"ok": True, "ui_action": "request_missing_value"}


def test_request_missing_values_rejects_bad_fields():
    for args, ctx in [
        ({"field_ids": ["plate"]}, None),  # no context
        ({"field_ids": ["plate"]}, WorkspaceContext()),  # no open form
        ({"field_ids": ["nope"]}, _ctx()),  # not a field of the form
        ({"field_ids": ["nif"]}, _ctx()),  # autofilled: nothing to ask
        ({"field_ids": ["plate"]}, _ctx(plate=FillFieldStatus.ANSWERED)),  # already answered
    ]:
        r = call("request_missing_values", args, context=ctx)
        assert r.ui_action is None and "error" in json.loads(r.content), (args, ctx)


def test_skipped_fields_can_be_asked_again():
    r = call(
        "request_missing_values", {"field_ids": ["cp"]}, context=_ctx(cp=FillFieldStatus.SKIPPED)
    )
    assert r.ui_action is not None


def test_context_is_scoped_to_the_call():
    call("request_missing_values", {"field_ids": ["plate"]}, context=_ctx())
    assert current_context() is None


# --- privacy: nothing the agent receives can hold a value -----------------------------------

VALUE_NAMES = {"value", "values", "answer", "answers", "plaintext", "secret"}


def _models(t, seen):
    for arg in typing.get_args(t) or (t,):
        if isinstance(arg, type) and issubclass(arg, BaseModel) and arg not in seen:
            seen.add(arg)
            for f in arg.model_fields.values():
                _models(f.annotation, seen)
        elif typing.get_args(arg):
            _models(arg, seen)
    return seen


def test_agent_facing_models_have_no_value_fields():
    for root in (ChatRequest, MissingValueRequest, FillOverviewRequest):
        for model in _models(root, set()):
            assert not set(model.model_fields) & VALUE_NAMES, model.__name__
    assert FormFillRequest.model_fields.keys() >= {"answers"}  # the one place answers live


def test_stray_values_are_dropped_from_context():
    raw = {
        "fill": {
            "form": {"kind": "pdf", "ref": "f1"},
            "fields": [{"field_id": "nif", "status": "answered", "value": "12345678Z"}],
        },
        "answers": {"nif": "12345678Z"},
    }
    dumped = json.dumps(WorkspaceContext.model_validate(raw).model_dump(mode="json"))
    assert "12345678Z" not in dumped


def test_withheld_fields_are_never_asked_again():
    """#26: a vault field the user excluded from the fill stays empty; the agent can't re-ask it."""
    fields = [
        FormField(field_id="nif", label="NIF"),
        FormField(field_id="plate", label="Matrícula"),
    ]
    ctx = WorkspaceContext(
        fill=FillContext(
            form=FormRef(kind="pdf", ref="f1"),
            fields=[
                FillFieldState(
                    **fields[0].model_dump(), status="withheld", vault_key="identitat.nif"
                ),
                FillFieldState(**fields[1].model_dump(), status="unmapped"),
            ],
        )
    )
    assert [f.field_id for f in ctx.fill.pending()] == ["plate"]
    r = call("request_missing_values", {"field_ids": ["nif"]}, context=ctx)
    assert r.ui_action is None
