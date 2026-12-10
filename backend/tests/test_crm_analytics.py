import csv
import io
from datetime import datetime, timedelta, timezone

from tests.conftest import PASSWORD, csv_bytes, register, upload


def mk_leads(client, h):
    upload(client, h, csv_bytes("name,website,city,state,country,industry,email",
                                "Alpha Dental,alpha-dental.com,Indore,MP,India,Dental clinic,a@alpha-dental.com",
                                "Beta Realty,beta-realty.ca,Toronto,ON,Canada,Real Estate,",
                                "=cmd|' /C calc'!A0,gamma.com,Pune,MH,India,Retail,"))
    return {l["name"]: l["id"] for l in client.get("/api/v1/leads", headers=h, params={"page_size": 50}).json()["items"]}


def add_member(client, owner, role, email):
    client.post("/api/v1/team/users", headers=owner, json={"email": email, "full_name": role.title(), "role": role, "password": PASSWORD})
    tok = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD}).json()["access_token"]
    return {"Authorization": f"Bearer {tok}"}, client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok}"}).json()["id"]


def test_pipeline_columns_and_stage_changes_logged(client, owner):
    ids = mk_leads(client, owner)
    pipe = client.get("/api/v1/crm/pipeline", headers=owner).json()["stages"]
    assert [s["stage"] for s in pipe][0] == "new" and next(s for s in pipe if s["stage"] == "discovered")["count"] == 3
    client.patch(f"/api/v1/leads/{ids['Alpha Dental']}", headers=owner, json={"stage": "qualified"})
    acts = client.get("/api/v1/crm/activities", headers=owner, params={"lead_id": ids["Alpha Dental"]}).json()
    assert acts[0]["kind"] == "stage_change" and "qualified" in acts[0]["summary"]


def test_deals_use_country_currency_and_close_the_lead(client, owner):
    ids = mk_leads(client, owner)
    d1 = client.post("/api/v1/crm/deals", headers=owner, json={"lead_id": ids["Alpha Dental"], "title": "Website", "service": "website_development", "value": 100000, "probability": 50}).json()
    d2 = client.post("/api/v1/crm/deals", headers=owner, json={"lead_id": ids["Beta Realty"], "title": "CRM", "service": "crm_development", "value": 8000}).json()
    assert d1["currency"] == "INR" and d2["currency"] == "CAD" and d1["expected_revenue"] == 50000
    won = client.patch(f"/api/v1/crm/deals/{d1['id']}", headers=owner, json={"status": "won"}).json()
    assert won["status"] == "won" and won["expected_revenue"] == 100000
    assert client.get(f"/api/v1/leads/{ids['Alpha Dental']}", headers=owner).json()["stage"] == "won"
    rep = client.get("/api/v1/analytics/reports", headers=owner).json()
    assert rep["revenue_by_country"] == [{"country": "IN", "currency": "INR", "deals": 1, "revenue": 100000.0}]   # currencies never mixed
    assert rep["revenue_by_service"][0]["service"] == "website_development"
    assert rep["conversion"]["deal_conversion_pct"] == 100.0


def test_tasks_overdue_assignment_notifications_and_membership(client, owner):
    ids = mk_leads(client, owner)
    sales, sales_id = add_member(client, owner, "sales", "s@acmeagency.com")
    past = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    t = client.post("/api/v1/crm/tasks", headers=owner, json={"title": "Call Alpha", "lead_id": ids["Alpha Dental"], "assignee_id": sales_id, "due_at": past}).json()
    assert t["overdue"] is True
    n = client.get("/api/v1/notifications", headers=sales).json()
    assert n["unread"] == 1 and n["overdue_tasks"] == 1 and "assigned you" in n["items"][0]["title"]
    assert client.patch(f"/api/v1/crm/tasks/{t['id']}", headers=sales).json()["status"] == "done"
    assert client.get("/api/v1/notifications", headers=sales).json()["overdue_tasks"] == 0
    other = register(client, "Other", "o@other-co.com")
    other_id = client.get("/api/v1/auth/me", headers=other).json()["id"]
    assert client.post("/api/v1/crm/tasks", headers=owner, json={"title": "x", "assignee_id": other_id}).status_code == 422


def test_crm_is_org_scoped(client, owner):
    ids = mk_leads(client, owner)
    other = register(client, "Other", "o@other-co.com")
    assert client.post("/api/v1/crm/deals", headers=other, json={"lead_id": ids["Alpha Dental"], "title": "x"}).status_code == 404
    assert client.post("/api/v1/crm/activities", headers=other, json={"lead_id": ids["Alpha Dental"], "kind": "note", "summary": "x"}).status_code == 404
    d = client.post("/api/v1/crm/deals", headers=owner, json={"lead_id": ids["Alpha Dental"], "title": "x"}).json()
    assert client.patch(f"/api/v1/crm/deals/{d['id']}", headers=other, json={"status": "won"}).status_code == 404
    assert client.get("/api/v1/crm/deals", headers=other).json() == []


def test_reports_are_real_and_none_when_nothing_to_measure(client, owner):
    rep = client.get("/api/v1/analytics/reports", headers=owner).json()
    assert rep["total_leads"] == 0 and rep["rates"]["verification_pct"] is None and rep["outreach"]["reply_rate_pct"] is None
    mk_leads(client, owner)
    rep = client.get("/api/v1/analytics/reports", headers=owner).json()
    assert rep["total_leads"] == 3 and {c["label"] for c in rep["leads_by_country"]} == {"IN", "CA"}
    assert rep["rates"]["verification_pct"] == 0.0 and rep["rates"]["contact_eligibility_pct"] == 0.0


def test_export_permissions_audit_and_formula_injection_defence(client, owner):
    mk_leads(client, owner)
    sales, _ = add_member(client, owner, "sales", "s@acmeagency.com")
    viewer, _ = add_member(client, owner, "viewer", "v@acmeagency.com")
    assert client.get("/api/v1/exports/leads", headers=sales).status_code == 403
    assert client.get("/api/v1/exports/leads", headers=viewer).status_code == 403
    r = client.get("/api/v1/exports/leads", headers=owner, params={"country": "IN"})
    rows = list(csv.reader(io.StringIO(r.text)))
    assert len(rows) == 3 and rows[0][0] == "Business"
    evil = next(x for x in rows if "cmd" in x[0])
    assert evil[0].startswith("'=")                      # neutralised, would otherwise execute in Excel
    x = client.get("/api/v1/exports/leads", headers=owner, params={"format": "xlsx"})
    assert x.status_code == 200 and x.content[:2] == b"PK"
    logs = client.get("/api/v1/audit-logs", headers=owner, params={"action": "export.leads"}).json()["items"]
    assert len(logs) == 2 and logs[0]["changes"]["rows"] >= 2
