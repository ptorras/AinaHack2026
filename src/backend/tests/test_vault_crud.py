from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db import AppSession
from app.main import app
from app.vault.models import AuditLog, VaultEntry

SECRET = "12345678Z"


def unlocked_client() -> TestClient:
    client = TestClient(app)
    assert client.post("/api/vault/unlock", json={"password": "pw"}).status_code == 200
    return client


def test_crud_flow():
    with unlocked_client() as c:
        r = c.post("/api/vault/entries", json={"key": "identitat.nif", "value": SECRET, "expires_at": "2030-01-01"})
        assert r.status_code == 201
        entry = r.json()
        assert entry["label"] == "DNI/NIF o NIE" and entry["description"]  # the key's
        assert entry["source"] == "manual" and entry["has_value"]

        assert c.post(f"/api/vault/entries/{entry['id']}/reveal").json()["value"] == SECRET

        r = c.patch(f"/api/vault/entries/{entry['id']}", json={"value": "00000000T"})
        assert r.json()["expires_at"] == "2030-01-01"  # absent fields are kept
        r = c.patch(f"/api/vault/entries/{entry['id']}", json={"expires_at": None})
        assert r.json()["expires_at"] is None  # explicit null clears
        assert c.post(f"/api/vault/entries/{entry['id']}/reveal").json()["value"] == "00000000T"

        assert c.delete(f"/api/vault/entries/{entry['id']}").status_code == 204
        assert c.get("/api/vault/keys").json() == []
        assert c.delete(f"/api/vault/entries/{entry['id']}").status_code == 404


def test_key_listing_never_contains_values_and_storage_is_encrypted():
    with unlocked_client() as c:
        c.post("/api/vault/entries", json={"key": "identitat.nif", "value": SECRET})
        c.post("/api/vault/entries", json={"key": "contacte.correu_electronic", "value": "a@b.c"})
        body = c.get("/api/vault/keys").text
        assert SECRET not in body and "a@b.c" not in body
        assert all("value" not in k and "subject" not in k for k in c.get("/api/vault/keys").json())
    with AppSession() as db:
        for row in db.scalars(select(VaultEntry)):
            assert SECRET.encode() not in row.value_ciphertext


def test_duplicate_key_conflicts():
    with unlocked_client() as c:
        assert c.post("/api/vault/entries", json={"key": "contacte.correu_electronic", "value": "a"}).status_code == 201
        assert c.post("/api/vault/entries", json={"key": "contacte.correu_electronic", "value": "b"}).status_code == 409


def test_locked_vault_lists_metadata_but_refuses_values():
    with unlocked_client() as c:
        entry = c.post("/api/vault/entries", json={"key": "contacte.correu_electronic", "value": "a@b.c"}).json()
        c.post("/api/vault/lock")
        assert len(c.get("/api/vault/keys").json()) == 1
        assert c.post(f"/api/vault/entries/{entry['id']}/reveal").status_code == 423
        assert c.post("/api/vault/entries", json={"key": "contacte.telefon", "value": "1"}).status_code == 423
        assert c.patch(f"/api/vault/entries/{entry['id']}", json={"value": "x"}).status_code == 423
        assert c.delete(f"/api/vault/entries/{entry['id']}").status_code == 423


def test_reveal_is_audited_without_the_value():
    with unlocked_client() as c:
        entry = c.post("/api/vault/entries", json={"key": "identitat.nif", "value": SECRET}).json()
        c.post(f"/api/vault/entries/{entry['id']}/reveal")
    with AppSession() as db:
        rows = db.scalars(select(AuditLog)).all()
    assert [(r.entry_id, r.action) for r in rows] == [(entry["id"], "reveal")]
    assert all(SECRET not in r.purpose for r in rows)


def test_invalid_key_or_source_is_rejected():
    with unlocked_client() as c:
        for key in ("identity.nif", "Identitat.NIF", "identitat", "identitat.número", "desconegut.nif", "a." + "b" * 70):
            r = c.post("/api/vault/entries", json={"key": key, "value": "x"})
            assert r.status_code == 422, key
        r = c.post("/api/vault/entries", json={"key": "identitat.nif", "value": "x", "source": "doc:3"})
        assert r.status_code == 422
        r = c.post("/api/vault/entries", json={"key": "vehicle.matricula", "value": "x", "source": "form"})
        assert r.status_code == 422 and "no està definida" in r.json()["detail"]  # define it first
        define = {"namespace": "vehicle", "name": "Matrícula", "label": "Matrícula del vehicle"}
        r = c.post("/api/vault/entries", json={"key": "vehicle.matricula", "value": "x", "source": "form",
                                               "define": define})
        assert r.status_code == 201 and r.json()["source"] == "form"  # non-seed keys, defined inline
