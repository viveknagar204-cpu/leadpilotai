import io

from openpyxl import Workbook

from tests.conftest import csv_bytes, register, upload

H = "name,website,phone,email,city,state,country,industry"


def leads(client, h, **params):
    return client.get("/api/v1/leads", headers=h, params=params).json()


def test_import_creates_leads_with_provenance_and_never_verifies(client, owner):
    r = upload(client, owner, csv_bytes(
        H, "ABC Dental Clinic,abcdental.com,98765 43210,info@abcdental.com,Indore,MP,India,Dental Clinics"))
    assert r.status_code == 201 and r.json()["created"] == 1
    lead = leads(client, owner)["items"][0]
    assert lead["verification_status"] == "unverified" and lead["website_status"] == "unknown"
    detail = client.get(f"/api/v1/leads/{lead['id']}", headers=owner).json()
    src = detail["sources"][0]
    assert src["source_type"] == "csv_import" and src["source_name"] == "leads.csv" and src["collected_at"]
    assert detail["contacts"][0]["verification_status"] == "unverified"


def test_duplicate_rows_in_same_file_do_not_create_duplicates(client, owner):
    r = upload(client, owner, csv_bytes(
        H,
        "ABC Dental Clinic,abcdental.com,,,Indore,MP,India,Dental",
        "ABC Dental Clinic Pvt Ltd,https://www.abcdental.com/contact,,info@abcdental.com,Indore,MP,India,",
        "Abc Dental Clinic,,,,Indore,MP,India,"))
    body = r.json()
    assert (body["created"], body["merged"]) == (1, 2)
    page = leads(client, owner)
    assert page["total"] == 1
    # merged rows still add provenance, and fill missing data without overwriting
    detail = client.get(f"/api/v1/leads/{page['items'][0]['id']}", headers=owner).json()
    assert len(detail["sources"]) == 3 and detail["industry"] == "Dental"
    assert [c["value"] for c in detail["contacts"]] == ["info@abcdental.com"]


def test_reimporting_the_same_file_is_idempotent(client, owner):
    data = csv_bytes(H, "Zen Cafe,zencafe.in,,,Bhopal,MP,India,Restaurants",
                     "Spice Hub,,98765 43210,,Bhopal,MP,India,Restaurants")
    upload(client, owner, data)
    r = upload(client, owner, data)
    assert (r.json()["created"], r.json()["merged"]) == (0, 2)
    assert leads(client, owner)["total"] == 2


def test_phone_match_needs_similar_name_to_merge(client, owner):
    upload(client, owner, csv_bytes(H, "Alpha Clinic,,98765 43210,,Indore,MP,India,",
                                    "Totally Different Shop,,98765 43210,,Indore,MP,India,"))
    assert leads(client, owner)["total"] == 2   # shared phone alone is not enough to merge


def test_same_name_in_different_cities_is_not_a_duplicate(client, owner):
    upload(client, owner, csv_bytes(H, "Sunrise Dental,,,,Indore,MP,India,", "Sunrise Dental,,,,Bhopal,MP,India,"))
    assert leads(client, owner)["total"] == 2


def test_invalid_website_phone_email_are_dropped_not_invented(client, owner):
    r = upload(client, owner, csv_bytes(H, "Broken Data Co,not a url,12345,bad-email,Pune,MH,India,IT"))
    body = r.json()
    assert body["created"] == 1
    msgs = " ".join(i["message"] for i in body["issues"])
    assert "website" in msgs.lower() and "phone" in msgs.lower() and "email" in msgs.lower()
    lead = leads(client, owner)["items"][0]
    assert lead["website"] is None and lead["phone"] is None and lead["email"] is None
    assert lead["verification_status"] == "unverified" and lead["website_status"] != "verified"


def test_private_and_social_urls_are_not_stored_as_website(client, owner):
    upload(client, owner, csv_bytes(H, "Local Co,http://localhost:8000,,,Pune,MH,India,",
                                    "Social Co,facebook.com/socialco,,,Pune,MH,India,"))
    items = {l["name"]: l for l in leads(client, owner)["items"]}
    assert items["Local Co"]["website"] is None and items["Social Co"]["website"] is None
    detail = client.get(f"/api/v1/leads/{items['Social Co']['id']}", headers=owner).json()
    assert "facebook" in detail["social_profiles"]


def test_row_errors_do_not_create_records(client, owner):
    r = upload(client, owner, csv_bytes(H, ",x.com,,,Pune,MH,India,", "No Country Co,,,,Pune,MH,,"), country=None)
    body = r.json()
    assert body["created"] == 0 and body["failed"] == 2
    assert leads(client, owner)["total"] == 0


def test_unusable_files_are_rejected_wholesale(client, owner):
    assert upload(client, owner, b"", "e.csv").status_code == 422
    assert upload(client, owner, b"foo,bar\n1,2\n", "nohdr.csv").status_code == 422     # no name column
    assert upload(client, owner, b"x", "evil.exe").status_code == 422
    assert leads(client, owner)["total"] == 0


def test_row_limit(client, owner, monkeypatch):
    from app.core.config import get_settings
    monkeypatch.setattr(get_settings(), "max_import_rows", 2)
    r = upload(client, owner, csv_bytes("name,city", "A Co,X", "B Co,Y", "C Co,Z"))
    assert r.status_code == 422 and leads(client, owner)["total"] == 0


def test_xlsx_import_and_country_column(client, owner):
    wb = Workbook(); ws = wb.active
    ws.append(["Business Name", "Website", "City", "Country", "Phone"])
    ws.append(["Maple Dental", "mapledental.ca", "Toronto", "Canada", "(416) 555-0199"])
    ws.append(["Liberty Dental", "libertydental.com", "New York", "USA", "(212) 555-0147"])
    buf = io.BytesIO(); wb.save(buf)
    r = upload(client, owner, buf.getvalue(), "leads.xlsx", country=None)
    assert r.status_code == 201, r.text
    got = {l["name"]: l["country_code"] for l in leads(client, owner)["items"]}
    assert got == {"Maple Dental": "CA", "Liberty Dental": "US"}


def test_domain_uniqueness_is_enforced_by_the_database(db):
    import uuid
    import pytest
    from sqlalchemy.exc import IntegrityError
    from app.models import Business, Organization
    org = Organization(name="O", slug="o-1"); db.add(org); db.flush()
    db.add(Business(org_id=org.id, name="A", normalized_name="a", domain="same.com")); db.flush()
    db.add(Business(org_id=org.id, name="B", normalized_name="b", domain="same.com"))
    with pytest.raises(IntegrityError):
        db.flush()


def test_filters_search_and_pagination(client, owner):
    upload(client, owner, csv_bytes(
        H,
        "A Dental,adental.com,98765 43210,a@adental.com,Indore,MP,India,Dental",
        "B Cafe,,,,Indore,MP,India,Restaurants",
        "C Cafe,ccafe.in,,,Bhopal,MP,India,Restaurants",
        "D Law,dlaw.com,(212) 555-0147,,New York,NY,USA,Legal"))
    assert leads(client, owner, country="IN")["total"] == 3
    assert leads(client, owner, country="IN", city="Indore")["total"] == 2
    assert leads(client, owner, industry="restaurants", has_website=False)["total"] == 1
    assert leads(client, owner, has_phone=True)["total"] == 2
    assert leads(client, owner, has_email=True)["total"] == 1
    assert leads(client, owner, q="law")["total"] == 1
    assert leads(client, owner, verification_status="business_verified")["total"] == 0
    p = leads(client, owner, page=2, page_size=3)
    assert p["total"] == 4 and len(p["items"]) == 1
    assert client.get("/api/v1/leads", headers=owner, params={"verification_status": "bogus"}).status_code == 422
    facets = client.get("/api/v1/leads/facets", headers=owner).json()
    assert facets["countries"] == ["IN", "US"] and "Indore" in facets["cities"]
