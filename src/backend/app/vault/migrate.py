"""Bring an existing app.sqlite up to the current vault tables. `create_all` adds new tables but
never changes existing ones, so columns added later are added here. Idempotent; runs at startup
after `create_all` (db.init_db)."""

from sqlalchemy import Engine, text

from app.vault.models import AuditLog


def _columns(conn, table: str) -> dict[str, tuple]:
    """name → PRAGMA table_info row (cid, name, type, notnull, default, pk)."""
    return {r[1]: tuple(r) for r in conn.execute(text(f"PRAGMA table_info({table})"))}


def _add_entry_source_document(conn) -> None:
    """#67: vault_entries.source_document_id."""
    if "source_document_id" not in _columns(conn, "vault_entries"):
        conn.execute(text("ALTER TABLE vault_entries ADD COLUMN source_document_id "
                          "INTEGER REFERENCES vault_documents(id)"))


def _audit_for_documents(conn) -> None:
    """#67: vault_audit.entry_id becomes nullable and document_id appears. SQLite cannot relax
    NOT NULL in place, so the table is rebuilt and its rows copied."""
    cols = _columns(conn, "vault_audit")
    if "document_id" in cols and not cols["entry_id"][3]:
        return
    conn.execute(text("ALTER TABLE vault_audit RENAME TO vault_audit_old"))
    for (name,) in conn.execute(text(
            "SELECT name FROM sqlite_master WHERE type = 'index' AND tbl_name = 'vault_audit_old' "
            "AND sql IS NOT NULL")).all():
        conn.execute(text(f'DROP INDEX "{name}"'))  # the new table reuses the index names
    AuditLog.__table__.create(conn)
    conn.execute(text("INSERT INTO vault_audit (id, at, entry_id, action, purpose) "
                      "SELECT id, at, entry_id, action, purpose FROM vault_audit_old"))
    conn.execute(text("DROP TABLE vault_audit_old"))


def _add_document_content_mac(conn) -> None:
    """#145: vault_documents.content_mac."""
    if "content_mac" not in _columns(conn, "vault_documents"):
        conn.execute(text("ALTER TABLE vault_documents ADD COLUMN content_mac VARCHAR"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_vault_documents_content_mac "
                          "ON vault_documents (content_mac)"))


def _add_document_data_read_at(conn) -> None:
    """#155: vault_documents.data_read_at."""
    if "data_read_at" not in _columns(conn, "vault_documents"):
        conn.execute(text("ALTER TABLE vault_documents ADD COLUMN data_read_at DATETIME"))


def migrate(engine: Engine) -> None:
    with engine.begin() as conn:
        _add_entry_source_document(conn)
        _add_document_content_mac(conn)
        _add_document_data_read_at(conn)
        _audit_for_documents(conn)
