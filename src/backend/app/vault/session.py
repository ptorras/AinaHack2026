"""In-memory unlock state (D9). The derived key lives only in process memory and is dropped on
lock, on idle timeout, and on shutdown. Single local user, so one global session is enough."""

from datetime import datetime


class VaultLocked(Exception):
    pass


def unlock(password: str) -> datetime:
    """First call initialises the vault (creates VaultMeta). Returns the auto-lock deadline.
    Raises ValueError on a wrong password."""
    raise NotImplementedError


def lock() -> None:
    raise NotImplementedError


def current_key() -> bytes:
    """Return the key and refresh the idle timer. Raises VaultLocked."""
    raise NotImplementedError


def status() -> tuple[bool, bool, datetime | None]:
    """(initialised, unlocked, auto_lock_at)"""
    raise NotImplementedError
