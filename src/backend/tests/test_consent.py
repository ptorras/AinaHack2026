"""#14: consent tokens (single use, TTL, bound to approved items) and value resolution."""

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db import AppSession
from app.main import app
from app.schemas import FillConsent, FillPlan, FillPlanItem, FormRef, VaultEntryWrite
from app.vault import consent, service, session
from app.vault.models import AuditLog
from app.vault.session import VaultLocked

FORM = FormRef(kind="pdf", ref="0123456789abcdef0123456789abcdef.pdf")
VALUES = {"identitat.nif": "12345678Z", "identitat.nom": "Aina", "contacte.telefon": "600000000"}


@pytest.fixture
def vault():
    session.unlock("pw")
    ids = {k: service.create(VaultEntryWrite(key=k, value=v)).id for k, v in VALUES.items()}
    return ids


def _plan() -> FillPlan:
    return FillPlan(form=FORM, items=[
        FillPlanItem(field_id="nif", vault_key="identitat.nif"),
        FillPlanItem(field_id="nom", vault_key="identitat.nom"),
        FillPlanItem(field_id="tel", vault_key="contacte.telefon"),
    ], missing=["email"])


def _consent(*approved: str) -> FillConsent:
    return FillConsent(plan=_plan(), approved_field_ids=list(approved))


def _audit() -> list[tuple[int, str, str]]:
    with AppSession() as db:
        return [(a.entry_id, a.action, a.purpose) for a in db.scalars(select(AuditLog))]


def test_resolves_only_approved_fields_and_audits_each_entry_once(vault):
    tok = consent.issue(_consent("nif", "nom"))
    grant = consent.redeem(tok.token)
    assert service.resolve_values(grant, "fill_pdf", "form:x") == {"nif": "12345678Z", "nom": "Aina"}
    # The excluded field's entry was never decrypted nor audited.
    assert sorted(_audit()) == sorted([
        (vault["identitat.nif"], "fill_pdf", "form:x"),
        (vault["identitat.nom"], "fill_pdf", "form:x"),
    ])


def test_token_is_single_use(vault):
    tok = consent.issue(_consent("nif"))
    consent.redeem(tok.token)
    with pytest.raises(PermissionError):
        consent.redeem(tok.token)


def test_unknown_token_rejected(vault):
    with pytest.raises(PermissionError):
        consent.redeem("nope")


def test_expired_token_rejected_and_consumed(vault, monkeypatch):
    tok = consent.issue(_consent("nif"))
    later = consent._now() + timedelta(seconds=301)
    monkeypatch.setattr(consent, "_now", lambda: later)
    with pytest.raises(PermissionError):
        consent.redeem(tok.token)
    monkeypatch.undo()
    with pytest.raises(PermissionError):
        consent.redeem(tok.token)


def test_lock_invalidates_outstanding_tokens(vault):
    tok = consent.issue(_consent("nif"))
    session.lock()
    session.unlock("pw")  # a new session must not revive the old grant
    with pytest.raises(PermissionError):
        consent.redeem(tok.token)


def test_issue_requires_unlocked_vault(vault):
    session.lock()
    with pytest.raises(VaultLocked):
        consent.issue(_consent("nif"))


@pytest.mark.parametrize("approved", [[], ["nif", "nif"], ["nif", "email"], ["ghost"]])
def test_invalid_approvals_rejected(vault, approved):
    with pytest.raises(consent.ConsentError):
        consent.issue(_consent(*approved))


def test_unknown_or_empty_key_rejected(vault):
    plan = FillPlan(form=FORM, items=[FillPlanItem(field_id="iban", vault_key="banc.iban")])
    with pytest.raises(consent.ConsentError, match="banc.iban"):
        consent.issue(FillConsent(plan=plan, approved_field_ids=["iban"]))


def test_grant_is_frozen_at_issue(vault):
    """Changing the plan object after consent cannot widen what gets resolved."""
    c = _consent("nif")
    tok = consent.issue(c)
    c.plan.items[0].vault_key = "contacte.telefon"
    c.approved_field_ids.append("tel")
    assert service.resolve_values(consent.redeem(tok.token), "fill_pdf", "") == {"nif": "12345678Z"}


def test_entry_deleted_after_consent_is_left_out(vault):
    tok = consent.issue(_consent("nif", "nom"))
    service.delete(vault["identitat.nom"])
    assert service.resolve_values(consent.redeem(tok.token), "fill_pdf", "") == {"nif": "12345678Z"}


def test_api_consent_then_fill_values():
    with TestClient(app) as c:
        body = _consent("nif", "tel").model_dump(mode="json")
        assert c.post("/api/forms/consent", json=body).status_code == 423
        assert c.post("/api/vault/unlock", json={"password": "pw"}).status_code == 200
        for k, v in VALUES.items():
            c.post("/api/vault/entries", json={"key": k, "value": v})

        bad = _consent("ghost").model_dump(mode="json")
        assert c.post("/api/forms/consent", json=bad).status_code == 400

        token = c.post("/api/forms/consent", json=body).json()["token"]
        r = c.post("/api/forms/fill-values", json={"consent_token": token})
        assert r.status_code == 200
        assert r.json() == {"values": {"nif": "12345678Z", "tel": "600000000"}}
        assert c.post("/api/forms/fill-values", json={"consent_token": token}).status_code == 403
        assert {a[2] for a in _audit()} == {f"form:{FORM.ref}"}


# --- composite fields (#74) -----------------------------------------------------------------


def _template_consent(template: str) -> FillConsent:
    plan = FillPlan(form=FORM, items=[FillPlanItem(field_id="f", template=template)])
    return FillConsent(plan=plan, approved_field_ids=["f"])


def test_template_rendered_after_consent_and_each_key_audited(vault):
    tok = consent.issue(_template_consent("{identitat.nom} ({identitat.nif|doc_type})"))
    assert service.resolve_values(consent.redeem(tok.token), "fill_pdf", "form:x") == {"f": "Aina (DNI)"}
    assert sorted(_audit()) == sorted([
        (vault["identitat.nom"], "fill_pdf", "form:x"),
        (vault["identitat.nif"], "fill_pdf", "form:x"),
    ])


def test_template_optional_key_may_be_absent(vault):
    tok = consent.issue(_template_consent("{identitat.nom} {identitat.segon_cognom?}"))
    assert service.resolve_values(consent.redeem(tok.token), "fill_pdf", "") == {"f": "Aina"}


def test_template_required_key_must_have_a_value(vault):
    with pytest.raises(consent.ConsentError, match="identitat.segon_cognom"):
        consent.issue(_template_consent("{identitat.nom} {identitat.segon_cognom}"))


@pytest.mark.parametrize("bad", ["{identitat.nom|eval}", "{identitat.inventada} {identitat.nom}"])
def test_template_revalidated_at_consent(vault, bad):
    with pytest.raises(consent.ConsentError, match="Plantilla"):
        consent.issue(_template_consent(bad))


def test_template_that_cannot_render_is_left_out(vault):
    tok = consent.issue(_template_consent("{identitat.nom|map:Pere=P}"))
    assert service.resolve_values(consent.redeem(tok.token), "fill_pdf", "") == {}


def test_plain_template_is_a_plain_item():
    item = FillPlanItem(field_id="f", template="{identitat.nif}")
    assert (item.vault_key, item.template, item.keys) == ("identitat.nif", None, ["identitat.nif"])
    item = FillPlanItem(field_id="f", template="{identitat.primer_cognom} {identitat.segon_cognom?}")
    assert item.vault_key == "identitat.primer_cognom"
    assert item.keys == ["identitat.primer_cognom", "identitat.segon_cognom"]
