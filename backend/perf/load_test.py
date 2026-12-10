"""Seeds synthetic leads (clearly fake, perf-only) into a scratch PostgreSQL DB and times the hot endpoints.
Usage: PERF_DATABASE_URL=postgresql+psycopg://... python perf/load_test.py [N]"""
import os, random, statistics, sys, time, uuid
os.environ.setdefault("APP_ENV", "test"); os.environ["RATE_LIMIT_ENABLED"] = "false"
url = os.environ["PERF_DATABASE_URL"]; os.environ["DATABASE_URL"] = url
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from app.core.db import Base, get_db
from app.main import app
from app import models as M

N = int(sys.argv[1]) if len(sys.argv) > 1 else 20000
engine = create_engine(url); Base.metadata.drop_all(engine); Base.metadata.create_all(engine)
S = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
app.dependency_overrides[get_db] = lambda: (yield from (lambda: iter([S()]))())  # replaced below
def _db():
    s = S()
    try: yield s
    finally: s.close()
app.dependency_overrides[get_db] = _db

c = TestClient(app)
tok = c.post("/api/v1/auth/register", json={"organization_name": "Perf Org", "full_name": "P", "email": "p@perf-org.com", "password": "perf-password-123"}).json()["access_token"]
H = {"Authorization": f"Bearer {tok}"}
with S() as s:
    org = s.query(M.Organization).one().id
    industries = ["Dental clinic", "Restaurants", "Real Estate", "Retail", "Education", "IT Companies", "Manufacturing", "Legal"]
    cities = [("IN", "Indore", "MP"), ("IN", "Bhopal", "MP"), ("US", "Austin", "TX"), ("US", "Boston", "MA"), ("CA", "Toronto", "ON")]
    t0 = time.time(); biz, loc, con, src = [], [], [], []
    for i in range(N):
        bid = uuid.uuid4(); cc, city, st = random.choice(cities)
        score = random.randint(0, 100) if random.random() < 0.6 else None
        biz.append(dict(id=bid, org_id=org, name=f"PERF Business {i}", normalized_name=f"perf business {i}", industry=random.choice(industries),
                        domain=f"perf{i}.example-perf.com" if i % 3 else None, website=f"https://perf{i}.example-perf.com" if i % 3 else None,
                        verification_status=random.choice(["unverified", "business_verified", "partially_verified"]), website_status="unknown",
                        stage=random.choice(["discovered", "analyzed", "contacted", "interested"]), lead_score=score,
                        score_band=None if score is None else ("hot" if score >= 80 else "warm" if score >= 60 else "cold" if score >= 40 else "low_priority"),
                        social_profiles={}, first_discovered_at=M.utcnow(), created_at=M.utcnow(), updated_at=M.utcnow()))
        loc.append(dict(id=uuid.uuid4(), org_id=org, business_id=bid, city=city, city_normalized=city.lower(), state=st, country_code=cc, is_primary=True, created_at=M.utcnow(), updated_at=M.utcnow()))
        con.append(dict(id=uuid.uuid4(), org_id=org, business_id=bid, kind="phone", value=f"+1415555{i:05d}", normalized_value=f"+1415555{i:05d}", verification_status="unverified", created_at=M.utcnow(), updated_at=M.utcnow()))
        src.append(dict(id=uuid.uuid4(), org_id=org, business_id=bid, source_type="csv_import", source_name="perf", reliability="user_provided", collected_at=M.utcnow(), raw={}))
    for tbl, rows in ((M.Business, biz), (M.BusinessLocation, loc), (M.BusinessContact, con), (M.BusinessSource, src)):
        for k in range(0, len(rows), 5000):
            s.execute(tbl.__table__.insert(), rows[k:k + 5000])
    s.commit(); s.execute(text("ANALYZE")); s.commit()
    print(f"seeded {N} leads in {time.time()-t0:.1f}s")

def timeit(label, path, params=None, n=15):
    ts = []
    for _ in range(n):
        t = time.perf_counter(); r = c.get(path, headers=H, params=params); ts.append((time.perf_counter() - t) * 1000)
        assert r.status_code == 200, (label, r.status_code, r.text[:200])
    ts.sort(); print(f"{label:<34} p50={statistics.median(ts):7.1f}ms  p95={ts[int(len(ts)*.95)-1]:7.1f}ms")

timeit("GET /leads (page 1)", "/api/v1/leads")
timeit("GET /leads deep page (100)", "/api/v1/leads", {"page": 100, "page_size": 25})
timeit("GET /leads filters combined", "/api/v1/leads", {"country": "IN", "city": "Indore", "industry": "Dental clinic", "band": "hot", "has_website": "true"})
timeit("GET /leads search q=perf business 1", "/api/v1/leads", {"q": "business 1999"})
timeit("GET /leads sort by score", "/api/v1/leads", {"sort": "score"})
timeit("GET /leads/facets", "/api/v1/leads/facets")
timeit("GET /dashboard/stats", "/api/v1/dashboard/stats")
timeit("GET /crm/pipeline", "/api/v1/crm/pipeline")
timeit("GET /analytics/reports", "/api/v1/analytics/reports", n=8)
Base.metadata.drop_all(engine)
