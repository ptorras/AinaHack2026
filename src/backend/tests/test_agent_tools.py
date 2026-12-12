import ast
import inspect
import json
import textwrap

import pytest
from jsonschema import Draft202012Validator

from app.agents import tools
from app.agents.tools import REGISTRY, call, schemas
from app.schemas import UIActionType

DATA_TOOLS = {
    "search_procedures",
    "get_procedure",
    "get_flow",
    "list_vault_keys",
    "propose_fill_plan",
}
# Value functions of vault.service, plus vault modules that touch plaintext or keys.
VAULT_VALUE_FNS = {"create", "update", "delete", "reveal", "resolve_values"}
VAULT_PRIVATE_MODULES = {"app.vault.crypto", "app.vault.session", "app.vault.consent"}


def test_registry_contents():
    assert DATA_TOOLS <= REGISTRY.keys()
    assert "request_missing_values" in REGISTRY
    ui_types = [t.ui_action for t in REGISTRY.values() if t.is_ui_action]
    assert sorted(ui_types) == sorted(UIActionType), "exactly one UI tool per UIActionType"
    for name, t in REGISTRY.items():
        if t.is_ui_action and name != "request_missing_values":
            assert name.startswith("ui_")


@pytest.mark.parametrize("name", sorted(REGISTRY))
def test_schema_is_valid_openai_function(name):
    s = REGISTRY[name].schema()
    assert s["type"] == "function"
    fn = s["function"]
    assert fn["name"] == name and fn["description"]
    params = fn["parameters"]
    Draft202012Validator.check_schema(params)
    assert params["type"] == "object"
    assert set(params["required"]) <= params["properties"].keys()
    # Every declared property is accepted by the handler, and required ones have no default.
    # The handler may take more, with a default, filled by the server (find_procedure's `message`).
    sig = inspect.signature(REGISTRY[name].handler).parameters
    assert params["properties"].keys() <= sig.keys()
    for p in sig.keys() - params["properties"].keys():
        assert sig[p].default is not inspect.Parameter.empty
    for p in params["required"]:
        assert sig[p].default is inspect.Parameter.empty
    json.dumps(s)


def test_schemas_list_is_serialisable():
    assert len(schemas()) == len(REGISTRY)
    json.dumps(schemas())


@pytest.mark.parametrize("name", sorted(REGISTRY))
def test_handlers_never_touch_vault_values(name):
    src = textwrap.dedent(inspect.getsource(REGISTRY[name].handler))
    tree = ast.parse(src)
    imports_vault = False
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            assert node.module not in VAULT_PRIVATE_MODULES, node.module
            assert not {f"{node.module}.{a.name}" for a in node.names} & VAULT_PRIVATE_MODULES
            if node.module.startswith("app.vault"):
                imports_vault = True
                assert not {a.name for a in node.names} & VAULT_VALUE_FNS
        if isinstance(node, ast.Import):
            for a in node.names:
                assert a.name not in VAULT_PRIVATE_MODULES, a.name
    if imports_vault:
        attrs = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        assert not attrs & VAULT_VALUE_FNS, f"{name} uses {attrs & VAULT_VALUE_FNS}"


def test_module_does_not_import_vault_values():
    names = set(vars(tools))
    assert not names & VAULT_VALUE_FNS


def test_ui_tool_returns_action():
    r = call("ui_select_procedure", '{"procedure_id": "p1"}')
    assert r.ui_action is not None
    assert r.ui_action.type == UIActionType.SELECT_PROCEDURE
    assert r.ui_action.payload == {"procedure_id": "p1"}
    assert json.loads(r.content)["ok"] is True


def test_ui_open_fill_validates_form_ref():
    ok = call("ui_open_fill", {"form_ref": {"kind": "pdf", "ref": "f1"}, "step_id": "s1"})
    assert ok.ui_action.payload == {"form_ref": {"kind": "pdf", "ref": "f1"}, "step_id": "s1"}
    bad = call("ui_open_fill", {"form_ref": {"kind": "exe", "ref": "f1"}})
    assert bad.ui_action is None and "error" in json.loads(bad.content)


def test_set_step_status_rejects_unknown_status():
    r = call("ui_set_step_status", {"step_id": "s1", "status": "finished"})
    assert r.ui_action is None and "error" in json.loads(r.content)


def test_call_errors_do_not_raise():
    for name, args in [
        ("nope", "{}"),
        ("get_procedure", "not json"),
        ("get_procedure", "[1]"),
        ("get_procedure", {"wrong": 1}),
        ("get_procedure", {"procedure_id": "x"}),  # catalogue still a stub
        ("request_missing_values", {"field_ids": []}),
    ]:
        r = call(name, args)
        assert "error" in json.loads(r.content), (name, args)
        assert r.ui_action is None


def test_data_tool_serialises_models(monkeypatch):
    from app.catalogue import service
    from app.schemas import ProcedureSummary

    monkeypatch.setattr(
        service, "search_procedures", lambda q, f, n: [ProcedureSummary(id="1", title="Beca")]
    )
    r = call("search_procedures", {"query": "beca"})
    assert json.loads(r.content)[0] == {
        "term_status": "no_term",
        "in_term": True,
        "id": "1",
        "title": "Beca",
        "summary": "",
        "categories": [],
        "profiles": [],
        "online": False,
        "organism": "",
    }
