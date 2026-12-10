from tests.conftest import csv_bytes, register, upload

H = "name,website,city,country"


def test_organizations_cannot_see_or_touch_each_others_leads(client):
    a = register(client, "Org A", "a@orga-corp.com")
    b = register(client, "Org B", "b@orgb-corp.com")
    upload(client, a, csv_bytes(H, "Secret Co,secret.com,Indore,India"))
    lead_id = client.get("/api/v1/leads", headers=a).json()["items"][0]["id"]

    assert client.get("/api/v1/leads", headers=b).json()["total"] == 0
    assert client.get(f"/api/v1/leads/{lead_id}", headers=b).status_code == 404
    assert client.patch(f"/api/v1/leads/{lead_id}", headers=b, json={"stage": "won"}).status_code == 404
    assert client.delete(f"/api/v1/leads/{lead_id}", headers=b).status_code == 404
    assert client.get("/api/v1/dashboard/stats", headers=b).json()["totals"]["unique_businesses"] == 0
    assert client.get("/api/v1/leads/facets", headers=b).json()["cities"] == []
    # still intact for A
    assert client.get(f"/api/v1/leads/{lead_id}", headers=a).status_code == 200


def test_same_business_in_two_orgs_stays_separate(client):
    a = register(client, "Org A", "a@orga-corp.com")
    b = register(client, "Org B", "b@orgb-corp.com")
    upload(client, a, csv_bytes(H, "Shared Co,shared.com,Indore,India"))
    r = upload(client, b, csv_bytes(H, "Shared Co,shared.com,Indore,India"))
    assert r.json()["created"] == 1 and r.json()["merged"] == 0


def test_cannot_assign_owner_from_another_org(client):
    a = register(client, "Org A", "a@orga-corp.com")
    b = register(client, "Org B", "b@orgb-corp.com")
    upload(client, a, csv_bytes(H, "Co,co.com,Indore,India"))
    lead_id = client.get("/api/v1/leads", headers=a).json()["items"][0]["id"]
    b_user = client.get("/api/v1/auth/me", headers=b).json()["id"]
    assert client.patch(f"/api/v1/leads/{lead_id}", headers=a, json={"owner_id": b_user}).status_code == 422


def test_actions_are_audited(client, owner):
    upload(client, owner, csv_bytes(H, "Audit Co,auditco.com,Indore,India"))
    lead_id = client.get("/api/v1/leads", headers=owner).json()["items"][0]["id"]
    client.patch(f"/api/v1/leads/{lead_id}", headers=owner, json={"stage": "qualified"})
    client.delete(f"/api/v1/leads/{lead_id}", headers=owner)
    logs = client.get("/api/v1/audit-logs", headers=owner, params={"page_size": 100}).json()["items"]
    actions = {l["action"] for l in logs}
    assert {"auth.register", "leads.import", "lead.updated", "lead.deleted"} <= actions
    upd = next(l for l in logs if l["action"] == "lead.updated")
    assert upd["changes"]["stage"] == {"from": "discovered", "to": "qualified"}


def test_soft_deleted_lead_disappears_and_domain_is_reusable(client, owner):
    upload(client, owner, csv_bytes(H, "Old Co,reuse.com,Indore,India"))
    lead_id = client.get("/api/v1/leads", headers=owner).json()["items"][0]["id"]
    client.delete(f"/api/v1/leads/{lead_id}", headers=owner)
    assert client.get("/api/v1/leads", headers=owner).json()["total"] == 0
    r = upload(client, owner, csv_bytes(H, "New Co,reuse.com,Indore,India"))
    assert r.json()["created"] == 1


def test_invalid_stage_rejected(client, owner):
    upload(client, owner, csv_bytes(H, "Co,co.com,Indore,India"))
    lead_id = client.get("/api/v1/leads", headers=owner).json()["items"][0]["id"]
    assert client.patch(f"/api/v1/leads/{lead_id}", headers=owner, json={"stage": "bogus"}).status_code == 422


def test_dashboard_is_empty_for_a_new_org_and_counts_real_data(client, owner):
    s = client.get("/api/v1/dashboard/stats", headers=owner).json()
    assert s["totals"]["unique_businesses"] == 0 and s["by_country"] == [] and s["by_industry"] == []
    upload(client, owner, csv_bytes("name,website,city,country,industry",
                                    "A,a.com,Indore,India,Dental", "A,a.com,Indore,India,Dental",
                                    "B,,Pune,India,Retail"))
    s = client.get("/api/v1/dashboard/stats", headers=owner).json()
    t = s["totals"]
    assert (t["total_discovered"], t["unique_businesses"]) == (3, 2)       # 3 source records, 2 unique
    assert (t["with_website"], t["without_website"]) == (1, 1)
    assert t["verified_businesses"] == 0 and t["contact_verified_businesses"] == 0
    assert s["by_country"] == [{"label": "IN", "count": 2}]
    assert s["by_source"] == [{"label": "csv_import", "count": 2}]
    # nothing in the payload that pretends modules we haven't built exist
    assert not any(k in s for k in ("hot_leads", "revenue", "meetings"))
