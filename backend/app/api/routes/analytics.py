import csv
import io
from datetime import date, datetime, time, timezone

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import MANAGE, READ, Principal, client_ip, require_roles
from app.core.db import get_db
from app.models import (AiRecommendation, Business, BusinessLocation, BusinessSource, Deal, OutreachConsent, LEAD_STAGES)
from app.services.audit import write_audit
from app.services.eligibility import check_eligibility

router = APIRouter(tags=["analytics"])
EXPORT_LIMIT = 50_000


def _pct(n: int, d: int):
    return round(100 * n / d, 1) if d else None  # None, not 0, when there is nothing to measure


def _eligible_business_count(db: Session, org_id) -> int:
    """Businesses with at least one contact that passes the real eligibility gate right now."""
    pairs = {(c.channel, c.value) for c in db.scalars(select(OutreachConsent).where(OutreachConsent.org_id == org_id, OutreachConsent.status == "granted"))}
    if not pairs:
        return 0
    values = {v for _, v in pairs}
    from app.models import BusinessContact
    rows = db.execute(select(BusinessContact.business_id, BusinessContact.kind, BusinessContact.normalized_value)
                      .join(Business, Business.id == BusinessContact.business_id)
                      .where(BusinessContact.org_id == org_id, Business.deleted_at.is_(None),
                             BusinessContact.deleted_at.is_(None), BusinessContact.normalized_value.in_(values))).all()
    ok = set()
    for bid, kind, val in rows:
        channels = ["email"] if kind == "email" else ["whatsapp", "sms", "phone"]
        if any((ch, val) in pairs and check_eligibility(db, org_id, ch, val).eligible for ch in channels):
            ok.add(bid)
    return len(ok)


def outreach_metrics(db: Session, org_id) -> dict:
    from app.models import OutreachMessage
    def n(*conds):
        return db.scalar(select(func.count()).select_from(OutreachMessage).where(OutreachMessage.org_id == org_id, *conds)) or 0
    sent = n(OutreachMessage.status.in_(["sent", "delivered", "read", "replied"]))
    delivered = n(OutreachMessage.status.in_(["delivered", "read", "replied"]))
    replied = n(OutreachMessage.replied_at.is_not(None))
    positive = n(OutreachMessage.reply_sentiment == "positive")
    blocked = n(OutreachMessage.status == "blocked")
    return {"messages_sent": sent, "delivered": delivered, "blocked_by_compliance": blocked, "replies": replied,
            "delivery_rate_pct": _pct(delivered, sent), "reply_rate_pct": _pct(replied, sent),
            "positive_response_rate_pct": _pct(positive, replied)}


@router.get("/analytics/reports")
def reports(p: Principal = Depends(require_roles(*READ)), db: Session = Depends(get_db),
            date_from: date | None = None, date_to: date | None = None):
    live = [Business.org_id == p.org_id, Business.deleted_at.is_(None)]
    if date_from:
        live.append(Business.first_discovered_at >= datetime.combine(date_from, time.min, timezone.utc))
    if date_to:
        live.append(Business.first_discovered_at <= datetime.combine(date_to, time.max, timezone.utc))
    total = db.scalar(select(func.count()).select_from(Business).where(*live)) or 0

    def grp(col, join=None, limit=15, extra=()):
        st = select(col, func.count(func.distinct(Business.id)))
        if join is not None:
            st = st.join(join, join.business_id == Business.id)
        st = st.where(*live, col.is_not(None), *extra).group_by(col).order_by(func.count(func.distinct(Business.id)).desc()).limit(limit)
        return [{"label": r[0], "count": r[1]} for r in db.execute(st).all()]

    def with_service(svc):
        return db.scalar(select(func.count(func.distinct(AiRecommendation.business_id))).join(Business, Business.id == AiRecommendation.business_id)
                         .where(*live, AiRecommendation.service == svc, AiRecommendation.status == "active")) or 0

    verified = db.scalar(select(func.count()).select_from(Business).where(*live, Business.verification_status == "business_verified")) or 0
    stage_counts = {r[0]: r[1] for r in db.execute(select(Business.stage, func.count()).where(*live).group_by(Business.stage)).all()}
    won, lost, not_int = stage_counts.get("won", 0), stage_counts.get("lost", 0), stage_counts.get("not_interested", 0)
    order = {s: i for i, s in enumerate(LEAD_STAGES)}
    reached = lambda stage: sum(c for s, c in stage_counts.items() if order[s] >= order[stage] and s not in ("lost", "not_interested"))
    contacted = reached("contacted")

    rev_country = db.execute(
        select(BusinessLocation.country_code, Deal.currency, func.count(Deal.id), func.coalesce(func.sum(Deal.value), 0.0))
        .join(Business, Business.id == Deal.business_id).join(BusinessLocation, BusinessLocation.business_id == Business.id)
        .where(Deal.org_id == p.org_id, Deal.status == "won", Deal.deleted_at.is_(None), BusinessLocation.is_primary.is_(True))
        .group_by(BusinessLocation.country_code, Deal.currency)).all()
    rev_service = db.execute(
        select(Deal.service, Deal.currency, func.count(Deal.id), func.coalesce(func.sum(Deal.value), 0.0))
        .where(Deal.org_id == p.org_id, Deal.status == "won", Deal.deleted_at.is_(None)).group_by(Deal.service, Deal.currency)).all()
    closed = db.scalar(select(func.count()).select_from(Deal).where(Deal.org_id == p.org_id, Deal.status.in_(["won", "lost"]), Deal.deleted_at.is_(None))) or 0
    deals_won = db.scalar(select(func.count()).select_from(Deal).where(Deal.org_id == p.org_id, Deal.status == "won", Deal.deleted_at.is_(None))) or 0

    return {
        "total_leads": total,
        "leads_by_country": grp(BusinessLocation.country_code, BusinessLocation),
        "leads_by_city": grp(BusinessLocation.city, BusinessLocation),
        "leads_by_industry": grp(Business.industry),
        "leads_by_source": grp(BusinessSource.source_type, BusinessSource),
        "leads_by_recommended_service": [{"label": r[0], "count": r[1]} for r in db.execute(
            select(AiRecommendation.service, func.count(func.distinct(AiRecommendation.business_id)))
            .join(Business, Business.id == AiRecommendation.business_id).where(*live, AiRecommendation.status == "active")
            .group_by(AiRecommendation.service).order_by(func.count().desc())).all()],
        "rates": {"verification_pct": _pct(verified, total),
                  "website_opportunity_pct": _pct(with_service("website_development"), total),
                  "automation_opportunity_pct": _pct(with_service("business_process_automation"), total),
                  "contact_eligibility_pct": _pct(_eligible_business_count(db, p.org_id), total)},
        "funnel": [{"stage": s, "count": stage_counts.get(s, 0)} for s in LEAD_STAGES],
        "conversion": {"contacted_or_beyond": contacted, "meeting_conversion_pct": _pct(reached("meeting_scheduled"), contacted),
                       "proposal_conversion_pct": _pct(reached("proposal_sent"), contacted),
                       "win_rate_pct": _pct(won, won + lost + not_int),
                       "deal_conversion_pct": _pct(deals_won, closed),
                       "note": "Stage figures use each lead's current stage; they are not a cohort analysis."},
        "outreach": outreach_metrics(db, p.org_id),
        "revenue_by_country": [{"country": r[0], "currency": r[1], "deals": r[2], "revenue": float(r[3])} for r in rev_country],
        "revenue_by_service": [{"service": r[0] or "unspecified", "currency": r[1], "deals": r[2], "revenue": float(r[3])} for r in rev_service],
    }


def _safe(v):
    """Neutralise spreadsheet formula injection: a cell starting with = + - @ would execute when opened."""
    s = "" if v is None else str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


@router.get("/exports/leads")
def export_leads(request: Request, p: Principal = Depends(require_roles(*MANAGE)), db: Session = Depends(get_db),
                 format: str = Query("csv", pattern="^(csv|xlsx)$"), country: str | None = None, city: str | None = None,
                 industry: str | None = None, band: str | None = None, stage: str | None = None):
    q = select(Business).where(Business.org_id == p.org_id, Business.deleted_at.is_(None)).options(
        selectinload(Business.locations), selectinload(Business.contacts)).order_by(Business.first_discovered_at.desc()).limit(EXPORT_LIMIT)
    if industry:
        q = q.where(func.lower(Business.industry) == industry.lower())
    if band:
        q = q.where(Business.score_band == band)
    if stage:
        q = q.where(Business.stage == stage)
    if country or city:
        c = []
        if country:
            c.append(BusinessLocation.country_code == country.upper())
        if city:
            c.append(func.lower(BusinessLocation.city) == city.lower())
        q = q.where(select(BusinessLocation.id).where(BusinessLocation.business_id == Business.id, *c).exists())
    head = ["Business", "Industry", "City", "State", "Country", "Website", "Phone", "Email", "Verification", "Score", "Band", "Stage", "Discovered"]
    rows = []
    for b in db.scalars(q).all():
        loc = b.locations[0] if b.locations else None
        phone = next((c.value for c in b.contacts if c.kind == "phone"), None)
        email = next((c.value for c in b.contacts if c.kind == "email"), None)
        rows.append([b.name, b.industry, loc and loc.city, loc and loc.state, loc and loc.country_code, b.website, phone, email,
                     b.verification_status, b.lead_score, b.score_band, b.stage, b.first_discovered_at.date().isoformat()])
    write_audit(db, org_id=p.org_id, user_id=p.user.id, action="export.leads", entity_type="export",
                changes={"rows": len(rows), "format": format}, ip=client_ip(request))
    db.commit()
    if format == "xlsx":
        from openpyxl import Workbook
        wb = Workbook(); ws = wb.active; ws.title = "Leads"; ws.append(head)
        for r in rows:
            ws.append([_safe(v) for v in r])
        buf = io.BytesIO(); wb.save(buf)
        return Response(buf.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": 'attachment; filename="leads.xlsx"'})
    buf = io.StringIO(); w = csv.writer(buf); w.writerow(head)
    for r in rows:
        w.writerow([_safe(v) for v in r])
    return Response(buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="leads.csv"'})
