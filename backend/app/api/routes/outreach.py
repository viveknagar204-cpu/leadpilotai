import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import ADMIN, MANAGE, READ, WRITE, Principal, client_ip, require_roles
from app.api.routes.leads import get_lead_or_404
from app.core.db import get_db
from app.countries.registry import COUNTRIES
from app.models import (AiRecommendation, Business, Conversation, CountryActivation, OutreachCampaign, OutreachMessage,
                        OutreachTemplate)
from app.services import compliance, messaging, outreach
from app.services.audit import write_audit
from app.services.crm import log_activity

router = APIRouter(tags=["outreach"])
CHANNEL_RE = "^(email|whatsapp|linkedin)$"


def _gen(db: Session, p: Principal, biz: Business, kind: str, language: str, tone: str, service: str | None, template: OutreachTemplate | None = None):
    recs = [{"service": r.service, "evidence": r.evidence} for r in db.scalars(select(AiRecommendation).where(
        AiRecommendation.business_id == biz.id, AiRecommendation.org_id == p.org_id, AiRecommendation.status == "active")
        .order_by(AiRecommendation.confidence.desc()))]
    st = outreach.get_outreach_settings(db, p.org_id)
    org_name = p.user.organization.name if p.user.organization else ""
    out = messaging.generate(kind=kind, language=language, tone=tone, business_name=biz.name, recs=recs, service=service,
                             sender=st.sender_name or p.user.full_name, company=org_name)
    if template:
        fields = dict(name=biz.name, obs="; ".join(e["text"] for e in out["evidence_used"]), service=out["service"],
                      sender=st.sender_name or p.user.full_name, company=org_name, greet="", close="")
        # custom template wording, but the observation text always comes from verified evidence
        obs_en = " and that ".join(messaging.OBS[language].get(e["key"], messaging.OBS["en"][e["key"]]).format(name=biz.name)
                                   for e in out["evidence_used"])
        fields.update(obs=obs_en, service=messaging.SERVICE_NAMES[language].get(out["service"], out["service"]))
        out["body"] = outreach.render_custom(template.body, fields)
        out["subject"] = outreach.render_custom(template.subject, fields) if template.subject else out["subject"]
        from app.services.llm import is_safe_copy
        if not is_safe_copy(out["body"]):
            raise messaging.MessageError("The template text failed the factual-claims check (unsupported claim of loss or guaranteed results).")
    return out


# ---------------------------------------------------------------- templates
class TemplateIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    kind: str
    channel: str = Field(pattern=CHANNEL_RE)
    language: str = "en"
    subject: str | None = Field(None, max_length=300)
    body: str = Field(min_length=1, max_length=5000)
    whatsapp_template_name: str | None = Field(None, max_length=200)


def _tpl(t: OutreachTemplate):
    return {"id": str(t.id), "name": t.name, "kind": t.kind, "channel": t.channel, "language": t.language,
            "subject": t.subject, "body": t.body, "whatsapp_template_name": t.whatsapp_template_name}


@router.post("/outreach/templates", status_code=201)
def create_template(body: TemplateIn, p: Principal = Depends(require_roles(*WRITE)), db: Session = Depends(get_db)):
    if body.kind not in messaging.KINDS:
        raise HTTPException(422, f"Unknown type. Use one of: {', '.join(messaging.KINDS)}.")
    if body.language not in messaging.LANGS:
        raise HTTPException(422, f"Unsupported language. Available: {', '.join(messaging.LANGS)}.")
    t = OutreachTemplate(org_id=p.org_id, created_by=p.user.id, **body.model_dump())
    db.add(t)
    db.commit()
    return _tpl(t)


@router.get("/outreach/templates")
def list_templates(p: Principal = Depends(require_roles(*READ)), db: Session = Depends(get_db)):
    return {"templates": [_tpl(t) for t in db.scalars(select(OutreachTemplate).where(
        OutreachTemplate.org_id == p.org_id, OutreachTemplate.deleted_at.is_(None)).order_by(OutreachTemplate.created_at.desc()))],
        "kinds": list(messaging.KINDS), "languages": messaging.LANGS}


@router.delete("/outreach/templates/{tid}", status_code=204)
def delete_template(tid: uuid.UUID, p: Principal = Depends(require_roles(*MANAGE)), db: Session = Depends(get_db)):
    t = db.scalar(select(OutreachTemplate).where(OutreachTemplate.id == tid, OutreachTemplate.org_id == p.org_id))
    if not t:
        raise HTTPException(404, "Template not found.")
    t.deleted_at = datetime.now(timezone.utc)
    db.commit()


# ---------------------------------------------------------------- preview
class PreviewIn(BaseModel):
    lead_id: uuid.UUID
    kind: str = "email_professional"
    language: str = "en"
    tone: str = "formal"
    service: str | None = None
    template_id: uuid.UUID | None = None


@router.post("/outreach/preview")
def preview(body: PreviewIn, p: Principal = Depends(require_roles(*WRITE)), db: Session = Depends(get_db)):
    biz = get_lead_or_404(db, p.org_id, body.lead_id)
    tpl = None
    if body.template_id:
        tpl = db.scalar(select(OutreachTemplate).where(OutreachTemplate.id == body.template_id, OutreachTemplate.org_id == p.org_id))
        if not tpl:
            raise HTTPException(404, "Template not found.")
    try:
        out = _gen(db, p, biz, body.kind, body.language, body.tone, body.service, tpl)
    except messaging.MessageError as exc:
        raise HTTPException(422, str(exc))
    out["note"] = "Review and edit before sending. Email footers (sender, address, unsubscribe) are added automatically at send time."
    return out


# ---------------------------------------------------------------- campaigns & messages
class CampaignIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    channel: str = Field(pattern=CHANNEL_RE)
    kind: str = "email_short_intro"
    language: str = "en"
    tone: str = "formal"
    service: str | None = None
    lead_ids: list[uuid.UUID] = Field(min_length=1, max_length=200)
    template_id: uuid.UUID | None = None
    scheduled_for: datetime | None = None


def _msg(m: OutreachMessage):
    return {"id": str(m.id), "lead_id": str(m.business_id), "channel": m.channel, "kind": m.kind, "language": m.language,
            "recipient": m.recipient, "subject": m.subject, "body": m.body, "status": m.status, "block_reason": m.block_reason,
            "error": m.error, "scheduled_for": m.scheduled_for.isoformat() if m.scheduled_for else None,
            "sent_at": m.sent_at.isoformat() if m.sent_at else None, "reply_sentiment": m.reply_sentiment,
            "evidence": m.evidence, "eligibility": m.eligibility, "campaign_id": str(m.campaign_id) if m.campaign_id else None}


@router.post("/outreach/campaigns", status_code=201)
def create_campaign(body: CampaignIn, request: Request, p: Principal = Depends(require_roles(*WRITE)), db: Session = Depends(get_db)):
    if body.kind not in messaging.KINDS or messaging.KINDS[body.kind][0] != ("linkedin" if body.channel == "linkedin" else "email"):
        if not (body.channel == "whatsapp" and messaging.KINDS.get(body.kind, ("",))[0] == "email"):
            raise HTTPException(422, "This message type does not fit the chosen channel.")
    tpl = None
    if body.template_id:
        tpl = db.scalar(select(OutreachTemplate).where(OutreachTemplate.id == body.template_id, OutreachTemplate.org_id == p.org_id))
        if not tpl:
            raise HTTPException(404, "Template not found.")
    camp = OutreachCampaign(org_id=p.org_id, name=body.name, channel=body.channel, kind=body.kind, language=body.language,
                            template_id=body.template_id, created_by=p.user.id, status="draft")
    db.add(camp)
    db.flush()
    created, skipped = [], []
    for lid in body.lead_ids:
        biz = db.scalar(select(Business).where(Business.id == lid, Business.org_id == p.org_id, Business.deleted_at.is_(None))
                        .options(selectinload(Business.contacts), selectinload(Business.locations)))
        if not biz:
            skipped.append({"lead_id": str(lid), "reason": "Lead not found."})
            continue
        try:
            out = _gen(db, p, biz, body.kind, body.language, body.tone, body.service, tpl)
        except messaging.MessageError as exc:
            skipped.append({"lead_id": str(lid), "reason": str(exc)})
            continue
        m = OutreachMessage(org_id=p.org_id, campaign_id=camp.id, business_id=biz.id, channel=body.channel, kind=body.kind,
                            language=body.language, recipient=outreach.pick_recipient(biz, body.channel), subject=out["subject"],
                            body=out["body"], template_id=body.template_id, status="draft", scheduled_for=body.scheduled_for,
                            evidence=out["evidence_used"], created_by=p.user.id)
        db.add(m)
        created.append(m)
    db.flush()
    write_audit(db, org_id=p.org_id, user_id=p.user.id, action="outreach.campaign_created", entity_type="outreach_campaign",
                entity_id=camp.id, changes={"channel": body.channel, "messages": len(created), "skipped": len(skipped)}, ip=client_ip(request))
    db.commit()
    return {"id": str(camp.id), "status": camp.status, "messages": [_msg(m) for m in created], "skipped": skipped,
            "next_step": "Review, edit and approve each message, then send."}


@router.get("/outreach/campaigns")
def list_campaigns(p: Principal = Depends(require_roles(*READ)), db: Session = Depends(get_db)):
    rows = db.scalars(select(OutreachCampaign).where(OutreachCampaign.org_id == p.org_id).order_by(OutreachCampaign.created_at.desc()).limit(100)).all()
    counts = {}
    for cid, st, n in db.execute(select(OutreachMessage.campaign_id, OutreachMessage.status, func.count()).where(
            OutreachMessage.org_id == p.org_id).group_by(OutreachMessage.campaign_id, OutreachMessage.status)).all():
        counts.setdefault(cid, {})[st] = n
    return [{"id": str(c.id), "name": c.name, "channel": c.channel, "language": c.language, "kind": c.kind, "status": c.status,
             "counts": counts.get(c.id, {}), "created_at": c.created_at.isoformat()} for c in rows]


@router.get("/outreach/campaigns/{cid}")
def get_campaign(cid: uuid.UUID, p: Principal = Depends(require_roles(*READ)), db: Session = Depends(get_db)):
    c = db.scalar(select(OutreachCampaign).where(OutreachCampaign.id == cid, OutreachCampaign.org_id == p.org_id))
    if not c:
        raise HTTPException(404, "Campaign not found.")
    msgs = db.scalars(select(OutreachMessage).where(OutreachMessage.campaign_id == cid, OutreachMessage.org_id == p.org_id)
                      .order_by(OutreachMessage.created_at)).all()
    names = {b.id: b.name for b in db.scalars(select(Business).where(Business.id.in_([m.business_id for m in msgs])))} if msgs else {}
    return {"id": str(c.id), "name": c.name, "status": c.status, "channel": c.channel,
            "messages": [{**_msg(m), "business_name": names.get(m.business_id)} for m in msgs]}


class MessagePatch(BaseModel):
    subject: str | None = Field(None, max_length=300)
    body: str | None = Field(None, min_length=1, max_length=5000)
    scheduled_for: datetime | None = None


def _own_msg(db, org_id, mid) -> OutreachMessage:
    m = db.scalar(select(OutreachMessage).where(OutreachMessage.id == mid, OutreachMessage.org_id == org_id))
    if not m:
        raise HTTPException(404, "Message not found.")
    return m


@router.patch("/outreach/messages/{mid}")
def edit_message(mid: uuid.UUID, body: MessagePatch, p: Principal = Depends(require_roles(*WRITE)), db: Session = Depends(get_db)):
    m = _own_msg(db, p.org_id, mid)
    if m.status in ("sent", "delivered", "read", "replied"):
        raise HTTPException(409, "A sent message cannot be edited.")
    data = body.model_dump(exclude_unset=True)
    if "body" in data or "subject" in data:
        from app.services.llm import is_safe_copy
        if not is_safe_copy(data.get("body", m.body)):
            raise HTTPException(422, "The text makes an unsupported claim (losses, revenue or guaranteed results). Rephrase it factually.")
        m.status, m.approved_by = "draft", None  # any edit requires fresh approval
    for k, v in data.items():
        setattr(m, k, v)
    db.commit()
    return _msg(m)


@router.post("/outreach/messages/{mid}/approve")
def approve_message(mid: uuid.UUID, p: Principal = Depends(require_roles(*WRITE)), db: Session = Depends(get_db)):
    m = _own_msg(db, p.org_id, mid)
    if m.status not in ("draft", "blocked", "failed"):
        raise HTTPException(409, f"A '{m.status}' message cannot be approved.")
    m.status, m.approved_by = "approved", p.user.id
    db.commit()
    return _msg(m)


class SendIn(BaseModel):
    campaign_id: uuid.UUID | None = None
    message_ids: list[uuid.UUID] = []


@router.post("/outreach/send")
def send(body: SendIn, p: Principal = Depends(require_roles(*MANAGE)), db: Session = Depends(get_db)):
    ids = list(body.message_ids)
    if body.campaign_id:
        c = db.scalar(select(OutreachCampaign).where(OutreachCampaign.id == body.campaign_id, OutreachCampaign.org_id == p.org_id))
        if not c:
            raise HTTPException(404, "Campaign not found.")
        ids += [m for m in db.scalars(select(OutreachMessage.id).where(
            OutreachMessage.campaign_id == c.id, OutreachMessage.org_id == p.org_id, OutreachMessage.status == "approved"))]
    if not ids:
        raise HTTPException(422, "Nothing to send: approve at least one message first.")
    results = outreach.send_batch(db, p.org_id, list(dict.fromkeys(ids)), p.user.id)
    summary: dict = {}
    for r in results:
        summary[r["status"]] = summary.get(r["status"], 0) + 1
    return {"results": results, "summary": summary}


@router.post("/outreach/messages/{mid}/mark-sent")
def mark_manual_sent(mid: uuid.UUID, p: Principal = Depends(require_roles(*WRITE)), db: Session = Depends(get_db)):
    """For manual channels (LinkedIn): the person sent it themselves; we only record it."""
    m = _own_msg(db, p.org_id, mid)
    if m.channel != "linkedin":
        raise HTTPException(409, "Only LinkedIn messages are sent manually.")
    m.status, m.sent_at = "sent", datetime.now(timezone.utc)
    log_activity(db, p.org_id, m.business_id, "outreach", "LinkedIn message sent manually", p.user.id)
    db.commit()
    return _msg(m)


def _campaign_state(cid, state, p, db):
    c = db.scalar(select(OutreachCampaign).where(OutreachCampaign.id == cid, OutreachCampaign.org_id == p.org_id))
    if not c:
        raise HTTPException(404, "Campaign not found.")
    c.status = state
    write_audit(db, org_id=p.org_id, user_id=p.user.id, action=f"outreach.campaign_{state}", entity_type="outreach_campaign", entity_id=c.id)
    db.commit()
    return {"id": str(c.id), "status": c.status}


@router.post("/outreach/campaigns/{cid}/pause")
def pause_campaign(cid: uuid.UUID, p: Principal = Depends(require_roles(*MANAGE)), db: Session = Depends(get_db)):
    return _campaign_state(cid, "paused", p, db)


@router.post("/outreach/campaigns/{cid}/resume")
def resume_campaign(cid: uuid.UUID, p: Principal = Depends(require_roles(*MANAGE)), db: Session = Depends(get_db)):
    return _campaign_state(cid, "active", p, db)


@router.post("/outreach/campaigns/{cid}/stop")
def stop_campaign(cid: uuid.UUID, p: Principal = Depends(require_roles(*MANAGE)), db: Session = Depends(get_db)):
    return _campaign_state(cid, "stopped", p, db)


# ---------------------------------------------------------------- emergency stop & settings
@router.post("/outreach/emergency-stop")
def emergency_stop(request: Request, p: Principal = Depends(require_roles(*ADMIN)), db: Session = Depends(get_db)):
    s = outreach.get_outreach_settings(db, p.org_id)
    s.paused, s.paused_by, s.paused_at = True, p.user.id, datetime.now(timezone.utc)
    for c in db.scalars(select(OutreachCampaign).where(OutreachCampaign.org_id == p.org_id, OutreachCampaign.status.in_(["active", "draft"]))):
        c.status = "paused"
    write_audit(db, org_id=p.org_id, user_id=p.user.id, action="outreach.emergency_stop", entity_type="outreach_settings", ip=client_ip(request))
    db.commit()
    return {"paused": True}


@router.post("/outreach/resume")
def resume_outreach(request: Request, p: Principal = Depends(require_roles(*ADMIN)), db: Session = Depends(get_db)):
    s = outreach.get_outreach_settings(db, p.org_id)
    s.paused = False
    write_audit(db, org_id=p.org_id, user_id=p.user.id, action="outreach.resumed", entity_type="outreach_settings", ip=client_ip(request))
    db.commit()
    return {"paused": False, "note": "Paused campaigns stay paused until you resume each one."}


class SettingsIn(BaseModel):
    sender_name: str | None = Field(None, max_length=200)
    postal_address: str | None = Field(None, max_length=500)
    hourly_limit: int | None = Field(None, ge=1, le=1000)
    daily_limit: int | None = Field(None, ge=1, le=10000)


@router.get("/outreach/settings")
def get_settings_route(p: Principal = Depends(require_roles(*READ)), db: Session = Depends(get_db)):
    s = outreach.get_outreach_settings(db, p.org_id)
    db.commit()
    return {"paused": s.paused, "sender_name": s.sender_name, "postal_address": s.postal_address,
            "hourly_limit": s.hourly_limit, "daily_limit": s.daily_limit}


@router.put("/outreach/settings")
def put_settings(body: SettingsIn, p: Principal = Depends(require_roles(*ADMIN)), db: Session = Depends(get_db)):
    s = outreach.get_outreach_settings(db, p.org_id)
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(s, k, v)
    db.commit()
    return get_settings_route(p, db)


class ReplyIn(BaseModel):
    lead_id: uuid.UUID
    channel: str = Field(pattern=CHANNEL_RE)
    text: str = Field(min_length=1, max_length=4000)


@router.post("/outreach/replies", status_code=201)
def log_reply(body: ReplyIn, p: Principal = Depends(require_roles(*WRITE)), db: Session = Depends(get_db)):
    """Email and LinkedIn replies arrive outside the platform; log them here so opt-outs are honoured."""
    biz = get_lead_or_404(db, p.org_id, body.lead_id)
    contact = outreach.pick_recipient(biz, body.channel)
    if not contact:
        raise HTTPException(422, f"This lead has no {body.channel} contact on record.")
    return outreach.record_inbound(db, p.org_id, body.channel, contact, body.text)


@router.get("/outreach/conversations")
def conversations(p: Principal = Depends(require_roles(*READ)), db: Session = Depends(get_db)):
    from app.models import ConversationMessage
    rows = db.scalars(select(Conversation).where(Conversation.org_id == p.org_id).order_by(Conversation.last_message_at.desc().nulls_last()).limit(50)).all()
    out = []
    for c in rows:
        last = db.scalar(select(ConversationMessage).where(ConversationMessage.conversation_id == c.id).order_by(ConversationMessage.created_at.desc()))
        out.append({"id": str(c.id), "lead_id": str(c.business_id) if c.business_id else None, "channel": c.channel,
                    "contact": c.contact_value, "last_message": last.body[:200] if last else None,
                    "last_message_at": c.last_message_at.isoformat() if c.last_message_at else None})
    return out


# ---------------------------------------------------------------- country compliance
@router.get("/compliance/countries")
def countries_status(p: Principal = Depends(require_roles(*READ)), db: Session = Depends(get_db)):
    acts = {a.country_code: a for a in db.scalars(select(CountryActivation).where(CountryActivation.org_id == p.org_id))}
    out = []
    for cc, c in COUNTRIES.items():
        a = acts.get(cc)
        out.append({"code": cc, "name": c.name, "currency": c.currency, "activated": a is not None,
                    "reviewer_name": a.reviewer_name if a else None, "overrides": a.overrides if a else {},
                    "rules": {ch: {"requires_consent": r.get("requires_consent"), "overridable": r.get("overridable", False),
                                   "automated": ch in compliance.AUTOMATED_CHANNELS, "notes": r.get("notes", [])}
                              for ch, r in compliance.RULES.get(cc, compliance.STRICT_DEFAULT).items()},
                    "disclaimer": "Starting configuration, not legal advice. Have it reviewed before activating."})
    return out


class ActivateIn(BaseModel):
    reviewer_name: str = Field(min_length=2, max_length=200)
    review_note: str = Field(min_length=10, max_length=2000)
    confirm_legal_review: bool
    overrides: dict[str, dict] = {}


@router.post("/compliance/countries/{cc}/activate")
def activate_country(cc: str, body: ActivateIn, request: Request, p: Principal = Depends(require_roles("owner")), db: Session = Depends(get_db)):
    cc = cc.upper()
    if cc not in COUNTRIES:
        raise HTTPException(404, "Unknown country.")
    if not body.confirm_legal_review:
        raise HTTPException(422, "Activation requires confirming that the country rules have been legally reviewed.")
    for ch, ov in body.overrides.items():
        if not compliance.RULES.get(cc, {}).get(ch, {}).get("overridable") or set(ov) - {"requires_consent"}:
            raise HTTPException(422, f"The {ch} rule cannot be overridden.")
    a = db.scalar(select(CountryActivation).where(CountryActivation.org_id == p.org_id, CountryActivation.country_code == cc))
    if not a:
        a = CountryActivation(org_id=p.org_id, country_code=cc)
        db.add(a)
    a.reviewer_name, a.review_note, a.overrides, a.activated_by = body.reviewer_name, body.review_note, body.overrides, p.user.id
    write_audit(db, org_id=p.org_id, user_id=p.user.id, action="compliance.country_activated", entity_type="country",
                entity_id=cc, changes={"reviewer": body.reviewer_name, "overrides": body.overrides}, ip=client_ip(request))
    db.commit()
    return {"country": cc, "activated": True}


@router.delete("/compliance/countries/{cc}/activate", status_code=204)
def deactivate_country(cc: str, p: Principal = Depends(require_roles("owner")), db: Session = Depends(get_db)):
    a = db.scalar(select(CountryActivation).where(CountryActivation.org_id == p.org_id, CountryActivation.country_code == cc.upper()))
    if a:
        db.delete(a)
        write_audit(db, org_id=p.org_id, user_id=p.user.id, action="compliance.country_deactivated", entity_type="country", entity_id=cc.upper())
        db.commit()
