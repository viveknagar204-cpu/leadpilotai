import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import MANAGE, READ, WRITE, Principal, client_ip, require_roles
from app.api.routes.leads import get_lead_or_404
from app.core.db import get_db
from app.countries.registry import COUNTRIES
from app.models import (LEAD_STAGES, Business, BusinessLocation, Deal, Notification, SalesActivity, Task, User)
from app.services.audit import write_audit
from app.services.crm import log_activity, notify

router = APIRouter(tags=["crm"])
PER_STAGE = 50


def _member(db: Session, org_id: uuid.UUID, user_id: uuid.UUID | None):
    if user_id is None:
        return
    u = db.get(User, user_id)
    if not u or u.org_id != org_id or not u.is_active:
        raise HTTPException(422, "User must be an active member of your organization.")


@router.get("/crm/pipeline")
def pipeline(p: Principal = Depends(require_roles(*READ)), db: Session = Depends(get_db), owner_id: uuid.UUID | None = None):
    base = [Business.org_id == p.org_id, Business.deleted_at.is_(None)]
    if owner_id:
        base.append(Business.owner_id == owner_id)
    deal_sum = {(r[0], r[1]): (r[2], r[3]) for r in db.execute(
        select(Business.stage, Deal.currency, func.count(Deal.id), func.coalesce(func.sum(Deal.value), 0.0))
        .join(Deal, Deal.business_id == Business.id)
        .where(*base, Deal.status == "open", Deal.deleted_at.is_(None)).group_by(Business.stage, Deal.currency)).all()}
    cols = []
    for stage in LEAD_STAGES:
        total = db.scalar(select(func.count()).select_from(Business).where(*base, Business.stage == stage)) or 0
        rows = db.execute(
            select(Business.id, Business.name, Business.lead_score, Business.score_band, Business.owner_id, Business.industry)
            .where(*base, Business.stage == stage).order_by(Business.lead_score.desc().nulls_last(), Business.name).limit(PER_STAGE)).all()
        cols.append({"stage": stage, "count": total,
                     "open_deal_value": [{"currency": c, "deals": n, "value": float(v)} for (s, c), (n, v) in deal_sum.items() if s == stage],
                     "leads": [{"id": str(r[0]), "name": r[1], "score": r[2], "band": r[3],
                                "owner_id": str(r[4]) if r[4] else None, "industry": r[5]} for r in rows],
                     "truncated": total > PER_STAGE})
    return {"stages": cols}


class ActivityIn(BaseModel):
    lead_id: uuid.UUID
    kind: str = Field(pattern="^(note|call|email|meeting|proposal)$")
    summary: str = Field(min_length=1, max_length=2000)
    deal_id: uuid.UUID | None = None


@router.post("/crm/activities", status_code=201)
def add_activity(body: ActivityIn, request: Request, p: Principal = Depends(require_roles(*WRITE)), db: Session = Depends(get_db)):
    get_lead_or_404(db, p.org_id, body.lead_id)
    if body.deal_id:
        d = db.scalar(select(Deal).where(Deal.id == body.deal_id, Deal.org_id == p.org_id, Deal.business_id == body.lead_id))
        if not d:
            raise HTTPException(422, "Deal does not belong to this lead.")
    a = log_activity(db, p.org_id, body.lead_id, body.kind, body.summary, p.user.id, body.deal_id)
    db.flush()
    write_audit(db, org_id=p.org_id, user_id=p.user.id, action="crm.activity_added", entity_type="activity",
                entity_id=a.id, changes={"kind": body.kind}, ip=client_ip(request))
    db.commit()
    return {"id": str(a.id)}


@router.get("/crm/activities")
def list_activities(lead_id: uuid.UUID, p: Principal = Depends(require_roles(*READ)), db: Session = Depends(get_db),
                    limit: int = Query(50, ge=1, le=200)):
    get_lead_or_404(db, p.org_id, lead_id)
    rows = db.scalars(select(SalesActivity).where(SalesActivity.business_id == lead_id, SalesActivity.org_id == p.org_id)
                      .order_by(SalesActivity.occurred_at.desc()).limit(limit)).all()
    return [{"id": str(a.id), "kind": a.kind, "summary": a.summary, "user_id": str(a.user_id) if a.user_id else None,
             "occurred_at": a.occurred_at.isoformat(), "meta": a.meta} for a in rows]


# ------------------------------------------------------------------------------------- deals
class DealIn(BaseModel):
    lead_id: uuid.UUID
    title: str = Field(min_length=1, max_length=200)
    service: str | None = None
    value: float = Field(0, ge=0, le=1e12)
    probability: int = Field(20, ge=0, le=100)
    expected_close_on: datetime | None = None
    owner_id: uuid.UUID | None = None


class DealPatch(BaseModel):
    title: str | None = Field(None, max_length=200)
    value: float | None = Field(None, ge=0, le=1e12)
    probability: int | None = Field(None, ge=0, le=100)
    expected_close_on: datetime | None = None
    status: str | None = Field(None, pattern="^(open|won|lost)$")
    lost_reason: str | None = Field(None, max_length=300)
    owner_id: uuid.UUID | None = None


def _deal_out(d: Deal):
    return {"id": str(d.id), "lead_id": str(d.business_id), "title": d.title, "service": d.service, "value": d.value,
            "currency": d.currency, "probability": d.probability, "status": d.status,
            "expected_revenue": round(d.value * d.probability / 100, 2) if d.status == "open" else (d.value if d.status == "won" else 0),
            "expected_close_on": d.expected_close_on.isoformat() if d.expected_close_on else None,
            "owner_id": str(d.owner_id) if d.owner_id else None, "lost_reason": d.lost_reason}


@router.post("/crm/deals", status_code=201)
def create_deal(body: DealIn, request: Request, p: Principal = Depends(require_roles(*WRITE)), db: Session = Depends(get_db)):
    biz = get_lead_or_404(db, p.org_id, body.lead_id)
    _member(db, p.org_id, body.owner_id)
    loc = biz.locations[0] if biz.locations else None
    currency = COUNTRIES[loc.country_code].currency if loc and loc.country_code in COUNTRIES else "USD"
    d = Deal(org_id=p.org_id, business_id=biz.id, owner_id=body.owner_id or p.user.id, title=body.title, service=body.service,
             value=body.value, currency=currency, probability=body.probability, expected_close_on=body.expected_close_on)
    db.add(d)
    db.flush()
    log_activity(db, p.org_id, biz.id, "note", f"Deal created: {d.title} ({currency} {d.value:,.0f})", p.user.id, d.id)
    write_audit(db, org_id=p.org_id, user_id=p.user.id, action="deal.created", entity_type="deal", entity_id=d.id,
                changes={"value": d.value, "currency": currency}, ip=client_ip(request))
    db.commit()
    return _deal_out(d)


@router.get("/crm/deals")
def list_deals(p: Principal = Depends(require_roles(*READ)), db: Session = Depends(get_db), status: str | None = None,
               lead_id: uuid.UUID | None = None):
    q = select(Deal).where(Deal.org_id == p.org_id, Deal.deleted_at.is_(None))
    if status:
        q = q.where(Deal.status == status)
    if lead_id:
        q = q.where(Deal.business_id == lead_id)
    return [_deal_out(d) for d in db.scalars(q.order_by(Deal.created_at.desc()).limit(200)).all()]


@router.patch("/crm/deals/{deal_id}")
def patch_deal(deal_id: uuid.UUID, body: DealPatch, request: Request, p: Principal = Depends(require_roles(*WRITE)),
               db: Session = Depends(get_db)):
    d = db.scalar(select(Deal).where(Deal.id == deal_id, Deal.org_id == p.org_id, Deal.deleted_at.is_(None)))
    if not d:
        raise HTTPException(404, "Deal not found.")
    data = body.model_dump(exclude_unset=True)
    _member(db, p.org_id, data.get("owner_id"))
    old_status = d.status
    for k, v in data.items():
        setattr(d, k, v)
    if d.status != old_status:
        biz = db.get(Business, d.business_id)
        if d.status == "won":
            d.closed_at, d.probability, biz.stage = datetime.now(timezone.utc), 100, "won"
        elif d.status == "lost":
            d.closed_at, d.probability, biz.stage = datetime.now(timezone.utc), 0, "lost"
        else:
            d.closed_at = None
        log_activity(db, p.org_id, d.business_id, "stage_change", f"Deal marked {d.status}: {d.title}", p.user.id, d.id)
    write_audit(db, org_id=p.org_id, user_id=p.user.id, action="deal.updated", entity_type="deal", entity_id=d.id,
                changes={k: str(v) for k, v in data.items()}, ip=client_ip(request))
    db.commit()
    return _deal_out(d)


# ------------------------------------------------------------------------------------- tasks
class TaskIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    lead_id: uuid.UUID | None = None
    assignee_id: uuid.UUID | None = None
    kind: str = Field("follow_up", pattern="^(follow_up|reminder|meeting|other)$")
    due_at: datetime | None = None


def _task_out(t: Task):
    now = datetime.now(timezone.utc)
    due = t.due_at if (t.due_at is None or t.due_at.tzinfo) else t.due_at.replace(tzinfo=timezone.utc)
    return {"id": str(t.id), "title": t.title, "kind": t.kind, "status": t.status, "lead_id": str(t.business_id) if t.business_id else None,
            "assignee_id": str(t.assignee_id) if t.assignee_id else None, "due_at": t.due_at.isoformat() if t.due_at else None,
            "overdue": bool(t.status == "open" and due and due < now)}


@router.post("/crm/tasks", status_code=201)
def create_task(body: TaskIn, p: Principal = Depends(require_roles(*WRITE)), db: Session = Depends(get_db)):
    if body.lead_id:
        get_lead_or_404(db, p.org_id, body.lead_id)
    _member(db, p.org_id, body.assignee_id)
    t = Task(org_id=p.org_id, business_id=body.lead_id, assignee_id=body.assignee_id or p.user.id, created_by=p.user.id,
             title=body.title, kind=body.kind, due_at=body.due_at)
    db.add(t)
    db.flush()
    if t.assignee_id != p.user.id:
        notify(db, p.org_id, t.assignee_id, "task_assigned", f"{p.user.full_name} assigned you: {t.title}",
               f"/leads/{t.business_id}" if t.business_id else None)
    db.commit()
    return _task_out(t)


@router.get("/crm/tasks")
def list_tasks(p: Principal = Depends(require_roles(*READ)), db: Session = Depends(get_db), mine: bool = False,
               status: str | None = Query(None, pattern="^(open|done)$"), lead_id: uuid.UUID | None = None):
    q = select(Task).where(Task.org_id == p.org_id)
    if mine:
        q = q.where(Task.assignee_id == p.user.id)
    if status:
        q = q.where(Task.status == status)
    if lead_id:
        q = q.where(Task.business_id == lead_id)
    return [_task_out(t) for t in db.scalars(q.order_by(Task.due_at.asc().nulls_last()).limit(200)).all()]


@router.patch("/crm/tasks/{task_id}")
def complete_task(task_id: uuid.UUID, done: bool = True, p: Principal = Depends(require_roles(*WRITE)), db: Session = Depends(get_db)):
    t = db.scalar(select(Task).where(Task.id == task_id, Task.org_id == p.org_id))
    if not t:
        raise HTTPException(404, "Task not found.")
    t.status, t.completed_at = ("done", datetime.now(timezone.utc)) if done else ("open", None)
    db.commit()
    return _task_out(t)


@router.get("/notifications")
def notifications(p: Principal = Depends(require_roles(*READ)), db: Session = Depends(get_db)):
    now = datetime.now(timezone.utc)
    rows = db.scalars(select(Notification).where(Notification.org_id == p.org_id, Notification.user_id == p.user.id)
                      .order_by(Notification.created_at.desc()).limit(50)).all()
    overdue = db.scalar(select(func.count()).select_from(Task).where(
        Task.org_id == p.org_id, Task.assignee_id == p.user.id, Task.status == "open", Task.due_at.is_not(None), Task.due_at < now)) or 0
    return {"unread": sum(1 for n in rows if n.read_at is None), "overdue_tasks": overdue,
            "items": [{"id": str(n.id), "kind": n.kind, "title": n.title, "link": n.link, "read": n.read_at is not None,
                       "created_at": n.created_at.isoformat()} for n in rows]}


@router.post("/notifications/read", status_code=204)
def mark_read(p: Principal = Depends(require_roles(*READ)), db: Session = Depends(get_db)):
    for n in db.scalars(select(Notification).where(Notification.user_id == p.user.id, Notification.read_at.is_(None))).all():
        n.read_at = datetime.now(timezone.utc)
    db.commit()
