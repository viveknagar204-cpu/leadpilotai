import json

import httpx
import pytest

from app.connectors.google_places import GooglePlacesClient
from app.core.crypto import decrypt_json
from app.models import ApiUsage, Business, Integration
from tests.conftest import register

PLACE = {
    "id": "place-1", "displayName": {"text": "Test Fixture Dental"}, "formattedAddress": "1 Fixture Rd, Indore",
    "addressComponents": [{"longText": "Indore", "types": ["locality"]},
                          {"longText": "Madhya Pradesh", "types": ["administrative_area_level_1"]},
                          {"longText": "452001", "types": ["postal_code"]}],
    "location": {"latitude": 22.7, "longitude": 75.8}, "websiteUri": "https://fixture-dental.com",
    "internationalPhoneNumber": "+91 98260 11111", "businessStatus": "OPERATIONAL",
    "googleMapsUri": "https://maps.google.com/?cid=1", "primaryTypeDisplayName": {"text": "Dental clinic"},
}


def mock_client(handler):
    transport = httpx.MockTransport(handler)
    return lambda api_key: GooglePlacesClient(api_key, transport=transport)


def connect(client, h, monkeypatch, handler=None):
    from app.services import discovery
    monkeypatch.setattr(discovery, "make_client", mock_client(handler or (lambda r: httpx.Response(200, json={"places": [PLACE]}))))
    client.put("/api/v1/integrations/google_places", headers=h, json={"credentials": {"api_key": "AIza-test-key-1234"}})
    return client.post("/api/v1/integrations/google_places/test", headers=h)


def campaign(client, h, **kw):
    body = {"name": "Indore dental", "country_code": "IN", "cities": ["Indore"], "states": ["Madhya Pradesh"],
            "industries": ["dental clinic"], **kw}
    r = client.post("/api/v1/campaigns", headers=h, json=body)
    assert r.status_code == 201, r.text
    return r.json()


def test_credentials_are_encrypted_and_never_returned(client, owner, session_factory):
    r = client.put("/api/v1/integrations/google_places", headers=owner, json={"credentials": {"api_key": "AIza-secret-9876"}})
    assert r.json()["status"] == "configured"            # not connected until tested
    assert "AIza-secret-9876" not in json.dumps(client.get("/api/v1/integrations", headers=owner).json())
    with session_factory() as s:
        row = s.query(Integration).one()
        assert "AIza" not in row.encrypted_credentials
        assert decrypt_json(row.encrypted_credentials)["api_key"] == "AIza-secret-9876"


def test_disconnected_discovery_fails_and_creates_nothing(client, owner, session_factory):
    c = campaign(client, owner)
    j = client.post("/api/v1/discovery/start", headers=owner, json={"campaign_id": c["id"]}).json()
    assert j["status"] == "failed" and "not connected" in j["error"]
    assert client.get("/api/v1/leads", headers=owner).json()["total"] == 0
    with session_factory() as s:
        assert s.query(ApiUsage).filter_by(status="skipped").count() == 1


def test_failed_connection_test_does_not_mark_connected(client, owner, monkeypatch):
    r = connect(client, owner, monkeypatch, lambda req: httpx.Response(403, json={"error": {"message": "API key invalid"}}))
    assert r.json()["status"] == "error" and "403" in r.json()["last_error"]


def test_discovery_creates_verified_leads_with_provenance(client, owner, monkeypatch, session_factory):
    assert connect(client, owner, monkeypatch).json()["status"] == "connected"
    c = campaign(client, owner)
    j = client.post("/api/v1/discovery/start", headers=owner, json={"campaign_id": c["id"]}).json()
    assert j["status"] == "completed" and j["stats"]["created"] == 1
    lead = client.get("/api/v1/leads", headers=owner).json()["items"][0]
    assert lead["verification_status"] == "business_verified" and lead["city"] == "Indore"
    d = client.get(f"/api/v1/leads/{lead['id']}", headers=owner).json()
    assert d["sources"][0]["source_type"] == "google_places" and d["sources"][0]["source_url"].startswith("https://maps")
    assert d["contacts"][0]["value"] == "+919826011111"
    # re-run: same place_id merges, no duplicate
    j2 = client.post("/api/v1/discovery/start", headers=owner, json={"campaign_id": c["id"]}).json()
    assert j2["stats"]["merged"] == 1 and client.get("/api/v1/leads", headers=owner).json()["total"] == 1
    with session_factory() as s:
        assert s.query(ApiUsage).filter_by(provider="google_places", status="ok").count() >= 3  # test + 2 jobs


def test_closed_business_is_not_marked_verified(client, owner, monkeypatch):
    closed = {**PLACE, "businessStatus": "CLOSED_PERMANENTLY"}
    connect(client, owner, monkeypatch, lambda r: httpx.Response(200, json={"places": [closed]}))
    c = campaign(client, owner)
    client.post("/api/v1/discovery/start", headers=owner, json={"campaign_id": c["id"]})
    assert client.get("/api/v1/leads", headers=owner).json()["items"][0]["verification_status"] == "invalid"


def test_api_failure_never_creates_fake_records(client, owner, monkeypatch):
    calls = {"n": 0}
    def handler(req):
        calls["n"] += 1
        return httpx.Response(200, json={"places": [PLACE]}) if calls["n"] == 1 else httpx.Response(500)
    connect(client, owner, monkeypatch, lambda r: httpx.Response(200, json={"places": []}))
    from app.services import discovery
    monkeypatch.setattr(discovery, "make_client", mock_client(lambda r: httpx.Response(500, json={})))
    c = campaign(client, owner, cities=["Indore", "Bhopal"])
    j = client.post("/api/v1/discovery/start", headers=owner, json={"campaign_id": c["id"]}).json()
    assert j["status"] == "failed" and client.get("/api/v1/leads", headers=owner).json()["total"] == 0


def test_incomplete_provider_rows_are_skipped(client, owner, monkeypatch):
    connect(client, owner, monkeypatch, lambda r: httpx.Response(200, json={"places": [{"id": "x"}, {"displayName": {"text": "No ID"}}, PLACE]}))
    c = campaign(client, owner)
    j = client.post("/api/v1/discovery/start", headers=owner, json={"campaign_id": c["id"]}).json()
    assert j["stats"]["created"] == 1 and j["stats"]["failed"] == 2


def test_query_building_and_validation(client, owner):
    c = campaign(client, owner, cities=["Indore", "Bhopal"], industries=["dental clinic", "cafe"])
    jobs = client.get("/api/v1/discovery/jobs", headers=owner).json()
    assert jobs == []
    bad = client.post("/api/v1/campaigns", headers=owner, json={"name": "x1", "country_code": "ZZ"})
    assert bad.status_code == 422
    from app.models import DiscoveryCampaign
    from app.services.discovery import build_queries
    obj = DiscoveryCampaign(country_code="IN", states=["Madhya Pradesh"], cities=["Indore", "Bhopal"],
                            industries=["dental clinic", "cafe"], keywords=[], postal_codes=[])
    assert len(build_queries(obj)) == 4 and "dental clinic in Indore, Madhya Pradesh, India" in build_queries(obj)


def test_integrations_admin_only_and_org_scoped(client, owner, monkeypatch):
    other = register(client, "Other", "o@other-co.com")
    client.put("/api/v1/integrations/google_places", headers=owner, json={"credentials": {"api_key": "AIza-aaaaaaaa"}})
    statuses = {i["provider"]: i["status"] for i in client.get("/api/v1/integrations", headers=other).json()}
    assert statuses["google_places"] == "disconnected"
    c = campaign(client, owner)
    assert client.post("/api/v1/discovery/start", headers=other, json={"campaign_id": c["id"]}).status_code == 404


def test_email_verification_and_outdating(client, owner, session_factory):
    from tests.conftest import csv_bytes, upload
    upload(client, owner, csv_bytes("name,email,city,country", "A Co,info@good-domain.com,X,IN", "B Co,hi@dead-domain.com,X,IN",
                                    "C Co,hi@flaky-domain.com,X,IN"))
    from app.services.verification import verify_email_contacts, mark_outdated
    from app.models import Organization, BusinessContact
    with session_factory() as s:
        org = s.query(Organization).one()
        res = verify_email_contacts(s, org.id, resolver=lambda d: {"good-domain.com": True, "dead-domain.com": False}.get(d))
        assert res == {"checked": 3, "verified": 1, "invalid": 1, "inconclusive": 1}
        assert {c.value: c.verification_status for c in s.query(BusinessContact)}["hi@flaky-domain.com"] == "unverified"
        from datetime import datetime, timedelta, timezone
        b = s.query(Business).first(); b.verification_status = "business_verified"
        b.last_verified_at = datetime.now(timezone.utc) - timedelta(days=400); s.commit()
        assert mark_outdated(s, org.id) == 1
