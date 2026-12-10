from datetime import datetime, timedelta, timezone

from app.models import AuditLog, BusinessContact, Conversation, OutreachConsent, OutreachMessage, Organization, SuppressionEntry
from app.services.outreach import record_inbound
from app.services.privacy import retention_sweep
from tests.conftest import csv_bytes, register, upload


def test_erase_removes_contact_data_keeps_suppression_and_never_logs_raw_value(client, owner, session_factory):
    upload(client, owner, csv_bytes("name,email,city,country", "Erase Me Co,person@erase-me.com,Pune,India"))
    client.post("/api/v1/consents", headers=owner, json={"channel": "email", "value": "person@erase-me.com", "status": "granted", "evidence": {"source": "form"}})
    with session_factory() as s:
        org = s.query(Organization).one()
        record_inbound(s, org.id, "email", "person@erase-me.com", "hello there")
    r = client.post("/api/v1/privacy/erase", headers=owner, json={"value": "Person@Erase-Me.com"})
    assert r.status_code == 200 and r.json()["contacts_deleted"] == 1 and r.json()["consent_records_deleted"] == 1
    with session_factory() as s:
        assert s.query(BusinessContact).filter_by(normalized_value="person@erase-me.com").count() == 0
        assert s.query(Conversation).count() == 0
        assert not any("person@erase-me.com" in str(a.changes) or "person@erase-me.com" == a.entity_id for a in s.query(AuditLog))
    assert client.get("/api/v1/leads", headers=owner).json()["items"][0]["email"] is None


def test_erase_can_also_drop_suppression_and_is_admin_only(client, owner):
    from tests.test_crm_analytics import add_member
    client.post("/api/v1/suppression", headers=owner, json={"channel": "email", "value": "gone@erase-me.com"})
    mgr, _ = add_member(client, owner, "manager", "m@acmeagency.com")
    assert client.post("/api/v1/privacy/erase", headers=mgr, json={"value": "gone@erase-me.com"}).status_code == 403
    client.post("/api/v1/privacy/erase", headers=owner, json={"value": "gone@erase-me.com"})
    assert client.get("/api/v1/suppression", headers=owner).json()["total"] == 1       # kept by default
    client.post("/api/v1/privacy/erase", headers=owner, json={"value": "gone@erase-me.com", "keep_suppression": False})
    assert client.get("/api/v1/suppression", headers=owner).json()["total"] == 0


def test_erase_is_org_scoped(client, owner):
    other = register(client, "Other", "o@other-co.com")
    upload(client, owner, csv_bytes("name,email,city,country", "Mine Co,shared@both-orgs.com,Pune,India"))
    client.post("/api/v1/privacy/erase", headers=other, json={"value": "shared@both-orgs.com"})
    assert client.get("/api/v1/leads", headers=owner).json()["items"][0]["email"] == "shared@both-orgs.com"


def test_retention_sweep_deletes_only_expired_records(db):
    org = Organization(name="T", slug="t-ret"); db.add(org); db.commit()
    now = datetime.now(timezone.utc)
    for v, ret in (("old@x-co.com", now - timedelta(days=1)), ("keep@x-co.com", now + timedelta(days=30)), ("none@x-co.com", None)):
        db.add(OutreachConsent(org_id=org.id, channel="email", value=v, status="granted", basis="express", evidence={"s": 1}, retention_until=ret))
    db.commit()
    assert retention_sweep(db) == 1
    assert {c.value for c in db.query(OutreachConsent)} == {"keep@x-co.com", "none@x-co.com"}
