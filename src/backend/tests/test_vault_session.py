from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.vault import session


def test_first_unlock_initialises_then_checks_password():
    assert session.status() == (False, False, None)
    session.unlock("secret")
    initialised, unlocked, deadline = session.status()
    assert initialised and unlocked and deadline is not None
    session.lock()
    with pytest.raises(ValueError):
        session.unlock("wrong")
    assert session.status()[:2] == (True, False)
    session.unlock("secret")
    assert session.current_key()


def test_locked_vault_has_no_key():
    session.unlock("secret")
    session.lock()
    with pytest.raises(session.VaultLocked):
        session.current_key()


def test_idle_timeout_drops_key_and_activity_extends_it(monkeypatch):
    start = session._now()
    clock = {"now": start}
    monkeypatch.setattr(session, "_now", lambda: clock["now"])
    deadline = session.unlock("secret")
    idle = deadline - start

    clock["now"] = start + idle - timedelta(seconds=1)
    session.current_key()  # activity refreshes the deadline
    assert session.status()[2] == clock["now"] + idle

    clock["now"] += idle
    assert session.status()[1] is False
    with pytest.raises(session.VaultLocked):
        session.current_key()


def test_http_flow():
    with TestClient(app) as client:
        assert client.get("/api/vault/status").json() == {
            "initialised": False, "unlocked": False, "expires_at": None,
        }
        assert client.post("/api/vault/unlock", json={"password": "secret"}).json()["unlocked"]
        assert client.post("/api/vault/lock").status_code == 204
        assert client.post("/api/vault/unlock", json={"password": "nope"}).status_code == 401
        status = client.get("/api/vault/status").json()
        assert status["initialised"] and not status["unlocked"]
