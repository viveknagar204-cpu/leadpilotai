import uuid
from datetime import date, datetime, time, timezone

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile, status
from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import MANAGE, READ, WRITE, Principal, client_ip, require_roles
from app.api.schemas import ImportOut, LeadDetail, LeadPatch, LeadSummary, Page
from app.core.db import get_db
from app.models import (AiRecommendation, LEAD_STAGES, VERIFICATION_STATUSES, Business, BusinessContact, BusinessLocation,
                        BusinessSource, User)
from app.services.audit import write_audit
from app.services.crm import log_activity
from app.services.csv_import import ImportFileError, import_rows, parse_file

router = APIRouter(prefix="/leads", tags=["leads"])

SORTS = {
    "discovered": Business.first_discovered_at,
    "name": Business.normalized_name,
    "industry": Business.industry,
    "score": Business.lead_score,
}


def _primary_loc(b: Business):
    return next((l for l in b.locations if l.is_primary), b.locations[0] if b.locations else None)


def _first(b: Business, kind: str) -> str | None:
    return next((c.value for c in b.contacts if c.kind == kind and c.deleted_at is None), None)


def to_summary(b: Business) -> dict:
    loc = _primary_loc(b)
    return dict(
        id=b.id, name=b.name, industry=b.industry, website=b.website,
        city=loc.city if loc else None, state=loc.state if loc else None,
        country_code=loc.country_code if loc else None,
        phone=_first(b, "phone"), email=_first(b, "email"),
        verification_status=b.verification_status, website_status=b.website_status, stage=b.stage,
        first_discovered_at=b.first_discovered_at, source_count=len(b.sources),
        lead_score=b.lead_score, score_band=b.score_band)


def get_lead_or_404(db: Session, org_id: uuid.UUID, lead_id: uuid.UUID) -> Business:
    """Every lead lookup is org-scoped; another org's lead is indistinguishable from a missing one."""
    b = db.scalar(select(Business).where(Business.id == lead_id, Business.org_id == org_id,
                                         Business.deleted_at.is_(None))
                  .options(selectinload(Business.locations), selectinload(Business.contacts),
                           selectinload(Business.sources)))
    if not b:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Lead not found.")
    return b


@router.get("", response_model=Page)
def list_leads(
    p: Principal = Depends(require_roles(*READ)), db: Session = Depends(get_db),
    q: str | None = None, country: str | None = None, state: str | None = None, city: str | None = None,
    industry: str | None = None, has_website: bool | None = None, has_phone: bool | None = None,
    has_email: bool | None = None, verification_status: str | None = None, stage: str | None = None,
    source_type: str | None = None, service: str | None = None, band: str | None = None,
    min_score: int | None = Query(None, ge=0, le=100), max_score: int | None = Query(None, ge=0, le=100),
    discovered_from: date | None = None, discovered_to: date | None = None,
    sort: str = "discovered", order: str = Query("desc", pattern="^(asc|desc)$"),
    page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100),
):
    conds = [Business.org_id == p.org_id, Business.deleted_at.is_(None)]
    loc_conds = []
    if country:
        loc_conds.append(BusinessLocation.country_code == country.upper())
    if state:
        loc_conds.append(func.lower(BusinessLocation.state) == state.lower())
    if city:
        loc_conds.append(func.lower(BusinessLocation.city) == city.lower())
    if loc_conds:
        conds.append(exists().where(BusinessLocation.business_id == Business.id, *loc_conds))
    if industry:
        conds.append(func.lower(Business.industry) == industry.lower())
    if verification_status:
        if verification_status not in VERIFICATION_STATUSES:
            raise HTTPException(422, "Unknown verification status.")
        conds.append(Business.verification_status == verification_status)
    if stage:
        if stage not in LEAD_STAGES:
            raise HTTPException(422, "Unknown stage.")
        conds.append(Business.stage == stage)
    if has_website is not None:
        conds.append(Business.website.is_not(None) if has_website else Business.website.is_(None))
    for flag, kind in ((has_phone, "phone"), (has_email, "email")):
        if flag is not None:
            sub = exists().where(BusinessContact.business_id == Business.id, BusinessContact.kind == kind,
                                 BusinessContact.deleted_at.is_(None))
            conds.append(sub if flag else ~sub)
    if source_type:
        conds.append(exists().where(BusinessSource.business_id == Business.id,
                                    BusinessSource.source_type == source_type))
    if service:
        conds.append(exists().where(AiRecommendation.business_id == Business.id, AiRecommendation.service == service,
                                    AiRecommendation.status == "active"))
    if band:
        conds.append(Business.score_band == band)
    if min_score is not None:
        conds.append(Business.lead_score >= min_score)
    if max_score is not None:
        conds.append(Business.lead_score <= max_score)
    if discovered_from:
        conds.append(Business.first_discovered_at >= datetime.combine(discovered_from, time.min, timezone.utc))
    if discovered_to:
        conds.append(Business.first_discovered_at <= datetime.combine(discovered_to, time.max, timezone.utc))
    if q:
        term = f"%{q.strip().lower()}%"
        conds.append(or_(Business.normalized_name.like(term), func.lower(Business.name).like(term),
                         func.lower(Business.domain).like(term), func.lower(Business.industry).like(term),
                         exists().where(BusinessLocation.business_id == Business.id,
                                        func.lower(BusinessLocation.city).like(term))))

    where = and_(*conds)
    total = db.scalar(select(func.count()).select_from(Business).where(where)) or 0
    col = SORTS.get(sort, Business.first_discovered_at)
    stmt = (select(Business).where(where)
            .order_by(col.asc() if order == "asc" else col.desc(), Business.id)
            .options(selectinload(Business.locations), selectinload(Business.contacts),
                     selectinload(Business.sources))
            .offset((page - 1) * page_size).limit(page_size))
    items = [LeadSummary(**to_summary(b)) for b in db.scalars(stmt).all()]
    return Page(items=items, total=total, page=page, page_size=page_size)


@router.get("/facets")
def facets(p: Principal = Depends(require_roles(*READ)), db: Session = Depends(get_db)):
    def distinct(col, *extra):
        rows = db.execute(select(col).join(Business, Business.id == BusinessLocation.business_id)
                          .where(Business.org_id == p.org_id, Business.deleted_at.is_(None),
                                 col.is_not(None), *extra).distinct().order_by(col)).all()
        return [r[0] for r in rows]
    industries = db.scalars(select(Business.industry).where(
        Business.org_id == p.org_id, Business.deleted_at.is_(None), Business.industry.is_not(None))
        .distinct().order_by(Business.industry)).all()
    sources = db.scalars(select(BusinessSource.source_type).where(BusinessSource.org_id == p.org_id)
                         .distinct().order_by(BusinessSource.source_type)).all()
    return {"countries": distinct(BusinessLocation.country_code), "states": distinct(BusinessLocation.state),
            "cities": distinct(BusinessLocation.city), "industries": industries, "sources": sources,
            "stages": list(LEAD_STAGES), "verification_statuses": list(VERIFICATION_STATUSES)}


@router.post("/import", response_model=ImportOut, status_code=201)
async def import_leads(request: Request, file: UploadFile = File(...), default_country: str | None = Form(None),
                       p: Principal = Depends(require_roles(*MANAGE)), db: Session = Depends(get_db)):
    content = await file.read()
    try:
        rows = parse_file(file.filename or "upload.csv", content)
    except ImportFileError as exc:
        raise HTTPException(422, str(exc))
    report = import_rows(db, org_id=p.org_id, user_id=p.user.id, filename=file.filename or "upload.csv",
                         rows=rows, default_country=default_country, ip=client_ip(request))
    return ImportOut(batch_id=report.batch_id, total_rows=report.total_rows, created=report.created,
                     merged=report.merged, failed=report.failed, issues=report.issues)


@router.get("/{lead_id}", response_model=LeadDetail)
def get_lead(lead_id: uuid.UUID, p: Principal = Depends(require_roles(*READ)), db: Session = Depends(get_db)):
    b = get_lead_or_404(db, p.org_id, lead_id)
    return LeadDetail(**to_summary(b), description=b.description, domain=b.domain,
                      social_profiles=b.social_profiles or {}, locations=b.locations, contacts=b.contacts,
                      sources=sorted(b.sources, key=lambda s: s.collected_at), owner_id=b.owner_id)


@router.patch("/{lead_id}", response_model=LeadDetail)
def patch_lead(lead_id: uuid.UUID, body: LeadPatch, request: Request,
               p: Principal = Depends(require_roles(*WRITE)), db: Session = Depends(get_db)):
    b = get_lead_or_404(db, p.org_id, lead_id)
    data = body.model_dump(exclude_unset=True)
    if "stage" in data and data["stage"] not in LEAD_STAGES:
        raise HTTPException(422, "Unknown stage.")
    if data.get("owner_id"):
        owner = db.get(User, data["owner_id"])
        if not owner or owner.org_id != p.org_id:
            raise HTTPException(422, "Owner must be a member of your organization.")
    changes = {}
    for k, v in data.items():
        old = getattr(b, k)
        if old != v:
            changes[k] = {"from": str(old) if old is not None else None, "to": str(v) if v is not None else None}
            setattr(b, k, v)
    if "stage" in changes:
        log_activity(db, p.org_id, b.id, "stage_change",
                     f"Stage changed from {changes['stage']['from']} to {changes['stage']['to']}", p.user.id)
    if changes:
        write_audit(db, org_id=p.org_id, user_id=p.user.id, action="lead.updated", entity_type="business",
                    entity_id=b.id, changes=changes, ip=client_ip(request))
        db.commit()
    return get_lead(lead_id, p, db)


@router.delete("/{lead_id}", status_code=204)
def delete_lead(lead_id: uuid.UUID, request: Request, p: Principal = Depends(require_roles(*MANAGE)),
                db: Session = Depends(get_db)):
    b = get_lead_or_404(db, p.org_id, lead_id)
    b.deleted_at = datetime.now(timezone.utc)
    write_audit(db, org_id=p.org_id, user_id=p.user.id, action="lead.deleted", entity_type="business",
                entity_id=b.id, changes={"name": b.name}, ip=client_ip(request))
    db.commit()
