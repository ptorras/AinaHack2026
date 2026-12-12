from fastapi.testclient import TestClient

from app.agents.redaction import redact
from app.main import app


def test_health():
    with TestClient(app) as client:
        assert client.get("/api/health").json() == {"status": "ok"}


def test_unimplemented_endpoints_return_501():
    with TestClient(app) as client:
        assert client.get("/api/cases").status_code == 501  # cases service (#15)


def test_taxonomy_is_served_without_values():
    with TestClient(app) as client:
        keys = client.get("/api/vault/taxonomy").json()
    assert any(k["key"] == "identitat.nif" for k in keys)


def test_redaction():
    text, changed = redact("El meu DNI és 12345678Z i el mail a@b.cat")
    assert changed and "12345678Z" not in text and "a@b.cat" not in text
