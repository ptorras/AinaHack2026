"""Vault key catalogue (#84): seeding, definitions, collisions, the metadata lint, edits and merges."""

from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.db import AppSession
from app.main import app
from app.schemas import VaultKeyCreate, VaultKeyPatch
from app.vault import catalog
from app.vault.models import VaultEntry, VaultKey
from app.vault.seed_keys import BY_KEY, SEED_KEYS

MATRICULA = {"namespace": "vehicle", "name": "Matrícula", "label": "Matrícula del vehicle",
             "description": "Matrícula del vehicle de la persona.", "aliases": ["matrícula del vehículo"]}


def client(unlock: bool = True) -> TestClient:
    c = TestClient(app)
    if unlock:
        assert c.post("/api/vault/unlock", json={"password": "pw"}).status_code == 200
    return c


def entry_value(c: TestClient, key: str) -> str | None:
    meta = next((k for k in c.get("/api/vault/keys").json() if k["key"] == key), None)
    return None if meta is None else c.post(f"/api/vault/entries/{meta['id']}/reveal").json()["value"]


# --- seeding ---------------------------------------------------------------------------------


def test_seed_keys_are_loaded_with_aliases():
    keys = {d.key: d for d in catalog.catalog()}
    assert set(BY_KEY) <= set(keys)
    nif = keys["identitat.nif"]
    assert nif.origin == "seed" and not nif.has_entry and nif.label == "DNI/NIF o NIE"
    assert {"dni", "nie", "documento de identidad"} <= set(nif.aliases)
    assert catalog.by_alias("Fecha de nacimiento") == ["identitat.data_naixement"]
    assert catalog.by_alias("C.P.") == ["adreca.codi_postal"]


def test_seed_is_idempotent_and_keeps_user_edits():
    catalog.edit("identitat.nom", VaultKeyPatch(label="Nom de pila"))
    catalog.seed()
    catalog.seed()
    keys = {d.key: d for d in catalog.catalog()}
    assert len(keys) == len(SEED_KEYS)
    assert keys["identitat.nom"].label == "Nom de pila"  # user text survives the upsert
    assert keys["identitat.primer_cognom"].label == "Primer cognom"


def test_seed_updates_unedited_rows_and_drops_stale_seed_aliases():
    with AppSession() as db:
        db.get(VaultKey, "identitat.sexe").label = "Vell"
        db.commit()
    catalog.define(VaultKeyCreate(namespace="altres", name="prova", label="Prova"))
    from app.vault.models import VaultKeyAlias

    with AppSession() as db:
        db.add(VaultKeyAlias(key="identitat.sexe", text="obsolet", norm="obsolet", origin="seed"))
        db.commit()
    catalog.seed()
    sexe = catalog.get("identitat.sexe")
    assert sexe.label == "Sexe" and "obsolet" not in sexe.aliases
    assert catalog.get("altres.prova").origin == "user"  # non-seed keys are untouched


def test_orphan_entries_and_old_description_column_are_migrated():
    with client() as c:
        c.post("/api/vault/entries", json={"key": "vehicle.matricula", "value": "1234ABC", "define": MATRICULA})
    with AppSession() as db:  # simulate a pre-#84 database: entry without definition, old column
        db.execute(text("DELETE FROM vault_key_aliases WHERE key = 'vehicle.matricula'"))
        db.execute(text("DELETE FROM vault_keys WHERE key = 'vehicle.matricula'"))
        db.execute(text("ALTER TABLE vault_entries ADD COLUMN description TEXT NOT NULL DEFAULT ''"))
        db.commit()
    catalog.seed()
    with AppSession() as db:
        cols = {r[1] for r in db.execute(text("PRAGMA table_info(vault_entries)"))}
    assert "description" not in cols
    orphan = catalog.get("vehicle.matricula")
    assert orphan.origin == "user" and orphan.label == "Matricula" and orphan.has_entry


# --- definitions -------------------------------------------------------------------------------


def test_define_transliterates_and_lists_the_key():
    with client(unlock=False) as c:  # metadata: works while locked
        r = c.post("/api/vault/catalog", json=MATRICULA)
        assert r.status_code == 201
        assert r.json()["key"] == "vehicle.matricula" and r.json()["origin"] == "user"
        listed = {d["key"]: d for d in c.get("/api/vault/catalog").json()}
        assert set(listed["vehicle.matricula"]["aliases"]) == {"Matrícula del vehicle", "matrícula del vehículo"}
        r = c.post("/api/vault/catalog", json={**MATRICULA, "name": "número d'afiliació", "namespace": "altres"})
        assert r.json()["key"] == "altres.numero_afiliacio"


def test_collision_returns_candidates():
    with client(unlock=False) as c:
        c.post("/api/vault/catalog", json=MATRICULA)
        r = c.post("/api/vault/catalog", json={**MATRICULA, "name": "matricula", "label": "Una altra"})
        assert r.status_code == 409 and r.json()["candidates"] == ["vehicle.matricula"]
        r = c.post("/api/vault/catalog", json={"namespace": "identitat", "name": "NIF", "label": "NIF"})
        assert r.status_code == 409 and r.json()["candidates"] == ["identitat.nif"]


def test_values_in_metadata_are_refused():
    with client(unlock=False) as c:
        for field, text_ in (("description", "El meu DNI, 12345678Z"), ("label", "Telèfon 600 000 000")):
            r = c.post("/api/vault/catalog", json={**MATRICULA, field: text_})
            assert r.status_code == 422 and "sembla contenir una dada" in r.json()["detail"]
        r = c.post("/api/vault/catalog", json={**MATRICULA, "aliases": ["matrícula 1234BCD"]})
        assert r.status_code == 422
        r = c.patch("/api/vault/catalog/identitat.nom", json={"description": "marta@example.com"})
        assert r.status_code == 422
        assert c.get("/api/vault/catalog/vehicle.matricula").status_code == 404  # nothing saved


def test_invalid_definitions():
    with client(unlock=False) as c:
        for bad in ({**MATRICULA, "namespace": "cotxe"}, {**MATRICULA, "name": "de la"},
                    {**MATRICULA, "value_type": "file"}, {**MATRICULA, "label": ""}):
            assert c.post("/api/vault/catalog", json=bad).status_code == 422, bad


# --- entries need a defined key ----------------------------------------------------------------


def test_entries_use_the_key_definition():
    with client() as c:
        r = c.post("/api/vault/entries", json={"key": "identitat.data_naixement", "value": "x",
                                               "value_type": "string"})
        assert r.status_code == 422 and "és de tipus date" in r.json()["detail"]
        r = c.post("/api/vault/entries", json={"key": "identitat.data_naixement", "value": "1985-03-21"})
        assert r.status_code == 201 and r.json()["value_type"] == "date"
        r = c.post("/api/vault/entries", json={"key": "vehicle.bastidor", "value": "x",
                                               "define": MATRICULA})
        assert r.status_code == 422  # the define block is for another key
        assert catalog.get("identitat.data_naixement").has_entry


# --- edits -------------------------------------------------------------------------------------


def test_edit_label_and_type():
    with client() as c:
        c.post("/api/vault/catalog", json=MATRICULA)
        r = c.patch("/api/vault/catalog/vehicle.matricula", json={"label": "Matrícula", "value_type": "number"})
        assert r.status_code == 200 and r.json()["label"] == "Matrícula" and r.json()["value_type"] == "number"
        c.patch("/api/vault/catalog/vehicle.matricula", json={"value_type": "string"})
        c.post("/api/vault/entries", json={"key": "vehicle.matricula", "value": "1234ABC"})
        r = c.patch("/api/vault/catalog/vehicle.matricula", json={"value_type": "date"})
        assert r.status_code == 409  # the type is fixed once there is a value
        assert c.patch("/api/vault/catalog/no.existeix", json={"label": "x"}).status_code == 404


# --- merges ------------------------------------------------------------------------------------


def test_merge_moves_the_entry_and_follows_aliases():
    mobil = {"namespace": "contacte", "name": "telefon mobil", "label": "Telèfon mòbil",
             "aliases": ["número de mòbil"]}
    with client() as c:
        c.post("/api/vault/entries", json={"key": "contacte.telefon_mobil", "value": "600000000", "define": mobil})
        r = c.post("/api/vault/catalog/contacte.telefon_mobil/merge", json={"into": "contacte.telefon"})
        assert r.status_code == 200 and r.json()["key"] == "contacte.telefon" and r.json()["has_entry"]
        assert entry_value(c, "contacte.telefon") == "600000000"  # re-encrypted under the new key
        assert entry_value(c, "contacte.telefon_mobil") is None
        # Its aliases and id follow ("Telèfon mòbil" was already a seed alias of the target).
        assert {"número de mòbil", "contacte.telefon_mobil"} <= set(r.json()["aliases"])
        assert catalog.resolve("contacte.telefon_mobil") == "contacte.telefon"
        assert "contacte.telefon_mobil" not in {d["key"] for d in c.get("/api/vault/catalog").json()}
        merged = {d["key"]: d for d in c.get("/api/vault/catalog", params={"include_merged": True}).json()}
        assert merged["contacte.telefon_mobil"]["merged_into"] == "contacte.telefon"
        # Writes addressed to the old id land on the surviving key.
        r = c.post("/api/vault/entries", json={"key": "contacte.telefon_mobil", "value": "x"})
        assert r.status_code == 409 and "contacte.telefon" in r.json()["detail"]


def test_merge_with_two_values_needs_a_choice():
    fix = {"namespace": "contacte", "name": "telefon fix", "label": "Telèfon fix"}
    with client() as c:
        c.post("/api/vault/entries", json={"key": "contacte.telefon", "value": "600000000"})
        c.post("/api/vault/entries", json={"key": "contacte.telefon_fix", "value": "930000000", "define": fix})
        r = c.post("/api/vault/catalog/contacte.telefon_fix/merge", json={"into": "contacte.telefon"})
        assert r.status_code == 409 and "keep" in r.json()["detail"]
        r = c.post("/api/vault/catalog/contacte.telefon_fix/merge", json={"into": "contacte.telefon", "keep": "source"})
        assert r.status_code == 200
        assert entry_value(c, "contacte.telefon") == "930000000"
    with AppSession() as db:
        assert db.scalars(select(VaultEntry.key)).all() == ["contacte.telefon"]


def test_merge_keep_target_and_chains():
    a = {"namespace": "altres", "name": "alfa", "label": "Alfa"}
    b = {"namespace": "altres", "name": "beta", "label": "Beta"}
    with client() as c:
        c.post("/api/vault/entries", json={"key": "altres.alfa", "value": "va", "define": a})
        c.post("/api/vault/entries", json={"key": "altres.beta", "value": "vb", "define": b})
        assert c.post("/api/vault/catalog/altres.alfa/merge", json={"into": "altres.beta", "keep": "target"}).status_code == 200
        assert entry_value(c, "altres.beta") == "vb"
        c.post("/api/vault/catalog", json={"namespace": "altres", "name": "gamma", "label": "Gamma"})
        c.post("/api/vault/catalog/altres.beta/merge", json={"into": "altres.gamma"})
        assert catalog.resolve("altres.alfa") == "altres.gamma"  # earlier merges follow
        assert c.post("/api/vault/catalog/altres.gamma/merge", json={"into": "altres.alfa"}).status_code == 409  # itself
        assert c.post("/api/vault/catalog/altres.gamma/merge", json={"into": "identitat.data_naixement"}).status_code == 409


def test_moving_a_value_needs_an_unlocked_vault():
    with client() as c:
        c.post("/api/vault/entries", json={"key": "altres.alfa", "value": "va",
                                           "define": {"namespace": "altres", "name": "alfa", "label": "Alfa"}})
        c.post("/api/vault/lock")
        r = c.post("/api/vault/catalog/altres.alfa/merge", json={"into": "identitat.nom"})
        assert r.status_code == 423
        assert catalog.resolve("altres.alfa") == "altres.alfa"  # nothing changed


def test_taxonomy_alias_still_served():
    with client(unlock=False) as c:
        tax = {t["key"]: t for t in c.get("/api/vault/taxonomy").json()}
        assert tax["identitat.nif"]["description"] == "DNI/NIF o NIE"


# --- learned aliases (#102) ---------------------------------------------------------------------


def test_learned_alias():
    with client(unlock=False) as c:  # metadata: works while locked
        r = c.post("/api/vault/catalog/adreca.via/aliases", json={"text": "Adreça a efectes de notificació"})
        assert r.status_code == 200 and "Adreça a efectes de notificació" in r.json()["aliases"]
        again = c.post("/api/vault/catalog/adreca.via/aliases", json={"text": "adreça a efectes de NOTIFICACIÓ"})
        assert again.json()["aliases"] == r.json()["aliases"]  # same norm: ignored
    assert catalog.by_alias("Adreça a efectes de notificació") == ["adreca.via"]
    with AppSession() as db:
        from app.vault.models import VaultKeyAlias

        origin = db.scalars(select(VaultKeyAlias.origin).where(
            VaultKeyAlias.text == "Adreça a efectes de notificació")).one()
    assert origin == "learned"


def test_learned_alias_refusals():
    with client(unlock=False) as c:
        assert c.post("/api/vault/catalog/no.existeix/aliases", json={"text": "x"}).status_code == 404
        r = c.post("/api/vault/catalog/adreca.via/aliases", json={"text": "La meva adreça, Carrer Major 12345"})
        assert r.status_code == 422
        r = c.post("/api/vault/catalog/adreca.via/aliases", json={"text": "Código postal"})  # another key's
        assert r.status_code == 409 and "adreca.codi_postal" in r.json()["detail"]
        assert c.post("/api/vault/catalog/adreca.via/aliases", json={"text": "  "}).status_code == 422


def test_learned_alias_follows_merges():
    with client(unlock=False) as c:
        c.post("/api/vault/catalog", json=MATRICULA)
        c.post("/api/vault/catalog/vehicle.matricula/merge", json={"into": "identitat.passaport"})
        r = c.post("/api/vault/catalog/vehicle.matricula/aliases", json={"text": "Placa del cotxe"})
        assert r.status_code == 200 and r.json()["key"] == "identitat.passaport"
