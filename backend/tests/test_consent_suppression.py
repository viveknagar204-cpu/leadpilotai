from datetime import datetime, timedelta, timezone

from tests.conftest import PASSWORD, register


def check(client, h, channel, value):
    return client.post("/api/v1/compliance/check", headers=h, json={"channel": channel, "value": value}).json()


def grant(client, h, channel="email", value="owner@clinic.com", **kw):
    body = {"channel": channel, "value": value, "status": "granted", "basis": "express",
            "evidence": {"source": "web form https://clinic.com/contact, 2026-11-02"}, **kw}
    return client.post("/api/v1/consents", headers=h, json=body)


def test_public_contact_alone_is_never_eligible(client, owner):
    res = check(client, owner, "email", "info@clinic.com")
    assert res["eligible"] is False and "No consent record" in res["reasons"][0]
    assert check(client, owner, "whatsapp", "+919876543210")["eligible"] is False


def test_granted_consent_with_evidence_is_eligible(client, owner):
    assert grant(client, owner).status_code == 201
    assert check(client, owner, "email", "Owner@Clinic.com")["eligible"] is True
    assert check(client, owner, "whatsapp", "owner@clinic.com")["eligible"] is False   # channel-specific


def test_consent_requires_evidence(client, owner):
    r = client.post("/api/v1/consents", headers=owner,
                    json={"channel": "email", "value": "a@clinic.com", "status": "granted", "evidence": {}})
    assert r.status_code == 422


def test_expired_consent_is_not_eligible(client, owner):
    past = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    grant(client, owner, expires_at=past)
    res = check(client, owner, "email", "owner@clinic.com")
    assert res["eligible"] is False and "expired" in res["reasons"][0]


def test_withdrawal_suppresses_and_blocks_regrant(client, owner):
    grant(client, owner)
    w = client.post("/api/v1/consents", headers=owner, json={
        "channel": "email", "value": "owner@clinic.com", "status": "withdrawn", "basis": "express"})
    assert w.status_code == 201
    res = check(client, owner, "email", "owner@clinic.com")
    assert res["eligible"] is False and "suppression" in res["reasons"][0]
    assert grant(client, owner).status_code == 409        # cannot quietly re-opt-in a suppressed recipient


def test_suppression_overrides_valid_consent(client, owner):
    grant(client, owner)
    client.post("/api/v1/suppression", headers=owner, json={"channel": "email", "value": "owner@clinic.com"})
    assert check(client, owner, "email", "owner@clinic.com")["eligible"] is False


def test_all_channel_and_domain_suppression(client, owner):
    grant(client, owner, "email", "x@blocked.com")
    client.post("/api/v1/suppression", headers=owner, json={"channel": "email", "value": "@blocked.com"})
    assert check(client, owner, "email", "x@blocked.com")["eligible"] is False
    grant(client, owner, "whatsapp", "+919876543210")
    client.post("/api/v1/suppression", headers=owner, json={"channel": "all", "value": "+919876543210"})
    assert check(client, owner, "whatsapp", "+919876543210")["eligible"] is False


def test_suppression_is_idempotent_and_org_scoped(client, owner):
    for _ in range(2):
        assert client.post("/api/v1/suppression", headers=owner,
                           json={"channel": "email", "value": "dup@clinic.com"}).status_code == 201
    assert client.get("/api/v1/suppression", headers=owner).json()["total"] == 1
    other = register(client, "Other Org", "o@other-org.com")
    assert client.get("/api/v1/suppression", headers=other).json()["total"] == 0
    grant(client, other, "email", "dup@clinic.com")
    assert check(client, other, "email", "dup@clinic.com")["eligible"] is True   # another org's list doesn't leak


def test_only_admins_can_remove_suppression(client, owner):
    sid = client.post("/api/v1/suppression", headers=owner,
                      json={"channel": "email", "value": "z@clinic.com"}).json()["id"]
    client.post("/api/v1/team/users", headers=owner, json={
        "email": "m@acmeagency.com", "full_name": "M", "role": "manager", "password": PASSWORD})
    tok = client.post("/api/v1/auth/login", json={"email": "m@acmeagency.com", "password": PASSWORD}).json()["access_token"]
    mgr = {"Authorization": f"Bearer {tok}"}
    assert client.delete(f"/api/v1/suppression/{sid}", headers=mgr).status_code == 403
    assert client.delete(f"/api/v1/suppression/{sid}", headers=owner).status_code == 204


def test_unknown_channel_fails_closed(db):
    import uuid
    from app.services.eligibility import check_eligibility
    res = check_eligibility(db, uuid.uuid4(), "carrier_pigeon", "x")
    assert res.eligible is False
