"""In-memory unlock state (D9). The derived key lives only in process memory and is dropped on
lock, on idle timeout, and on shutdown. Single local user, so one global session is enough."""

import threading
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.config import get_settings
from app.db import AppSession
from app.vault import crypto
from app.vault.models import VaultMeta

_VERIFIER_AD = b"vault-verifier"

_lock = threading.Lock()
_key: bytes | None = None
_deadline: datetime | None = None
_epoch = 0  # bumped whenever the key is dropped or set; consent grants are bound to it


class VaultLocked(Exception):
    pass


def _now() -> datetime:
    return datetime.now(UTC)


def _idle() -> timedelta:
    return timedelta(minutes=get_settings().vault_idle_lock_minutes)


def _expire_if_idle() -> None:
    """Caller holds _lock."""
    global _key, _deadline, _epoch
    if _deadline is not None and _now() >= _deadline:
        _key, _deadline, _epoch = None, None, _epoch + 1


def unlock(password: str) -> datetime:
    """First call initialises the vault (creates VaultMeta). Returns the auto-lock deadline.
    Raises ValueError on a wrong password."""
    global _key, _deadline, _epoch
    if not password:
        raise ValueError("Empty password")
    with AppSession() as db:
        meta = db.scalars(select(VaultMeta)).first()
        if meta is None:
            salt, params = crypto.new_salt(), crypto.DEFAULT_KDF
            key = crypto.derive_key(password, salt, params)
            db.add(VaultMeta(
                kdf_salt=salt,
                kdf_params=params.to_json(),
                verifier=crypto.encrypt(key, crypto.VERIFIER_PLAINTEXT, _VERIFIER_AD),
            ))
            db.commit()
        else:
            key = crypto.derive_key(password, meta.kdf_salt, crypto.KdfParams.from_json(meta.kdf_params))
            try:
                ok = crypto.decrypt(key, meta.verifier, _VERIFIER_AD) == crypto.VERIFIER_PLAINTEXT
            except crypto.DecryptionError:
                ok = False
            if not ok:
                raise ValueError("Wrong password")
    with _lock:
        _key, _deadline, _epoch = key, _now() + _idle(), _epoch + 1
        return _deadline


def lock() -> None:
    global _key, _deadline, _epoch
    with _lock:
        _key, _deadline, _epoch = None, None, _epoch + 1


def current_key() -> bytes:
    """Return the key and refresh the idle timer. Raises VaultLocked."""
    global _deadline
    with _lock:
        _expire_if_idle()
        if _key is None:
            raise VaultLocked()
        _deadline = _now() + _idle()
        return _key


def epoch() -> int:
    """Identifies the current unlock session. Changes on unlock, lock and idle expiry, so
    anything bound to an epoch (consent grants) dies with the session that created it."""
    with _lock:
        _expire_if_idle()
        return _epoch


def is_initialised() -> bool:
    with AppSession() as db:
        return db.scalars(select(VaultMeta.id)).first() is not None


def status() -> tuple[bool, bool, datetime | None]:
    """(initialised, unlocked, auto_lock_at)"""
    with _lock:
        _expire_if_idle()
        unlocked, deadline = _key is not None, _deadline
    return is_initialised(), unlocked, deadline
