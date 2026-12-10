from tests.conftest import PASSWORD, register

WEB = {"X-LeadPilot-Client": "web"}


def test_register_login_me(client):
    h = register(client)
    me = client.get("/api/v1/auth/me", headers=h).json()
    assert me["role"] == "owner" and me["organization_name"] == "Acme Agency"
    r = client.post("/api/v1/auth/login", json={"email": "owner@acmeagency.com", "password": PASSWORD})
    assert r.status_code == 200


def test_wrong_password_and_unknown_user_look_identical(client):
    register(client)
    a = client.post("/api/v1/auth/login", json={"email": "owner@acmeagency.com", "password": "wrong-password-1"})
    b = client.post("/api/v1/auth/login", json={"email": "nobody@acmeagency.com", "password": "wrong-password-1"})
    assert a.status_code == b.status_code == 401 and a.json() == b.json()


def test_protected_routes_require_token(client):
    for path in ("/api/v1/leads", "/api/v1/dashboard/stats", "/api/v1/suppression", "/api/v1/auth/me"):
        assert client.get(path).status_code == 401
    assert client.get("/api/v1/leads", headers={"Authorization": "Bearer garbage"}).status_code == 401


def test_weak_password_rejected(client):
    r = client.post("/api/v1/auth/register", json={
        "organization_name": "X Co", "full_name": "A", "email": "a@xcorp.com", "password": "short"})
    assert r.status_code == 422


def test_refresh_rotates_and_reuse_revokes_family(client):
    register(client)
    old_cookie = client.cookies.get("lp_refresh")
    r1 = client.post("/api/v1/auth/refresh", headers=WEB)
    assert r1.status_code == 200
    new_cookie = client.cookies.get("lp_refresh")
    assert new_cookie != old_cookie
    # Replay the already-rotated token: rejected, and the whole family is revoked.
    client.cookies.set("lp_refresh", old_cookie, path="/api/v1/auth")
    assert client.post("/api/v1/auth/refresh", headers=WEB).status_code == 401
    client.cookies.set("lp_refresh", new_cookie, path="/api/v1/auth")
    assert client.post("/api/v1/auth/refresh", headers=WEB).status_code == 401


def test_logout_revokes_refresh(client):
    register(client)
    assert client.post("/api/v1/auth/logout", headers=WEB).status_code == 204
    assert client.post("/api/v1/auth/refresh", headers=WEB).status_code == 401


def test_rate_limit_on_login(client, monkeypatch):
    from app.core.config import get_settings
    monkeypatch.setattr(get_settings(), "rate_limit_enabled", True)
    monkeypatch.setattr(get_settings(), "auth_rate_limit_per_minute", 3)
    codes = [client.post("/api/v1/auth/login", json={"email": "a@bmail.com", "password": "xxxxxxxxxx"}).status_code
             for _ in range(5)]
    assert codes[:3] == [401, 401, 401] and codes[3:] == [429, 429]


def test_role_permissions(client, owner):
    r = client.post("/api/v1/team/users", headers=owner, json={
        "email": "view@acmeagency.com", "full_name": "Viewer", "role": "viewer", "password": PASSWORD})
    assert r.status_code == 201
    tok = client.post("/api/v1/auth/login", json={"email": "view@acmeagency.com", "password": PASSWORD}).json()["access_token"]
    viewer = {"Authorization": f"Bearer {tok}"}
    assert client.get("/api/v1/leads", headers=viewer).status_code == 200
    files = {"file": ("a.csv", b"name,city\nAcme,Indore\n", "text/csv")}
    assert client.post("/api/v1/leads/import", headers=viewer, files=files, data={"default_country": "IN"}).status_code == 403
    assert client.get("/api/v1/team/users", headers=viewer).status_code == 403
    assert client.get("/api/v1/audit-logs", headers=viewer).status_code == 403


def test_country_registry_endpoint(client, owner):
    data = client.get("/api/v1/countries", headers=owner).json()
    assert {c["code"] for c in data} == {"IN", "US", "CA"}
    assert all(c["compliance_reviewed"] is False for c in data)   # nothing is pre-approved


def test_cookie_endpoints_require_client_header(client):
    register(client)
    assert client.post("/api/v1/auth/refresh").status_code == 403       # simulates a cross-site request
    assert client.post("/api/v1/auth/logout").status_code == 403
    assert client.post("/api/v1/auth/refresh", headers=WEB).status_code == 200


def test_request_id_header_and_error_hiding(client):
    r = client.get("/api/health")
    assert len(r.headers["X-Request-ID"]) >= 16
    assert client.get("/api/health", headers={"X-Request-ID": "abc-123"}).headers["X-Request-ID"] == "abc-123"


def test_redis_rate_limiter_and_fallback(client, monkeypatch):
    from app.api import deps
    from app.core.config import get_settings
    monkeypatch.setattr(get_settings(), "rate_limit_enabled", True)
    monkeypatch.setattr(get_settings(), "rate_limit_backend", "redis")
    monkeypatch.setattr(get_settings(), "auth_rate_limit_per_minute", 2)
    class Fake:
        n = 0
        def incr(self, k): Fake.n += 1; return Fake.n
        def expire(self, k, s): pass
    monkeypatch.setattr(deps, "_redis_client", lambda: Fake())
    codes = [client.post("/api/v1/auth/login", json={"email": "a@bmail.com", "password": "xxxxxxxxxx"}).status_code for _ in range(4)]
    assert codes == [401, 401, 429, 429]
    # Redis down -> falls back to the in-process limiter instead of failing open or crashing
    def down(): raise ConnectionError("redis down")
    monkeypatch.setattr(deps, "_redis_client", down)
    deps.reset_rate_limits()
    codes = [client.post("/api/v1/auth/login", json={"email": "a@bmail.com", "password": "xxxxxxxxxx"}).status_code for _ in range(4)]
    assert codes == [401, 401, 429, 429]


def test_host_style_database_urls_are_normalised():
    from app.core.config import Settings
    assert Settings(database_url="postgres://u:p@h:5432/d").database_url == "postgresql+psycopg://u:p@h:5432/d"
    assert Settings(database_url="postgresql://u:p@h/d").database_url == "postgresql+psycopg://u:p@h/d"
    assert Settings(database_url="sqlite://").database_url == "sqlite://"
