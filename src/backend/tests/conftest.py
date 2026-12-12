"""Point the app at a throwaway data dir before anything imports app.db (engines are created at
import time), and give each test a clean, locked vault."""

import os
import tempfile

os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="aina-test-")
os.environ["EMBEDDING_MODEL"] = ""  # no API calls; dense search is tested with a fake
os.environ["RERANK_MODEL"] = ""
os.environ["LLM_CACHE"] = "false"  # tests that need it switch it on

import pytest
from sqlalchemy import delete

from app.db import AppSession, init_db
from app.vault import consent, key_search
from app.vault import session as vault_session
from app.vault.catalog import seed
from app.vault.documents import files_dir
from app.vault.models import (
    AuditLog,
    VaultDocument,
    VaultEntry,
    VaultKey,
    VaultKeyAlias,
    VaultKeyVector,
    VaultMeta,
)


@pytest.fixture(autouse=True)
def clean_vault():
    init_db()
    vault_session.lock()
    consent.clear()
    with AppSession() as db:
        for model in (VaultEntry, VaultDocument, VaultKeyAlias, VaultKeyVector, VaultKey, VaultMeta, AuditLog):
            db.execute(delete(model))
        db.commit()
    for f in files_dir().iterdir():
        f.unlink()
    seed()
    key_search.reset()
    yield
    vault_session.lock()
