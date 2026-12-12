"""Encrypted document store (#67)."""

import sqlite3

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from app.db import AppBase, AppSession, app_engine
from app.main import app
from app.vault import documents
from app.vault.migrate import migrate
from app.vault.models import AuditLog

PDF = b"%PDF-1.4\n1 0 obj << /Nom (Pau Exemple) /NIF (12345678Z) >> endobj\n%%EOF\n"


def unlocked_client() -> TestClient:
    client = TestClient(app)
    assert client.post("/api/vault/unlock", json={"password": "pw"}).status_code == 200
    return client


def upload(c: TestClient, data: bytes = PDF, mime: str = "application/pdf", **form):
    return c.post("/api/vault/documents", files={"file": ("DNI_Pau_Exemple.pdf", data, mime)}, data=form)


def test_upload_list_download_delete():
    with unlocked_client() as c:
        r = upload(c, kind="filled_form", title="Sol·licitud d'ajut · 2026", procedure_id="12345")
        assert r.status_code == 201, r.text
        doc = r.json()
        assert doc["kind"] == "filled_form" and doc["size"] == len(PDF) and doc["procedure_id"] == "12345"
        assert doc["download_name"] == "sollicitud_d_ajut_2026.pdf"

        assert [d["id"] for d in c.get("/api/vault/documents").json()] == [doc["id"]]
        r = c.get(f"/api/vault/documents/{doc['id']}/content")
        assert r.status_code == 200 and r.content == PDF
        assert r.headers["content-type"] == "application/pdf"
        assert "sollicitud_d_ajut_2026.pdf" in r.headers["content-disposition"]

        assert c.delete(f"/api/vault/documents/{doc['id']}").status_code == 204
        assert c.get("/api/vault/documents").json() == []
        assert c.get(f"/api/vault/documents/{doc['id']}/content").status_code == 404
    assert list(documents.files_dir().iterdir()) == []


def test_bytes_are_encrypted_and_filename_is_discarded():
    with unlocked_client() as c:
        doc = upload(c).json()
        assert "Pau" not in c.get("/api/vault/documents").text
    (path,) = documents.files_dir().iterdir()
    assert path.name.endswith(".bin") and "Pau" not in path.name
    blob = path.read_bytes()
    assert b"12345678Z" not in blob and b"%PDF" not in blob
    assert doc["title"] == "" and doc["download_name"] == path.name.replace(".bin", ".pdf")
    con = sqlite3.connect(str(app_engine.url.database))
    assert not any("Pau" in str(v) for row in con.execute("SELECT * FROM vault_documents") for v in row)


def test_download_is_audited():
    with unlocked_client() as c:
        doc = upload(c).json()
        c.get(f"/api/vault/documents/{doc['id']}/content", params={"purpose": "case:3"})
    with AppSession() as db:
        (row,) = db.scalars(select(AuditLog)).all()
    assert (row.document_id, row.entry_id, row.action, row.purpose) == (doc["id"], None, "download", "case:3")


def test_locked_vault_lists_but_refuses_bytes():
    with unlocked_client() as c:
        doc = upload(c).json()
        c.post("/api/vault/lock")
        assert len(c.get("/api/vault/documents").json()) == 1
        assert c.get(f"/api/vault/documents/{doc['id']}/content").status_code == 423
        assert upload(c).status_code == 423
        assert c.delete(f"/api/vault/documents/{doc['id']}").status_code == 423


def test_rejects_bad_uploads():
    with unlocked_client() as c:
        assert upload(c, b"hello", "text/plain").status_code == 422
        assert upload(c, b"").status_code == 422
        assert upload(c, title="DNI 12345678Z").status_code == 422  # a value in the title
        assert upload(c, kind="altres").status_code == 422
        big = b"x" * (documents.MAX_BYTES + 1)
        assert upload(c, big).status_code == 422
        assert c.get("/api/vault/documents").json() == []
    assert list(documents.files_dir().iterdir()) == []


def test_file_entry_holds_a_document():
    with unlocked_client() as c:
        doc = upload(c).json()
        key = {"namespace": "documents", "name": "Escaneig del DNI", "label": "Escaneig del DNI",
               "value_type": "file"}
        assert c.post("/api/vault/catalog", json=key).status_code == 201
        assert c.post("/api/vault/entries", json={"key": "documents.escaneig_dni", "value": "999"}).status_code == 422
        r = c.post("/api/vault/entries", json={"key": "documents.escaneig_dni", "value": str(doc["id"])})
        assert r.status_code == 201 and r.json()["value_type"] == "file"
        entry = r.json()
        assert c.patch(f"/api/vault/entries/{entry['id']}", json={"value": "abc"}).status_code == 422

        r = c.delete(f"/api/vault/documents/{doc['id']}")
        assert r.status_code == 409 and "documents.escaneig_dni" in r.json()["detail"]
        c.delete(f"/api/vault/entries/{entry['id']}")
        assert c.delete(f"/api/vault/documents/{doc['id']}").status_code == 204


def test_entry_provenance_points_at_a_document():
    with unlocked_client() as c:
        doc = upload(c).json()
        bad = c.post("/api/vault/entries", json={"key": "identitat.nif", "value": "12345678Z", "source": "document"})
        assert bad.status_code == 422  # source = document needs the id
        missing = c.post("/api/vault/entries", json={"key": "identitat.nif", "value": "12345678Z",
                                                     "source": "document", "source_document_id": 999})
        assert missing.status_code == 422
        r = c.post("/api/vault/entries", json={"key": "identitat.nif", "value": "12345678Z",
                                               "source": "document", "source_document_id": doc["id"]})
        assert r.status_code == 201 and r.json()["source_document_id"] == doc["id"]

        assert c.delete(f"/api/vault/documents/{doc['id']}").status_code == 204  # not a file value
        (meta,) = c.get("/api/vault/keys").json()
        assert meta["source"] == "document" and meta["source_document_id"] is None
        assert c.post(f"/api/vault/entries/{meta['id']}/reveal").json()["value"] == "12345678Z"


def test_migrates_a_database_from_before_documents(tmp_path):
    """Before #67: vault_audit.entry_id NOT NULL and no document_id; vault_entries without
    source_document_id."""
    engine = create_engine(f"sqlite:///{tmp_path / 'old.sqlite'}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE vault_entries (id INTEGER PRIMARY KEY, key VARCHAR NOT NULL)"))
        conn.execute(text("CREATE TABLE vault_audit (id INTEGER PRIMARY KEY, at DATETIME NOT NULL, "
                          "entry_id INTEGER NOT NULL, action VARCHAR NOT NULL, purpose TEXT NOT NULL)"))
        conn.execute(text("CREATE INDEX ix_vault_audit_entry_id ON vault_audit (entry_id)"))
        conn.execute(text("INSERT INTO vault_audit VALUES (1, '2026-01-01 00:00:00', 7, 'reveal', 'x')"))
        # #67 before #145: no content_mac.
        conn.execute(text("CREATE TABLE vault_documents (id INTEGER PRIMARY KEY, uuid VARCHAR, kind VARCHAR, "
                          "mime_type VARCHAR, size INTEGER, title TEXT, procedure_id VARCHAR, created_at DATETIME)"))
    AppBase.metadata.create_all(engine)  # as init_db: adds vault_documents, leaves the rest
    migrate(engine)
    migrate(engine)  # idempotent
    with Session(engine) as db:
        (row,) = db.scalars(select(AuditLog)).all()
        assert (row.entry_id, row.document_id, row.action) == (7, None, "reveal")
        db.add(AuditLog(at=row.at, document_id=1, action="download", purpose=""))
        db.commit()
        cols = {r[1] for r in db.execute(text("PRAGMA table_info(vault_entries)"))}
        doc_cols = {r[1] for r in db.execute(text("PRAGMA table_info(vault_documents)"))}
    assert "source_document_id" in cols and "content_mac" in doc_cols


DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def test_office_documents_and_inline_view():
    with unlocked_client() as c:
        # Browsers often send office files as octet-stream: the extension decides.
        r = c.post("/api/vault/documents", files={"file": ("carta.docx", b"PK\x03\x04fake", "application/octet-stream")},
                   data={"title": "Carta"})
        assert r.status_code == 201, r.text
        doc = r.json()
        assert doc["mime_type"] == DOCX and doc["download_name"] == "carta.docx"
        r = c.get(f"/api/vault/documents/{doc['id']}/view/carta.docx")
        assert r.status_code == 200 and r.content == b"PK\x03\x04fake"
        assert r.headers["content-type"] == DOCX and r.headers["content-disposition"].startswith("inline")
        assert c.post("/api/vault/documents", files={"file": ("x.exe", b"MZ", "application/octet-stream")}).status_code == 422
    with AppSession() as db:
        assert [a.action for a in db.scalars(select(AuditLog))] == ["view"]


# --- versions and duplicates (#145) -------------------------------------------------------------


def test_identical_bytes_are_stored_once():
    with unlocked_client() as c:
        first = upload(c, kind="filled_form", title="Sol·licitud de beca", procedure_id="p1").json()
        r = upload(c, kind="filled_form", title="Sol·licitud de beca", procedure_id="p1")
        assert r.status_code == 409 and r.json()["document"]["id"] == first["id"]
        assert upload(c, title="Una altra cosa").status_code == 409  # same bytes, whatever the title
        assert len(c.get("/api/vault/documents").json()) == 1
    assert len(list(documents.files_dir().iterdir())) == 1


def test_fingerprint_is_keyed():
    with unlocked_client() as c:
        upload(c)
    with AppSession() as db:
        (row,) = db.scalars(select(documents.VaultDocument)).all()
    import hashlib

    assert row.content_mac and row.content_mac != hashlib.sha256(PDF).hexdigest()


def test_versions_of_one_form():
    form = {"kind": "filled_form", "title": "Sol·licitud de beca", "procedure_id": "p1"}
    with unlocked_client() as c:
        v1 = upload(c, PDF, **form).json()
        v2 = upload(c, PDF + b"v2", **form).json()
        other_procedure = upload(c, PDF + b"x", **{**form, "procedure_id": "p2"}).json()
        untitled = [upload(c, PDF + bytes([i]), kind="filled_form").json() for i in range(2)]
        assert (v1["version"], v1["versions"]) == (1, 1)
        assert (v2["version"], v2["versions"]) == (2, 2)
        listed = {d["id"]: (d["version"], d["versions"]) for d in c.get("/api/vault/documents").json()}
        assert listed[v1["id"]] == (1, 2) and listed[v2["id"]] == (2, 2)
        assert listed[other_procedure["id"]] == (1, 1)
        assert all(listed[u["id"]] == (1, 1) for u in untitled)  # no title: never grouped

        c.delete(f"/api/vault/documents/{v1['id']}")
        assert c.get(f"/api/vault/documents/{v2['id']}").json()["version"] == 1  # renumbered


def test_a_new_value_can_record_the_document_it_was_read_from():
    """#155: replacing a value with one read from a stored document moves its provenance."""
    with unlocked_client() as c:
        doc = upload(c).json()
        entry = c.post("/api/vault/entries", json={"key": "identitat.nif", "value": "12345678Z"}).json()
        patch = f"/api/vault/entries/{entry['id']}"
        assert c.patch(patch, json={"value": "87654321X", "source": "document"}).status_code == 422
        assert c.patch(patch, json={"source": "document", "source_document_id": doc["id"]}).status_code == 422
        assert c.patch(patch, json={"value": "87654321X", "source": "document",
                                    "source_document_id": 999}).status_code == 422
        r = c.patch(patch, json={"value": "87654321X", "source": "document", "source_document_id": doc["id"]})
        assert r.status_code == 200, r.text
        assert (r.json()["source"], r.json()["source_document_id"]) == ("document", doc["id"])
        # Without a source the provenance stays.
        r = c.patch(patch, json={"value": "11111111H"})
        assert (r.json()["source"], r.json()["source_document_id"]) == ("document", doc["id"])


def test_a_document_can_be_marked_as_read_into_the_vault():
    """#155: the list shows which documents' data was already read."""
    with unlocked_client() as c:
        doc = upload(c).json()
        assert doc["data_read_at"] is None
        r = c.post(f"/api/vault/documents/{doc['id']}/data-read")
        assert r.status_code == 200 and r.json()["data_read_at"] is not None
        (listed,) = c.get("/api/vault/documents").json()
        assert listed["data_read_at"] == r.json()["data_read_at"]
        assert c.post("/api/vault/documents/999/data-read").status_code == 404
