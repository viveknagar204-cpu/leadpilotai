import hashlib
import hmac
import json
import re
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app.connectors import email_smtp, whatsapp
from app.models import ApiUsage, OutreachConsent, OutreachMessage, SuppressionEntry
from app.services import compliance, outreach
from app.services.eligibility import check_eligibility
from tests.conftest import csv_bytes, register, upload
from tests.test_intelligence import add_lead, analyze, use_fetcher  # noqa: F401  (fixture re-export)


class FakeSMTP:
    sent: list = []
    def __init__(self, host, port): pass
    def login(self, u, p): pass
    def noop(self): pass
    def quit(self): pass
    def send_message(self, msg): FakeSMTP.sent.append(msg)


@pytest.fixture(autouse=True)
def fake_smtp(monkeypatch):
    FakeSMTP.sent = []
    monkeypatch.setattr(email_smtp, "_SMTP_FACTORY", FakeSMTP)


def setup_email(client, h, country="IN", consent=True, sender=True, smtp=True, activate=True):
    if smtp:
        client.put("/api/v1/integrations/smtp", headers=h, json={"credentials": {
            "host": "smtp.example-mail.com", "port": "587", "username": "u", "password": "p", "from_email": "sales@northwind-soft.com", "from_name": "Northwind"}})
        assert client.post("/api/v1/integrations/smtp/test", headers=h).json()["status"] == "connected"
    if sender:
        client.put("/api/v1/outreach/settings", headers=h, json={"sender_name": "Asha Verma", "postal_address": "12 Example Road, Indore, MP 452001, India"})
    if activate:
        r = client.post(f"/api/v1/compliance/countries/{country}/activate", headers=h, json={
            "reviewer_name": "R. Counsel", "review_note": "Reviewed rules with outside counsel.", "confirm_legal_review": True})
        assert r.status_code == 200, r.text
    if consent:
        r = client.post("/api/v1/consents", headers=h, json={"channel": "email", "value": "hi@clinic-fixture.com", "status": "granted",
                                                           "basis": "express", "evidence": {"source": "Web form https://clinic-fixture.com/contact 2026-11-02"}})
        assert r.status_code == 201, r.text


def campaign(client, h, lid, **kw):
    body = {"name": "Dental intro", "channel": "email", "kind": "email_short_intro", "lead_ids": [lid], **kw}
    r = client.post("/api/v1/outreach/campaigns", headers=h, json=body)
    assert r.status_code == 201, r.text
    return r.json()


def ready(client, h, use_fetcher, **kw):
    use_fetcher()
    lid = add_lead(client, h)
    analyze(client, h, lid)
    setup_email(client, h, **kw)
    c = campaign(client, h, lid)
    mid = c["messages"][0]["id"]
    return lid, c, mid


def approve_send(client, h, mid):
    assert client.post(f"/api/v1/outreach/messages/{mid}/approve", headers=h).status_code == 200
    return client.post("/api/v1/outreach/send", headers=h, json={"message_ids": [mid]}).json()["results"][0]


# ------------------------------------------------------------------------------ happy path
def test_full_flow_sends_compliant_email_and_logs_everything(client, owner, use_fetcher, session_factory):
    lid, c, mid = ready(client, owner, use_fetcher)
    assert "booking" in c["messages"][0]["body"] or "chat" in c["messages"][0]["body"] or "mobile" in c["messages"][0]["body"]
    res = approve_send(client, owner, mid)
    assert res["status"] == "sent"
    assert len(FakeSMTP.sent) == 1
    m = FakeSMTP.sent[0]
    body = m.get_content()
    assert "12 Example Road" in body and "/api/v1/unsubscribe/" in body and m["List-Unsubscribe"] and m["To"] == "hi@clinic-fixture.com"
    lead = client.get(f"/api/v1/leads/{lid}", headers=owner).json()
    assert lead["stage"] == "contacted"
    assert any(a["kind"] == "outreach" for a in client.get("/api/v1/crm/activities", headers=owner, params={"lead_id": lid}).json())
    with session_factory() as s:     # acceptance #10: external API usage logged
        assert s.query(ApiUsage).filter_by(provider="smtp", endpoint="send", status="ok").count() == 1
    rep = client.get("/api/v1/analytics/reports", headers=owner).json()
    assert rep["outreach"]["messages_sent"] == 1 and rep["rates"]["contact_eligibility_pct"] == 100.0


def test_unapproved_message_cannot_be_sent(client, owner, use_fetcher):
    lid, c, mid = ready(client, owner, use_fetcher)
    r = client.post("/api/v1/outreach/send", headers=owner, json={"message_ids": [mid]}).json()["results"][0]
    assert r["status"] == "draft" and FakeSMTP.sent == []


def test_editing_requires_reapproval_and_rejects_unsafe_claims(client, owner, use_fetcher):
    lid, c, mid = ready(client, owner, use_fetcher)
    client.post(f"/api/v1/outreach/messages/{mid}/approve", headers=owner)
    ok = client.patch(f"/api/v1/outreach/messages/{mid}", headers=owner, json={"body": "Hello, we noticed an online booking option was not visible. Open to a chat?"})
    assert ok.json()["status"] == "draft"
    bad = client.patch(f"/api/v1/outreach/messages/{mid}", headers=owner, json={"body": "You are losing customers every day!"})
    assert bad.status_code == 422
    assert client.post("/api/v1/outreach/send", headers=owner, json={"message_ids": [mid]}).json()["results"][0]["status"] == "draft"


# ------------------------------------------------------------------------------ fail-closed gates
@pytest.mark.parametrize("kw,needle", [
    ({"consent": False}, "No consent record"),
    ({"activate": False}, "not activated"),
    ({"smtp": False}, "not connected"),
    ({"sender": False}, "postal address"),
])
def test_send_is_blocked_when_any_requirement_is_missing(client, owner, use_fetcher, kw, needle):
    lid, c, mid = ready(client, owner, use_fetcher, **kw)
    res = approve_send(client, owner, mid)
    assert res["status"] == "blocked" and needle in res["reason"]
    assert FakeSMTP.sent == []                                   # acceptance #5: never sent


def test_opted_out_contacts_are_always_suppressed(client, owner, use_fetcher):
    lid, c, mid = ready(client, owner, use_fetcher)
    assert approve_send(client, owner, mid)["status"] == "sent"
    link = re.search(r"(/api/v1/unsubscribe/\S+)", FakeSMTP.sent[0].get_content()).group(1)
    page = client.get(link)
    assert page.status_code == 200 and "unsubscribed" in page.text.lower()
    c2 = campaign(client, owner, lid, name="Follow up", kind="follow_up")
    res = approve_send(client, owner, c2["messages"][0]["id"])
    assert res["status"] == "blocked" and "suppression" in res["reason"] and len(FakeSMTP.sent) == 1   # acceptance #6
    assert client.post(link).json() == {"unsubscribed": True}                                       # one-click, idempotent
    assert client.get("/api/v1/unsubscribe/not-a-real-token").status_code == 400


def test_whole_domain_suppression_blocks_send(client, owner, use_fetcher):
    lid, c, mid = ready(client, owner, use_fetcher)
    client.post("/api/v1/suppression", headers=owner, json={"channel": "email", "value": "@clinic-fixture.com"})
    assert approve_send(client, owner, mid)["status"] == "blocked"


def test_failed_smtp_is_failed_not_sent(client, owner, use_fetcher, monkeypatch):
    lid, c, mid = ready(client, owner, use_fetcher)
    def boom(*a, **k): raise email_smtp.EmailError("SMTPServerDisconnected: gone")
    monkeypatch.setattr(email_smtp, "send_email", boom)
    res = approve_send(client, owner, mid)
    assert res["status"] == "failed"
    assert client.get("/api/v1/leads/%s" % lid, headers=owner).json()["stage"] == "analyzed"


def test_hourly_rate_limit_defers_instead_of_sending(client, owner, use_fetcher):
    use_fetcher()
    upload(client, owner, csv_bytes("name,website,phone,email,city,state,country,industry",
        "Test Fixture Dental Clinic,clinic-fixture.com,98260 11111,hi@clinic-fixture.com,Indore,MP,India,Dental clinic",
        "Test Fixture Smile Studio,smile-fixture.com,98260 22222,hi@smile-fixture.com,Indore,MP,India,Dental clinic"))
    ids = [l["id"] for l in client.get("/api/v1/leads", headers=owner).json()["items"]]
    for i in ids:
        analyze(client, owner, i)
    setup_email(client, owner)
    client.post("/api/v1/consents", headers=owner, json={"channel": "email", "value": "hi@smile-fixture.com", "status": "granted", "evidence": {"source": "form"}})
    client.put("/api/v1/outreach/settings", headers=owner, json={"hourly_limit": 1})
    c = campaign(client, owner, ids[0], lead_ids=ids)
    for m in c["messages"]:
        client.post(f"/api/v1/outreach/messages/{m['id']}/approve", headers=owner)
    r = client.post("/api/v1/outreach/send", headers=owner, json={"campaign_id": c["id"]}).json()
    assert r["summary"] == {"sent": 1, "approved": 1} and len(FakeSMTP.sent) == 1


# ------------------------------------------------------------------------------ emergency stop (acceptance #8)
def test_emergency_stop_blocks_sends_and_pauses_campaigns(client, owner, use_fetcher):
    lid, c, mid = ready(client, owner, use_fetcher)
    client.post(f"/api/v1/outreach/messages/{mid}/approve", headers=owner)
    assert client.post("/api/v1/outreach/emergency-stop", headers=owner).json() == {"paused": True}
    res = client.post("/api/v1/outreach/send", headers=owner, json={"message_ids": [mid]}).json()["results"][0]
    assert res["status"] == "blocked" and "Emergency stop" in res["reason"] and FakeSMTP.sent == []
    assert client.get(f"/api/v1/outreach/campaigns/{c['id']}", headers=owner).json()["status"] == "paused"
    client.post("/api/v1/outreach/resume", headers=owner)
    # campaign is still paused: resuming outreach alone must not restart it
    assert client.post("/api/v1/outreach/send", headers=owner, json={"message_ids": [mid]}).json()["results"][0]["status"] == "blocked"
    client.post(f"/api/v1/outreach/campaigns/{c['id']}/resume", headers=owner)
    assert client.post("/api/v1/outreach/send", headers=owner, json={"message_ids": [mid]}).json()["results"][0]["status"] == "sent"


def test_emergency_stop_mid_batch_halts_remaining_messages(client, owner, use_fetcher, session_factory, monkeypatch):
    use_fetcher()
    upload(client, owner, csv_bytes("name,website,phone,email,city,state,country,industry",
        "Test Fixture Dental Clinic,clinic-fixture.com,98260 11111,hi@clinic-fixture.com,Indore,MP,India,Dental clinic",
        "Test Fixture Smile Studio,smile-fixture.com,98260 22222,hi@smile-fixture.com,Indore,MP,India,Dental clinic"))
    ids = [l["id"] for l in client.get("/api/v1/leads", headers=owner).json()["items"]]
    for i in ids:
        analyze(client, owner, i)
    setup_email(client, owner)
    client.post("/api/v1/consents", headers=owner, json={"channel": "email", "value": "hi@smile-fixture.com", "status": "granted", "evidence": {"source": "form"}})
    c = campaign(client, owner, ids[0], lead_ids=ids)
    for m in c["messages"]:
        client.post(f"/api/v1/outreach/messages/{m['id']}/approve", headers=owner)
    real = email_smtp.send_email
    def send_then_stop(*a, **k):
        out = real(*a, **k)
        from app.models import OutreachSettings
        with session_factory() as s:                       # someone presses the big red button mid-batch
            s.query(OutreachSettings).update({"paused": True}); s.commit()
        return out
    monkeypatch.setattr(email_smtp, "send_email", send_then_stop)
    r = client.post("/api/v1/outreach/send", headers=owner, json={"campaign_id": c["id"]}).json()
    assert r["summary"] == {"sent": 1, "blocked": 1} and len(FakeSMTP.sent) == 1


# ------------------------------------------------------------------------------ roles & isolation
def test_only_managers_send_and_only_admins_stop(client, owner, use_fetcher):
    from tests.test_crm_analytics import add_member
    lid, c, mid = ready(client, owner, use_fetcher)
    sales, _ = add_member(client, owner, "sales", "s@acmeagency.com")
    mgr, _ = add_member(client, owner, "manager", "m@acmeagency.com")
    client.post(f"/api/v1/outreach/messages/{mid}/approve", headers=sales)
    assert client.post("/api/v1/outreach/send", headers=sales, json={"message_ids": [mid]}).status_code == 403
    assert client.post("/api/v1/outreach/emergency-stop", headers=mgr).status_code == 403
    assert client.post("/api/v1/compliance/countries/IN/activate", headers=mgr, json={"reviewer_name": "x y", "review_note": "0123456789", "confirm_legal_review": True}).status_code == 403
    assert client.post("/api/v1/outreach/send", headers=mgr, json={"message_ids": [mid]}).status_code == 200


def test_outreach_is_org_scoped(client, owner, use_fetcher):
    lid, c, mid = ready(client, owner, use_fetcher)
    other = register(client, "Other", "o@other-co.com")
    assert client.post(f"/api/v1/outreach/messages/{mid}/approve", headers=other).status_code == 404
    assert client.get(f"/api/v1/outreach/campaigns/{c['id']}", headers=other).status_code == 404
    assert client.get("/api/v1/outreach/campaigns", headers=other).json() == []
    assert client.post("/api/v1/outreach/preview", headers=other, json={"lead_id": lid}).status_code == 404
    r = client.post("/api/v1/outreach/send", headers=other, json={"message_ids": [mid]}).json()["results"][0]
    assert r["status"] == "not_found"


# ------------------------------------------------------------------------------ country rules
def _org(db):
    import uuid
    from app.models import Organization
    o = Organization(name="T", slug="t-" + uuid.uuid4().hex[:8]); db.add(o); db.commit()
    return o.id


def _consent(db, org_id, basis, granted_at, channel="email", value="x@ca-biz.com", expires=None):
    db.add(OutreachConsent(org_id=org_id, channel=channel, value=value, status="granted", basis=basis,
                           evidence={"source": "form"}, granted_at=granted_at, expires_at=expires)); db.commit()


def test_casl_implied_consent_expiry(db):
    import uuid
    org = _org(db)
    now = datetime(2026, 12, 8, tzinfo=timezone.utc)
    _consent(db, org, "inquiry", now - timedelta(days=150))
    assert check_eligibility(db, org, "email", "x@ca-biz.com", now, "CA").eligible is True       # 5 months < 6
    org2 = _org(db)
    _consent(db, org2, "inquiry", now - timedelta(days=220))
    r = check_eligibility(db, org2, "email", "x@ca-biz.com", now, "CA")
    assert not r.eligible and "expired" in r.reasons[0]
    org3 = _org(db)
    _consent(db, org3, "implied_existing_relationship", now - timedelta(days=700))
    assert check_eligibility(db, org3, "email", "x@ca-biz.com", now, "CA").eligible is True      # < 24 months
    org4 = _org(db)
    _consent(db, org4, "implied_existing_relationship", now - timedelta(days=800))
    assert not check_eligibility(db, org4, "email", "x@ca-biz.com", now, "CA").eligible
    org5 = _org(db)
    _consent(db, org5, "express", now - timedelta(days=3000))
    assert check_eligibility(db, org5, "email", "x@ca-biz.com", now, "CA").eligible is True      # express does not lapse by itself


def test_whatsapp_accepts_only_express_consent(db):
    import uuid
    org = _org(db)
    now = datetime(2026, 12, 8, tzinfo=timezone.utc)
    _consent(db, org, "inquiry", now, channel="whatsapp", value="+919876543210")
    r = check_eligibility(db, org, "whatsapp", "+919876543210", now, "IN")
    assert not r.eligible and "not accepted" in r.reasons[0]


def test_us_email_override_only_for_overridable_rules_and_suppression_still_wins(client, owner, use_fetcher):
    bad = client.post("/api/v1/compliance/countries/US/activate", headers=owner, json={
        "reviewer_name": "R. Counsel", "review_note": "Reviewed with counsel.", "confirm_legal_review": True,
        "overrides": {"sms": {"requires_consent": False}}})
    assert bad.status_code == 422                                          # TCPA channels can never be relaxed
    bad2 = client.post("/api/v1/compliance/countries/US/activate", headers=owner, json={
        "reviewer_name": "R. Counsel", "review_note": "Reviewed with counsel.", "confirm_legal_review": True,
        "overrides": {"email": {"requires_consent": False, "bases": ["other"]}}})
    assert bad2.status_code == 422
    no_review = client.post("/api/v1/compliance/countries/US/activate", headers=owner, json={
        "reviewer_name": "R. Counsel", "review_note": "Reviewed with counsel.", "confirm_legal_review": False})
    assert no_review.status_code == 422
    ok = client.post("/api/v1/compliance/countries/US/activate", headers=owner, json={
        "reviewer_name": "R. Counsel", "review_note": "Counsel approved opt-out model for B2B email.", "confirm_legal_review": True,
        "overrides": {"email": {"requires_consent": False}}})
    assert ok.status_code == 200
    states = {c["code"]: c for c in client.get("/api/v1/compliance/countries", headers=owner).json()}
    assert states["US"]["activated"] and not states["IN"]["activated"] and states["US"]["rules"]["sms"]["automated"] is False
    assert "legal advice" in states["US"]["disclaimer"]


def test_send_window_requires_every_timezone_inside_hours():
    utc = timezone.utc
    assert compliance.in_send_window("IN", (9, 20), datetime(2026, 12, 8, 5, 0, tzinfo=utc))        # 10:30 IST
    assert not compliance.in_send_window("IN", (9, 20), datetime(2026, 12, 8, 17, 0, tzinfo=utc))   # 22:30 IST
    assert not compliance.in_send_window("US", (9, 20), datetime(2026, 12, 8, 15, 0, tzinfo=utc))   # 7am Pacific
    assert compliance.in_send_window("US", (9, 20), datetime(2026, 12, 8, 19, 0, tzinfo=utc))       # 2pm ET / 11am PT


# ------------------------------------------------------------------------------ preview & languages
@pytest.mark.parametrize("lang,needle", [("en", "noticed"), ("hi", "हमने"), ("fr", "remarqué"), ("es", "notamos")])
def test_preview_languages_are_factual(client, owner, use_fetcher, lang, needle):
    use_fetcher()
    lid = add_lead(client, owner); analyze(client, owner, lid)
    r = client.post("/api/v1/outreach/preview", headers=owner, json={"lead_id": lid, "kind": "email_professional", "language": lang, "tone": "friendly"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert needle in out["body"] and out["evidence_used"] and "losing" not in out["body"].lower()
    assert (lang == "en") or any("native speaker" in w for w in out["warnings"])


def test_preview_refuses_without_evidence_and_for_bad_input(client, owner, use_fetcher):
    use_fetcher()
    lid = add_lead(client, owner)                                           # not analysed yet
    assert client.post("/api/v1/outreach/preview", headers=owner, json={"lead_id": lid}).status_code == 422
    analyze(client, owner, lid)
    assert client.post("/api/v1/outreach/preview", headers=owner, json={"lead_id": lid, "language": "de"}).status_code == 422
    assert client.post("/api/v1/outreach/preview", headers=owner, json={"lead_id": lid, "kind": "spam_blast"}).status_code == 422
    li = client.post("/api/v1/outreach/preview", headers=owner, json={"lead_id": lid, "kind": "linkedin_connect"}).json()
    assert len(li["body"]) <= 300 and li["subject"] is None


def test_all_ten_message_types_generate(client, owner, use_fetcher):
    use_fetcher()
    lid = add_lead(client, owner); analyze(client, owner, lid)
    from app.services.messaging import KINDS
    assert len(KINDS) == 10
    for kind in ("email_professional", "email_short_intro", "follow_up", "linkedin_connect", "linkedin_follow_up"):
        assert client.post("/api/v1/outreach/preview", headers=owner, json={"lead_id": lid, "kind": kind}).status_code == 200, kind


def test_custom_template_with_unsafe_claim_is_rejected_and_safe_one_works(client, owner, use_fetcher):
    use_fetcher()
    lid = add_lead(client, owner); analyze(client, owner, lid)
    bad = client.post("/api/v1/outreach/templates", headers=owner, json={"name": "Bad", "kind": "email_short_intro", "channel": "email",
                                                                         "body": "Hi {name}, you are losing customers because {obs}."}).json()
    assert client.post("/api/v1/outreach/preview", headers=owner, json={"lead_id": lid, "template_id": bad["id"]}).status_code == 422
    good = client.post("/api/v1/outreach/templates", headers=owner, json={"name": "Good", "kind": "email_short_intro", "channel": "email",
                                                                          "body": "Hi {name}: {obs}. {service}? {__class__}"}).json()
    r = client.post("/api/v1/outreach/preview", headers=owner, json={"lead_id": lid, "template_id": good["id"]}).json()
    assert "Test Fixture Dental Clinic" in r["body"] and "{__class__}" in r["body"]      # unknown placeholders are not evaluated


def test_linkedin_is_manual_only(client, owner, use_fetcher):
    use_fetcher()
    lid = add_lead(client, owner); analyze(client, owner, lid)
    c = campaign(client, owner, lid, channel="linkedin", kind="linkedin_connect")
    mid = c["messages"][0]["id"]
    client.post(f"/api/v1/outreach/messages/{mid}/approve", headers=owner)
    res = client.post("/api/v1/outreach/send", headers=owner, json={"message_ids": [mid]}).json()["results"][0]
    assert res["status"] == "blocked" and "manually" in res["reason"]
    assert client.post(f"/api/v1/outreach/messages/{mid}/mark-sent", headers=owner).json()["status"] == "sent"


# ------------------------------------------------------------------------------ WhatsApp + webhook
SECRET = "wa-app-secret-123"


def wa_setup(client, h, monkeypatch, sent_log=None):
    def handler(req):
        if req.method == "POST":
            if sent_log is not None:
                sent_log.append(json.loads(req.content))
            return httpx.Response(200, json={"messages": [{"id": "wamid.ABC"}]})
        return httpx.Response(200, json={"display_phone_number": "+91 98260 00000"})
    monkeypatch.setattr(whatsapp, "_TRANSPORT", httpx.MockTransport(handler))
    client.put("/api/v1/integrations/whatsapp", headers=h, json={"credentials": {
        "access_token": "EAAG-token-1234", "phone_number_id": "1055", "app_secret": SECRET, "verify_token": "verify-me-123"}})
    assert client.post("/api/v1/integrations/whatsapp/test", headers=h).json()["status"] == "connected"


def signed(payload: dict, secret=SECRET):
    raw = json.dumps(payload).encode()
    return raw, {"X-Hub-Signature-256": "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest(), "Content-Type": "application/json"}


def inbound(text, frm="919826011111"):
    return {"entry": [{"changes": [{"value": {"metadata": {"phone_number_id": "1055"},
                                              "messages": [{"from": frm, "id": "wamid.IN1", "type": "text", "text": {"body": text}}]}}]}]}


def status(mid, st):
    return {"entry": [{"changes": [{"value": {"metadata": {"phone_number_id": "1055"}, "statuses": [{"id": mid, "status": st}]}}]}]}


def test_webhook_verification_handshake_and_signature_enforcement(client, owner, monkeypatch):
    wa_setup(client, owner, monkeypatch)
    ok = client.get("/api/v1/webhooks/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "verify-me-123", "hub.challenge": "42"})
    assert ok.status_code == 200 and ok.text == "42"
    assert client.get("/api/v1/webhooks/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "42"}).status_code == 403
    raw, hdr = signed(inbound("hello"))
    assert client.post("/api/v1/webhooks/whatsapp", content=raw, headers={"Content-Type": "application/json"}).status_code == 403          # unsigned
    raw2, hdr2 = signed(inbound("hello"), secret="attacker-secret")
    assert client.post("/api/v1/webhooks/whatsapp", content=raw2, headers=hdr2).status_code == 403                                         # wrong secret
    assert client.post("/api/v1/webhooks/whatsapp", content=b"not json", headers=hdr).status_code == 400
    assert client.post("/api/v1/webhooks/whatsapp", content=raw, headers=hdr).status_code == 200


def test_whatsapp_send_needs_template_then_delivery_and_replies_flow(client, owner, use_fetcher, monkeypatch, session_factory):
    use_fetcher()
    log = []
    lid = add_lead(client, owner); analyze(client, owner, lid)
    wa_setup(client, owner, monkeypatch, log)
    client.post("/api/v1/compliance/countries/IN/activate", headers=owner, json={"reviewer_name": "R. Counsel", "review_note": "Reviewed with counsel.", "confirm_legal_review": True})
    client.post("/api/v1/consents", headers=owner, json={"channel": "whatsapp", "value": "+919826011111", "status": "granted",
                                                       "evidence": {"source": "WhatsApp opt-in form 2026-11-03"}})
    # no approved template -> blocked
    c = campaign(client, owner, lid, channel="whatsapp", kind="email_short_intro")
    mid = c["messages"][0]["id"]
    client.post(f"/api/v1/outreach/messages/{mid}/approve", headers=owner)
    from app.models import Organization
    with session_factory() as s:
        org_id = s.query(Organization).one().id
    noon_ist = datetime(2026, 12, 8, 6, 30, tzinfo=timezone.utc)
    with session_factory() as s:
        res = outreach.send_message(s, org_id, __import__("uuid").UUID(mid), None, now=noon_ist)
        assert res["status"] == "blocked" and "template" in res["reason"]
    # with a template, outside hours -> deferred, inside -> sent
    t = client.post("/api/v1/outreach/templates", headers=owner, json={"name": "wa", "kind": "email_short_intro", "channel": "whatsapp",
                                                                       "body": "x {name}", "whatsapp_template_name": "intro_v1"}).json()
    c2 = campaign(client, owner, lid, channel="whatsapp", kind="email_short_intro", template_id=t["id"])
    mid2 = c2["messages"][0]["id"]
    client.post(f"/api/v1/outreach/messages/{mid2}/approve", headers=owner)
    with session_factory() as s:
        late = outreach.send_message(s, org_id, __import__("uuid").UUID(mid2), None, now=datetime(2026, 12, 8, 17, 0, tzinfo=timezone.utc))
        assert late.get("deferred") and log == []
        sent = outreach.send_message(s, org_id, __import__("uuid").UUID(mid2), None, now=noon_ist)
        assert sent["status"] == "sent" and log[0]["template"]["name"] == "intro_v1"
    # delivery receipt
    raw, hdr = signed(status("wamid.ABC", "delivered"))
    assert client.post("/api/v1/webhooks/whatsapp", content=raw, headers=hdr).status_code == 200
    assert client.get(f"/api/v1/outreach/campaigns/{c2['id']}", headers=owner).json()["messages"][0]["status"] == "delivered"
    # positive reply -> lead interested, task, notification
    raw, hdr = signed(inbound("Yes, interested. Can you call me tomorrow?"))
    assert client.post("/api/v1/webhooks/whatsapp", content=raw, headers=hdr).status_code == 200
    lead = client.get(f"/api/v1/leads/{lid}", headers=owner).json()
    assert lead["stage"] == "interested"
    assert any("Reply to" in t["title"] for t in client.get("/api/v1/crm/tasks", headers=owner).json())
    # STOP -> suppression + withdrawn consent; nothing can be sent afterwards
    raw, hdr = signed({**inbound("STOP"), "entry": inbound("STOP")["entry"]})
    client.post("/api/v1/webhooks/whatsapp", content=raw, headers=hdr)
    assert client.post("/api/v1/compliance/check", headers=owner, json={"channel": "whatsapp", "value": "+919826011111", "country_code": "IN"}).json()["eligible"] is False
    with session_factory() as s:
        assert s.query(SuppressionEntry).filter_by(channel="whatsapp", value="+919826011111").count() == 1
        assert s.query(ApiUsage).filter_by(provider="whatsapp", endpoint="webhook").count() >= 3


def test_manual_reply_logging_for_email_honours_opt_out(client, owner, use_fetcher):
    lid, c, mid = ready(client, owner, use_fetcher)
    approve_send(client, owner, mid)
    r = client.post("/api/v1/outreach/replies", headers=owner, json={"lead_id": lid, "channel": "email", "text": "Please remove me from your list"})
    assert r.json()["sentiment"] == "negative" and r.json()["suppressed"] is True
    assert client.get(f"/api/v1/leads/{lid}", headers=owner).json()["stage"] == "not_interested"
    assert client.post("/api/v1/compliance/check", headers=owner, json={"channel": "email", "value": "hi@clinic-fixture.com", "country_code": "IN"}).json()["eligible"] is False


def test_reply_classifier():
    from app.services.outreach import classify_reply
    assert classify_reply("Not interested, thanks") == "negative" and classify_reply("STOP") == "negative"
    assert classify_reply("Sounds good, send pricing") == "positive" and classify_reply("Who is this?") == "neutral"
    assert classify_reply("मुझे रुचि है") == "positive" and classify_reply("Arrêtez de m'écrire") == "negative"
