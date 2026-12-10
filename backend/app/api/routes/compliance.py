import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import ADMIN, MANAGE, READ, Principal, client_ip, require_roles
from app.api.schemas import (ConsentIn, ConsentOut, EligibilityIn, EligibilityOut, Page, SuppressionIn,
                             SuppressionOut)
from app.core.db import get_db
from app.models import AuditLog, Business, OutreachConsent, SuppressionEntry
from app.services.audit import write_audit
from app.services.eligibility import check_eligibility, is_suppressed, normalize_target

router = APIRouter(tags=["compliance"])


def _target(channel: str, value: str) -> str:
    t = normalize_target(channel, value)
    if not t:
        raise HTTPException(422, "Recipient address is invalid for this channel.")
    return t


def _suppress(db, p, channel, value, reason, note):
    existing = db.scalar(select(SuppressionEntry).where(
        SuppressionEntry.org_id == p.org_id, SuppressionEntry.channel == channel, SuppressionEntry.value == value))
    if existing:
        return existing
    entry = SuppressionEntry(org_id=p.org_id, channel=channel, value=value, reason=reason, note=note,
                             created_by=p.user.id)
    db.add(entry)
    db.flush()
    return entry


@router.post("/suppression", response_model=SuppressionOut, status_code=201)
def add_suppression(body: SuppressionIn, request: Request, p: Principal = Depends(require_roles("owner", "admin", "manager", "sales")),
                    db: Session = Depends(get_db)):
    value = body.value.strip().lower() if body.value.startswith("@") else (
        _target("email" if "@" in body.value else body.channel if body.channel != "all" else "phone", body.value))
    entry = _suppress(db, p, body.channel, value, body.reason, body.note)
    write_audit(db, org_id=p.org_id, user_id=p.user.id, action="suppression.added", entity_type="suppression",
                entity_id=entry.id, changes={"channel": body.channel, "reason": body.reason}, ip=client_ip(request))
    db.commit()
    return entry


@router.get("/suppression", response_model=Page)
def list_suppression(p: Principal = Depends(require_roles(*READ)), db: Session = Depends(get_db),
                     page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100)):
    base = select(SuppressionEntry).where(SuppressionEntry.org_id == p.org_id)
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = db.scalars(base.order_by(SuppressionEntry.created_at.desc()).offset((page - 1) * page_size)
                      .limit(page_size)).all()
    return Page(items=[SuppressionOut.model_validate(r) for r in rows], total=total, page=page, page_size=page_size)


@router.delete("/suppression/{entry_id}", status_code=204)
def remove_suppression(entry_id: uuid.UUID, request: Request, p: Principal = Depends(require_roles(*ADMIN)),
                       db: Session = Depends(get_db)):
    e = db.scalar(select(SuppressionEntry).where(SuppressionEntry.id == entry_id, SuppressionEntry.org_id == p.org_id))
    if not e:
        raise HTTPException(404, "Suppression entry not found.")
    write_audit(db, org_id=p.org_id, user_id=p.user.id, action="suppression.removed", entity_type="suppression",
                entity_id=e.id, changes={"channel": e.channel, "reason": e.reason}, ip=client_ip(request))
    db.delete(e)
    db.commit()


@router.post("/consents", response_model=ConsentOut, status_code=201)
def record_consent(body: ConsentIn, request: Request, p: Principal = Depends(require_roles(*MANAGE)),
                   db: Session = Depends(get_db)):
    value = _target(body.channel, body.value)
    if body.business_id:
        biz = db.scalar(select(Business.id).where(Business.id == body.business_id, Business.org_id == p.org_id))
        if not biz:
            raise HTTPException(422, "Business not found in your organization.")
    if body.status == "granted":
        if not body.evidence or not str(body.evidence.get("source", "")).strip():
            raise HTTPException(422, "Granting consent requires evidence with a 'source' (e.g. form URL, "
                                     "email reference, signed document ID).")
        if is_suppressed(db, p.org_id, body.channel, value):
            raise HTTPException(status.HTTP_409_CONFLICT,
                                "This recipient is suppressed. An admin must review and remove the suppression first.")
    consent = OutreachConsent(
        org_id=p.org_id, business_id=body.business_id, channel=body.channel, value=value, status=body.status,
        basis=body.basis, evidence=body.evidence, expires_at=body.expires_at,
        retention_until=body.retention_until, recorded_by=p.user.id,
        granted_at=datetime.now(timezone.utc))
    db.add(consent)
    if body.status == "withdrawn":
        _suppress(db, p, body.channel, value, "opt_out", "Consent withdrawn")
    db.flush()
    write_audit(db, org_id=p.org_id, user_id=p.user.id, action=f"consent.{body.status}", entity_type="consent",
                entity_id=consent.id, changes={"channel": body.channel, "basis": body.basis}, ip=client_ip(request))
    db.commit()
    return consent


@router.get("/consents", response_model=Page)
def list_consents(p: Principal = Depends(require_roles(*READ)), db: Session = Depends(get_db),
                  page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100)):
    base = select(OutreachConsent).where(OutreachConsent.org_id == p.org_id)
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = db.scalars(base.order_by(OutreachConsent.created_at.desc()).offset((page - 1) * page_size)
                      .limit(page_size)).all()
    return Page(items=[ConsentOut.model_validate(r) for r in rows], total=total, page=page, page_size=page_size)


@router.post("/compliance/check", response_model=EligibilityOut)
def eligibility(body: EligibilityIn, p: Principal = Depends(require_roles(*READ)), db: Session = Depends(get_db)):
    result = check_eligibility(db, p.org_id, body.channel, body.value, country_code=(body.country_code or '').upper() or None)
    return EligibilityOut(eligible=result.eligible, reasons=result.reasons)


@router.get("/audit-logs", response_model=Page)
def audit_logs(p: Principal = Depends(require_roles(*ADMIN)), db: Session = Depends(get_db),
               action: str | None = None, page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200)):
    base = select(AuditLog).where(AuditLog.org_id == p.org_id)
    if action:
        base = base.where(AuditLog.action == action)
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = db.scalars(base.order_by(AuditLog.created_at.desc()).offset((page - 1) * page_size).limit(page_size)).all()
    items = [{"id": str(r.id), "action": r.action, "entity_type": r.entity_type, "entity_id": r.entity_id,
              "user_id": str(r.user_id) if r.user_id else None, "changes": r.changes,
              "created_at": r.created_at.isoformat()} for r in rows]
    return Page(items=items, total=total, page=page, page_size=page_size)
