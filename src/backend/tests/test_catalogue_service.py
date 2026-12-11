"""Category tree, procedure detail and flow endpoints (#4, #7) on the bundled catalogue."""

import json

import pytest
from fastapi.testclient import TestClient

from app.agents.tools import call
from app.catalogue import service
from app.catalogue.ingest import BUNDLE_DIR, load_bundle
from app.catalogue.text import fold
from app.main import app

LATEST = json.loads((BUNDLE_DIR / "series_ca.json").read_text(encoding="utf-8"))["latest_edition"]


@pytest.fixture(scope="module", autouse=True)
def catalogue():
    assert load_bundle() > 2000


def test_category_tree_counts():
    tree = service.category_tree()
    assert len(tree) > 10
    names = [n.name for n in tree]
    assert "Universitats" in names and names == sorted(names, key=fold)
    for node in tree:
        assert node.path == [node.name] and node.count > 0
        for child in node.children:
            assert child.path == [node.name, child.name] and 0 < child.count <= node.count
    # A procedure in two subcategories of the same node counts once in that node.
    universitats = next(n for n in tree if n.name == "Universitats")
    assert universitats.count < sum(c.count for c in universitats.children)


def test_category_tree_skips_older_editions():
    older = next(iter(LATEST))  # an older edition of a yearly call
    procedure = service.get_procedure(older)
    path = procedure.categories[0]
    node = next(n for n in service.category_tree() if n.name == path[0])
    from app.catalogue.models import Procedure
    from app.db import CatalogueSession

    with CatalogueSession() as db:
        rows = db.query(Procedure.id, Procedure.categories, Procedure.latest_edition).all()
    with_older = {pid for pid, paths, _ in rows if any(p[0] == path[0] for p in paths)}
    latest_only = {pid for pid, paths, latest in rows
                   if any(p[0] == path[0] for p in paths) and (not latest or latest == pid)}
    assert older in with_older and older not in latest_only
    assert node.count == len(latest_only)


def test_get_procedure():
    p = service.get_procedure("8598")
    assert p.title.startswith("Beca general") and p.modalities and p.source_urls
    assert service.get_procedure("no-such-id") is None


def test_endpoints():
    with TestClient(app) as client:
        tree = client.get("/api/procedures/categories")
        assert tree.status_code == 200 and tree.json()[0]["children"]
        detail = client.get("/api/procedures/8598")
        assert detail.status_code == 200 and detail.json()["id"] == "8598"
        assert client.get("/api/procedures/no-such-id").status_code == 404
        flow = client.get("/api/procedures/8598/flow")
        assert flow.status_code == 200
        body = flow.json()
        assert body["source"] == "raw" and body["modality_id"] == "1"
        assert body["nodes"][0]["kind"] == "form" and body["nodes"][0]["next"] == ["1.2"]
        assert client.get("/api/procedures/8598/flow", params={"modality": "2"}).json()["modality_id"] == "2"
        assert client.get("/api/procedures/8598/flow", params={"modality": "9"}).status_code == 404
        assert client.get("/api/procedures/no-such-id/flow").status_code == 404


def test_every_procedure_has_a_flow():
    from app.catalogue import flows
    from app.catalogue.models import Procedure
    from app.db import CatalogueSession

    with CatalogueSession() as db:
        ids = [pid for (pid,) in db.query(Procedure.id)]
    for pid in ids:
        procedure = service.get_procedure(pid)
        for modality in procedure.modalities:
            flow = flows.raw_flow(procedure, modality.id)
            assert len(flow.nodes) == len(modality.steps)


def test_agent_tools():
    assert json.loads(call("get_procedure", {"procedure_id": "8598"}).content)["id"] == "8598"
    assert "error" in json.loads(call("get_procedure", {"procedure_id": "no-such-id"}).content)
    assert json.loads(call("get_flow", {"procedure_id": "8598"}).content)["nodes"]
    assert "error" in json.loads(call("get_flow", {"procedure_id": "no-such-id"}).content)
