from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import READ, Principal, require_roles
from app.core.db import get_db
from app.models import AiRecommendation, Business, BusinessContact, BusinessLocation, BusinessSource

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/stats")
def stats(p: Principal = Depends(require_roles(*READ)), db: Session = Depends(get_db)):
    """Real counts only. Metrics for modules not yet built are simply absent."""
    live = [Business.org_id == p.org_id, Business.deleted_at.is_(None)]

    def count(*conds):
        return db.scalar(select(func.count()).select_from(Business).where(*live, *conds)) or 0

    def grouped(col, join_loc=False, limit=12):
        stmt = select(col, func.count(func.distinct(Business.id)))
        if join_loc:
            stmt = stmt.join(BusinessLocation, BusinessLocation.business_id == Business.id)
        stmt = (stmt.where(*live, col.is_not(None)).group_by(col)
                .order_by(func.count(func.distinct(Business.id)).desc()).limit(limit))
        return [{"label": r[0], "count": r[1]} for r in db.execute(stmt).all()]

    total_discovered = db.scalar(
        select(func.count()).select_from(BusinessSource).join(Business, Business.id == BusinessSource.business_id)
        .where(*live)) or 0
    contact_verified = db.scalar(
        select(func.count(func.distinct(Business.id))).join(BusinessContact, BusinessContact.business_id == Business.id)
        .where(*live, BusinessContact.verification_status == "verified", BusinessContact.deleted_at.is_(None))) or 0

    since = datetime.now(timezone.utc) - timedelta(days=30)
    day = func.date(Business.first_discovered_at)
    daily = db.execute(select(day, func.count()).where(*live, Business.first_discovered_at >= since)
                       .group_by(day).order_by(day)).all()

    return {
        "totals": {
            "total_discovered": total_discovered,
            "unique_businesses": count(),
            "verified_businesses": count(Business.verification_status == "business_verified"),
            "contact_verified_businesses": contact_verified,
            "website_verified_businesses": count(Business.website_status == "verified"),
            "with_website": count(Business.website.is_not(None)),
            "without_website": count(Business.website.is_(None)),
            "analyzed": count(Business.scored_at.is_not(None)),
            "hot_leads": count(Business.score_band == "hot"),
            "warm_leads": count(Business.score_band == "warm"),
        },
        "opportunities": [{"service": r[0], "count": r[1]} for r in db.execute(
            select(AiRecommendation.service, func.count(func.distinct(AiRecommendation.business_id)))
            .join(Business, Business.id == AiRecommendation.business_id)
            .where(*live, AiRecommendation.status == "active").group_by(AiRecommendation.service)).all()],
        "by_band": grouped(Business.score_band),
        "by_country": grouped(BusinessLocation.country_code, join_loc=True),
        "by_industry": grouped(Business.industry),
        "by_verification": grouped(Business.verification_status),
        "by_stage": grouped(Business.stage),
        "by_source": [{"label": r[0], "count": r[1]} for r in db.execute(
            select(BusinessSource.source_type, func.count(func.distinct(BusinessSource.business_id)))
            .join(Business, Business.id == BusinessSource.business_id).where(*live)
            .group_by(BusinessSource.source_type)).all()],
        "discovered_last_30_days": [{"date": str(d), "count": c} for d, c in daily],
    }
