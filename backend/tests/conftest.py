import os

os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("DATABASE_URL", "sqlite://")
os.environ.setdefault("RATE_LIMIT_ENABLED", "false")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.deps import reset_rate_limits
from app.core.db import Base, get_db
from app.main import app as fastapi_app
from app import models as _models  # noqa: F401


@pytest.fixture()
def session_factory():
    pg = os.environ.get("TEST_DATABASE_URL")  # optional: run the whole suite on PostgreSQL
    if pg:
        engine = create_engine(pg)
        Base.metadata.drop_all(engine)
    else:
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    yield sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    if pg:
        Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture()
def db(session_factory):
    s = session_factory()
    yield s
    s.close()


@pytest.fixture()
def client(session_factory):
    def _get_db():
        s = session_factory()
        try:
            yield s
        finally:
            s.close()
    fastapi_app.dependency_overrides[get_db] = _get_db
    reset_rate_limits()
    with TestClient(fastapi_app) as c:
        yield c
    fastapi_app.dependency_overrides.clear()


PASSWORD = "correct-horse-battery"


def register(client, org="Acme Agency", email="owner@acmeagency.com"):
    r = client.post("/api/v1/auth/register", json={
        "organization_name": org, "full_name": "Owner", "email": email, "password": PASSWORD})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture()
def owner(client):
    return register(client)


def csv_bytes(header: str, *rows: str) -> bytes:
    return ("\n".join([header, *rows]) + "\n").encode()


def upload(client, headers, content: bytes, filename="leads.csv", country="IN"):
    data = {"default_country": country} if country else {}
    return client.post("/api/v1/leads/import", headers=headers, data=data,
                       files={"file": (filename, content, "text/csv")})
