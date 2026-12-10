import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import ADMIN, MANAGE, READ, Principal, client_ip, require_roles
from app.api.schemas import Page
from app.connectors.google_places import ConnectorError
from app.core.db import get_db
from app.countries.registry import COUNTRIES
from app.models import DiscoveryCampaign, DiscoveryJob
from app.services import discovery as disc
from app.services.api_usage import log_api_call
from app.services.audit import write_audit
from app.services.integrations import PROVIDERS, describe, get_credentials, get_integration, mark_test, save_credentials
from app.services.tasks import dispatch_discovery
from app.services.verification import mark_outdated, verify_email_contacts

router = APIRouter(tags=["discovery"])


def _clean_list(v: list[str], maxn: int = 20) -> list[str]:
    out = list(dict.fromkeys(x.strip() for x in v if x and x.strip()))
    if len(out) > maxn:
        raise ValueError(f"At most {maxn} entries allowed.")
    return [x[:120] for x in out]


class CampaignIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    country_code: str
    states: list[str] = []
    cities: list[str] = []
    postal_codes: list[str] = []
    industries: list[str] = []
    keywords: list[str] = []
    max_results_per_query: int = Field(20, ge=1, le=60)
    recurrence: str = Field("none", pattern="^(none|daily|weekly)$")

    @field_validator("country_code")
    @classmethod
    def _cc(cls, v):
        v = v.upper()
        if v not in COUNTRIES:
            raise ValueError("Unsupported country.")
        return v

    @field_validator("states", "cities", "postal_codes", "industries", "keywords")
    @classmethod
    def _lists(cls, v):
        return _clean_list(v)


class CampaignOut(BaseModel):
    id: uuid.UUID
    name: str
    country_code: str
    states: list[str]
    cities: list[str]
    postal_codes: list[str]
    industries: list[str]
    keywords: list[str]
    max_results_per_query: int
    recurrence: str
    status: str
    last_run_at: datetime | None
    model_config = {"from_attributes": True}


class JobOut(BaseModel):
    id: uuid.UUID
    campaign_id: uuid.UUID
    status: str
    queries: list[str]
    stats: dict
    error: str | None
    started_at: datetime | None
    finished_at: datetime | None
    model_config = {"from_attributes": True}


def _campaign(db, org_id, cid) -> DiscoveryCampaign:
    c = db.scalar(select(DiscoveryCampaign).where(DiscoveryCampaign.id == cid, DiscoveryCampaign.org_id == org_id,
                                                  DiscoveryCampaign.deleted_at.is_(None)))
    if not c:
        raise HTTPException(404, "Campaign not found.")
    return c


@router.post("/campaigns", response_model=CampaignOut, status_code=201)
def create_campaign(body: CampaignIn, request: Request, p: Principal = Depends(require_roles(*MANAGE)),
                    db: Session = Depends(get_db)):
    c = DiscoveryCampaign(org_id=p.org_id, created_by=p.user.id, **body.model_dump())
    db.add(c)
    db.flush()
    write_audit(db, org_id=p.org_id, user_id=p.user.id, action="campaign.created", entity_type="discovery_campaign",
                entity_id=c.id, changes={"name": c.name, "country": c.country_code}, ip=client_ip(request))
    db.commit()
    return c


@router.get("/campaigns", response_model=list[CampaignOut])
def list_campaigns(p: Principal = Depends(require_roles(*READ)), db: Session = Depends(get_db)):
    return db.scalars(select(DiscoveryCampaign).where(
        DiscoveryCampaign.org_id == p.org_id, DiscoveryCampaign.deleted_at.is_(None))
        .order_by(DiscoveryCampaign.created_at.desc())).all()


@router.patch("/campaigns/{cid}", response_model=CampaignOut)
def set_campaign_status(cid: uuid.UUID, status: str = Query(pattern="^(active|paused)$"),
                        p: Principal = Depends(require_roles(*MANAGE)), db: Session = Depends(get_db)):
    c = _campaign(db, p.org_id, cid)
    c.status = status
    db.commit()
    return c


class StartIn(BaseModel):
    campaign_id: uuid.UUID


@router.post("/discovery/start", response_model=JobOut, status_code=202)
def start_discovery(body: StartIn, p: Principal = Depends(require_roles(*MANAGE)), db: Session = Depends(get_db)):
    c = _campaign(db, p.org_id, body.campaign_id)
    if c.status != "active":
        raise HTTPException(409, "Campaign is paused.")
    job = disc.create_job(db, c, p.user.id)
    db.commit()
    dispatch_discovery(db, job.id)
    db.refresh(job)
    return job


@router.get("/discovery/jobs", response_model=list[JobOut])
def list_jobs(p: Principal = Depends(require_roles(*READ)), db: Session = Depends(get_db),
              campaign_id: uuid.UUID | None = None):
    q = select(DiscoveryJob).where(DiscoveryJob.org_id == p.org_id)
    if campaign_id:
        q = q.where(DiscoveryJob.campaign_id == campaign_id)
    return db.scalars(q.order_by(DiscoveryJob.created_at.desc()).limit(50)).all()


@router.get("/discovery/jobs/{job_id}", response_model=JobOut)
def get_job(job_id: uuid.UUID, p: Principal = Depends(require_roles(*READ)), db: Session = Depends(get_db)):
    j = db.scalar(select(DiscoveryJob).where(DiscoveryJob.id == job_id, DiscoveryJob.org_id == p.org_id))
    if not j:
        raise HTTPException(404, "Job not found.")
    return j


# ----------------------------------------------------------------------------- integrations
class CredsIn(BaseModel):
    credentials: dict[str, str]


@router.get("/integrations")
def list_integrations(p: Principal = Depends(require_roles(*ADMIN)), db: Session = Depends(get_db)):
    return [describe(get_integration(db, p.org_id, k), k) for k in PROVIDERS]


@router.put("/integrations/{provider}")
def put_integration(provider: str, body: CredsIn, request: Request, p: Principal = Depends(require_roles(*ADMIN)),
                    db: Session = Depends(get_db)):
    if provider not in PROVIDERS:
        raise HTTPException(404, "Unknown integration.")
    integ = save_credentials(db, p.org_id, provider, body.credentials)
    write_audit(db, org_id=p.org_id, user_id=p.user.id, action="integration.configured", entity_type="integration",
                entity_id=integ.id, changes={"provider": provider}, ip=client_ip(request))  # never log values
    db.commit()
    return describe(integ, provider)


@router.delete("/integrations/{provider}", status_code=204)
def delete_integration(provider: str, request: Request, p: Principal = Depends(require_roles(*ADMIN)),
                       db: Session = Depends(get_db)):
    integ = get_integration(db, p.org_id, provider)
    if integ:
        db.delete(integ)
        write_audit(db, org_id=p.org_id, user_id=p.user.id, action="integration.removed",
                    entity_type="integration", changes={"provider": provider}, ip=client_ip(request))
        db.commit()


@router.post("/integrations/{provider}/test")
def test_integration(provider: str, p: Principal = Depends(require_roles(*ADMIN)), db: Session = Depends(get_db)):
    integ = get_integration(db, p.org_id, provider)
    if not integ:
        raise HTTPException(409, "Add credentials first.")
    from app.services.integration_tests import run_test
    ok, err = run_test(db, p.org_id, provider)
    mark_test(db, integ, ok, err)
    db.commit()
    return describe(integ, provider)


@router.post("/verification/run")
def run_verification(p: Principal = Depends(require_roles(*MANAGE)), db: Session = Depends(get_db)):
    return {"emails": verify_email_contacts(db, p.org_id), "marked_outdated": mark_outdated(db, p.org_id)}


@router.get("/api-usage")
def api_usage(p: Principal = Depends(require_roles(*ADMIN)), db: Session = Depends(get_db)):
    from app.models import ApiUsage
    rows = db.execute(select(ApiUsage.provider, ApiUsage.status, func.count(), func.coalesce(func.sum(ApiUsage.cost_units), 0))
                      .where(ApiUsage.org_id == p.org_id).group_by(ApiUsage.provider, ApiUsage.status)).all()
    return [{"provider": r[0], "status": r[1], "calls": r[2], "cost_units": float(r[3])} for r in rows]
