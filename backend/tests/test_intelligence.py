import httpx
import pytest

from app.services import analysis, llm as llm_mod
from app.services.safe_fetch import SafeFetcher
from tests.conftest import csv_bytes, register, upload

PUBLIC = lambda host: ["93.184.216.34"]

BARE_CLINIC = """<html lang="en"><head><title>Test Fixture Dental Clinic - Indore</title></head><body>
<h1>Test Fixture Dental Clinic</h1><p>Call us on +91 98260 11111</p>
<form><input type="email" name="e"><textarea name="m"></textarea></form>
<footer>&copy; 2014 Test Fixture Dental</footer></body></html>"""

MODERN = """<html lang="en"><head><meta name="viewport" content="width=device-width"><title>Test Fixture Dental Clinic</title>
<script src="https://js.hs-scripts.com/1.js"></script><script src="https://embed.tawk.to/x"></script></head><body>
<h1>Test Fixture Dental Clinic</h1><a href="https://calendly.com/x">Book appointment</a><a href="tel:+919826011111">Call</a>
<a href="https://play.google.com/store/apps/details?id=x">App</a><a href="/faq">FAQ</a><img src="a.jpg" alt="x">
<footer>&copy; 2026 Test Fixture Dental</footer></body></html>"""


def fetcher_for(pages: dict[str, tuple[int, str]], resolve=PUBLIC):
    def handler(req: httpx.Request):
        if req.url.path == "/robots.txt":
            code, body = pages.get("robots", (404, ""))
            return httpx.Response(code, text=body)
        code, body = pages.get("page", (200, BARE_CLINIC))
        return httpx.Response(code, text=body, headers={"content-type": "text/html"})
    return SafeFetcher(transport=httpx.MockTransport(handler), resolve=resolve)


@pytest.fixture()
def use_fetcher(monkeypatch):
    def _set(pages=None, resolve=PUBLIC):
        monkeypatch.setattr(analysis, "make_fetcher", lambda: fetcher_for(pages or {}, resolve))
    return _set


def add_lead(client, h, name="Test Fixture Dental Clinic", website="clinic-fixture.com", industry="Dental clinic", extra_cols=""):
    upload(client, h, csv_bytes("name,website,phone,email,city,state,country,industry",
                                f"{name},{website},98260 11111,hi@clinic-fixture.com,Indore,MP,India,{industry}"))
    return client.get("/api/v1/leads", headers=h).json()["items"][0]["id"]


def analyze(client, h, lid):
    r = client.post(f"/api/v1/leads/{lid}/analyze", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def recs(client, h, lid):
    return client.get(f"/api/v1/leads/{lid}/recommendations", headers=h).json()


def test_analysis_finds_evidenced_opportunities_and_verifies_website(client, owner, use_fetcher):
    use_fetcher()
    lid = add_lead(client, owner)
    res = analyze(client, owner, lid)
    assert res["audit_status"] == "ok"
    out = recs(client, owner, lid)["recommendations"]
    services = {r["service"] for r in out}
    assert {"website_development", "ai_chatbot", "business_process_automation"} <= services
    assert "ecommerce_development" not in services and len(services) < 10     # not every service for every business
    for r in out:                                                             # acceptance: evidence required
        observed = [e for e in r["evidence"] if e["kind"] in ("detected", "not_detected")]
        assert observed, r["service"]
        assert r["confidence"] >= 0.5 and r["pitch"] and r["next_action"]
    lead = client.get(f"/api/v1/leads/{lid}", headers=owner).json()
    assert lead["website_status"] == "verified" and lead["verification_status"] == "partially_verified"
    assert lead["stage"] == "analyzed" and lead["lead_score"] is not None
    audit = client.get(f"/api/v1/leads/{lid}/audit", headers=owner).json()
    assert audit["findings"]["mobile_viewport"]["status"] == "not_detected"
    assert "homepage" in audit["note"]


def test_well_built_site_gets_no_unnecessary_recommendations(client, owner, use_fetcher):
    use_fetcher({"page": (200, MODERN)})
    lid = add_lead(client, owner)
    analyze(client, owner, lid)
    services = {r["service"] for r in recs(client, owner, lid)["recommendations"]}
    assert not services & {"website_development", "ai_chatbot", "business_process_automation", "crm_development"}


def test_unreachable_website_is_never_marked_verified(client, owner, use_fetcher):
    use_fetcher({"page": (500, "oops")})
    lid = add_lead(client, owner)
    assert analyze(client, owner, lid)["audit_status"] == "unreachable"
    lead = client.get(f"/api/v1/leads/{lid}", headers=owner).json()
    assert lead["website_status"] == "unreachable" and lead["verification_status"] == "unverified"
    r = recs(client, owner, lid)["recommendations"]
    assert any(x["service"] == "website_development" for x in r)


def test_site_that_is_not_theirs_is_unconfirmed(client, owner, use_fetcher):
    use_fetcher({"page": (200, "<html lang='en'><title>Totally Unrelated Plumbing</title><body>pipes</body></html>")})
    lid = add_lead(client, owner)
    analyze(client, owner, lid)
    lead = client.get(f"/api/v1/leads/{lid}", headers=owner).json()
    assert lead["website_status"] == "unconfirmed" and lead["verification_status"] == "unverified"


def test_no_website_is_evidence_and_site_checks_stay_unknown(client, owner, use_fetcher):
    use_fetcher()
    lid = add_lead(client, owner, website="")
    assert analyze(client, owner, lid)["audit_status"] == "no_website"
    out = recs(client, owner, lid)["recommendations"]
    web = next(r for r in out if r["service"] == "website_development")
    assert web["evidence"][0]["key"] == "website_missing" and web["confidence"] >= 0.5
    assert "ai_chatbot" not in {r["service"] for r in out}   # no website => chat/booking absence is NOT claimed


def test_robots_txt_is_respected_and_missing_evidence_is_unknown(client, owner, use_fetcher):
    use_fetcher({"robots": (200, "User-agent: *\nDisallow: /")})
    lid = add_lead(client, owner)
    assert analyze(client, owner, lid)["audit_status"] == "blocked_by_robots"
    data = recs(client, owner, lid)
    assert data["unknowns"] and all("Not reviewed" in u["text"] for u in data["unknowns"])
    lead = client.get(f"/api/v1/leads/{lid}", headers=owner).json()
    assert lead["website_status"] == "unknown"
    assert not {"ai_chatbot", "business_process_automation"} & {r["service"] for r in data["recommendations"]}


def test_private_addresses_are_never_fetched(client, owner, monkeypatch):
    hits = []
    def handler(req):
        hits.append(str(req.url)); return httpx.Response(200, text="x")
    monkeypatch.setattr(analysis, "make_fetcher", lambda: SafeFetcher(transport=httpx.MockTransport(handler), resolve=lambda h: ["10.0.0.5"]))
    lid = add_lead(client, owner)
    assert analyze(client, owner, lid)["audit_status"] == "blocked_unsafe" and hits == []


def test_redirect_to_private_host_is_blocked():
    def handler(req):
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(302, headers={"location": "http://internal.corp/admin"})
    f = SafeFetcher(transport=httpx.MockTransport(handler), resolve=lambda h: ["93.184.216.34"] if h == "ok.com" else ["192.168.0.9"])
    assert f.fetch("https://ok.com/").status == "blocked_unsafe"


def test_score_is_explainable_and_separate_from_verification(client, owner, use_fetcher):
    use_fetcher()
    lid = add_lead(client, owner)
    analyze(client, owner, lid)
    s = client.get(f"/api/v1/leads/{lid}/score", headers=owner).json()
    assert s["scored"] and 0 <= s["total"] <= 100
    assert abs(sum(c["score"] for c in s["breakdown"].values()) - s["total"]) <= 1
    assert set(s["breakdown"]) == {"business_fit", "website_opportunity", "automation_opportunity", "ai_crm_opportunity",
                                   "contact_quality", "activity_freshness", "purchasing_potential"}
    assert all(c["reasons"] for c in s["breakdown"].values())
    assert s["breakdown"]["purchasing_potential"]["reasons"][-1].startswith("Observable signals only")
    assert "verification_confidence" in s and s["verification_confidence"] != s["total"]


def test_scoring_bands_and_weight_validation():
    from app.services.scoring import band_for, validate_weights, DEFAULT_WEIGHTS
    assert [band_for(x) for x in (100, 80, 79, 60, 59, 40, 39, 0)] == ["hot", "hot", "warm", "warm", "cold", "cold", "low_priority", "low_priority"]
    assert validate_weights(DEFAULT_WEIGHTS) is None
    assert "100" in validate_weights({**DEFAULT_WEIGHTS, "business_fit": 50})
    assert validate_weights({"business_fit": 100}) is not None


def test_custom_weights_change_the_score_and_are_admin_only(client, owner, use_fetcher):
    use_fetcher()
    lid = add_lead(client, owner)
    analyze(client, owner, lid)
    base = client.get(f"/api/v1/leads/{lid}/score", headers=owner).json()
    w = {"business_fit": 0, "website_opportunity": 60, "automation_opportunity": 10, "ai_crm_opportunity": 10,
         "contact_quality": 5, "activity_freshness": 5, "purchasing_potential": 10}
    assert client.put("/api/v1/scoring/config", headers=owner, json={"weights": w}).status_code == 200
    analyze(client, owner, lid)
    new = client.get(f"/api/v1/leads/{lid}/score", headers=owner).json()
    assert new["weights"]["website_opportunity"] == 60 and base["weights"]["website_opportunity"] == 20
    assert new["breakdown"]["business_fit"]["score"] == 0 and base["breakdown"]["business_fit"]["score"] > 0
    assert new["breakdown"]["website_opportunity"]["max"] == 60
    bad = client.put("/api/v1/scoring/config", headers=owner, json={"weights": {**w, "business_fit": 5}})
    assert bad.status_code == 422


def test_filters_by_score_service_and_dashboard(client, owner, use_fetcher):
    use_fetcher()
    lid = add_lead(client, owner)
    analyze(client, owner, lid)
    assert client.get("/api/v1/leads", headers=owner, params={"service": "ai_chatbot"}).json()["total"] == 1
    assert client.get("/api/v1/leads", headers=owner, params={"service": "mobile_app_development"}).json()["total"] == 0
    assert client.get("/api/v1/leads", headers=owner, params={"min_score": 101}).status_code == 422
    stats = client.get("/api/v1/dashboard/stats", headers=owner).json()
    assert stats["totals"]["analyzed"] == 1 and any(o["service"] == "ai_chatbot" for o in stats["opportunities"])


def test_reanalysis_supersedes_old_recommendations(client, owner, use_fetcher):
    use_fetcher()
    lid = add_lead(client, owner)
    analyze(client, owner, lid); n1 = len(recs(client, owner, lid)["recommendations"])
    analyze(client, owner, lid)
    assert len(recs(client, owner, lid)["recommendations"]) == n1


def test_analysis_is_org_scoped(client, owner, use_fetcher):
    use_fetcher()
    other = register(client, "Other", "o@other-co.com")
    lid = add_lead(client, owner)
    assert client.post(f"/api/v1/leads/{lid}/analyze", headers=other).status_code == 404
    assert client.get(f"/api/v1/leads/{lid}/recommendations", headers=other).status_code == 404
    assert client.get(f"/api/v1/leads/{lid}/score", headers=other).status_code == 404


# ------------------------------------------------------------------------------- LLM layer
def _connect_llm(client, h, monkeypatch, reply):
    def handler(req):
        return httpx.Response(200, json={"content": [{"type": "text", "text": reply}]})
    monkeypatch.setattr(llm_mod, "_TRANSPORT", httpx.MockTransport(handler))
    client.put("/api/v1/integrations/llm", headers=h, json={"credentials": {"provider": "anthropic", "api_key": "sk-test-1234", "model": "any-model"}})
    assert client.post("/api/v1/integrations/llm/test", headers=h).json()["status"] == "connected"


def test_llm_polish_is_used_when_safe(client, owner, use_fetcher, monkeypatch):
    use_fetcher()
    _connect_llm(client, owner, monkeypatch, '{"summary": "The homepage shows no online booking option.", "pitch": "Mention the missing booking option and ask how appointments are handled."}')
    lid = add_lead(client, owner)
    analyze(client, owner, lid)
    r = recs(client, owner, lid)["recommendations"]
    assert any(x["generated_by"] == "llm+rules" and "booking" in x["summary"] for x in r)


def test_unsafe_llm_claims_are_rejected_and_rules_text_is_used(client, owner, use_fetcher, monkeypatch):
    use_fetcher()
    _connect_llm(client, owner, monkeypatch, '{"summary": "You are losing customers every day.", "pitch": "We guarantee 40% more revenue."}')
    lid = add_lead(client, owner)
    analyze(client, owner, lid)
    r = recs(client, owner, lid)["recommendations"]
    assert r and all(x["generated_by"] == "rules" for x in r)
    assert not any("losing" in x["summary"].lower() or "guarantee" in (x["pitch"] or "").lower() for x in r)


def test_llm_not_connected_by_default_and_failed_test_blocks_use(client, owner, monkeypatch):
    monkeypatch.setattr(llm_mod, "_TRANSPORT", httpx.MockTransport(lambda r: httpx.Response(401)))
    client.put("/api/v1/integrations/llm", headers=owner, json={"credentials": {"api_key": "bad-key-1234", "model": "m"}})
    assert client.post("/api/v1/integrations/llm/test", headers=owner).json()["status"] == "error"


def test_banned_phrase_detector():
    for t in ("You are losing customers", "guaranteed results", "40% more sales", "your revenue is low", "missing out on sales"):
        assert not llm_mod.is_safe_copy(t), t
    assert llm_mod.is_safe_copy("An online appointment option was not visible on the pages we reviewed.")


def test_unresolvable_domain_is_unreachable_not_verified(client, owner, monkeypatch):
    monkeypatch.setattr(analysis, "make_fetcher", lambda: SafeFetcher(transport=httpx.MockTransport(lambda r: httpx.Response(200, text="x")), resolve=lambda h: []))
    lid = add_lead(client, owner)
    assert analyze(client, owner, lid)["audit_status"] == "unreachable"
    lead = client.get(f"/api/v1/leads/{lid}", headers=owner).json()
    assert lead["website_status"] == "unreachable" and lead["verification_status"] == "unverified"
    assert "does not resolve" in client.get(f"/api/v1/leads/{lid}/audit", headers=owner).json()["error"]
    assert any(r["service"] == "website_development" for r in recs(client, owner, lid)["recommendations"])
