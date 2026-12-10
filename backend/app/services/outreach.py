"""Outreach pipeline. Every send re-checks everything, in order, and FAILS CLOSED:
emergency stop -> campaign state -> country activation -> recipient -> consent/suppression (country rules)
-> sender identity / template rules -> sending hours -> rate limits -> connector. Nothing is simulated:
a message is only 'sent' when a real connector accepted it."""
import base64
import hashlib
import hmac
import json
import re
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, selectinload

from app.connectors import email_smtp, whatsapp
from app.core.config import get_settings
from app.models import (AiRecommendation, Business, BusinessContact, Conversation, ConversationMessage, CountryActivation,
                        OutreachCampaign, OutreachConsent, OutreachMessage, OutreachSettings, SuppressionEntry, Task, utcnow)
from app.services import compliance
from app.services.api_usage import log_api_call
from app.services.audit import write_audit
from app.services.crm import log_activity, notify
from app.services.eligibility import check_eligibility
from app.services.events import emit_event
from app.services.integrations import get_credentials, is_connected

SENDABLE = {"approved", "blocked", "failed"}


def _aware(dt):
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def get_outreach_settings(db: Session, org_id: uuid.UUID) -> OutreachSettings:
    s = db.scalar(select(OutreachSettings).where(OutreachSettings.org_id == org_id))
    if not s:
        s = OutreachSettings(org_id=org_id)
        db.add(s)
        db.flush()
    return s


# ---------------------------------------------------------------- unsubscribe tokens
def make_unsub_token(org_id: uuid.UUID, channel: str, value: str) -> str:
    payload = base64.urlsafe_b64encode(json.dumps({"o": str(org_id), "c": channel, "v": value}).encode()).decode().rstrip("=")
    sig = hmac.new(get_settings().secret_key.encode(), payload.encode(), hashlib.sha256).hexdigest()[:32]
    return f"{payload}.{sig}"


def read_unsub_token(token: str) -> dict | None:
    try:
        payload, sig = token.rsplit(".", 1)
        good = hmac.new(get_settings().secret_key.encode(), payload.encode(), hashlib.sha256).hexdigest()[:32]
        if not hmac.compare_digest(sig, good):
            return None
        d = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        return {"org_id": uuid.UUID(d["o"]), "channel": d["c"], "value": d["v"]}
    except (ValueError, KeyError, json.JSONDecodeError):
        return None


def suppress(db: Session, org_id: uuid.UUID, channel: str, value: str, reason: str, note: str | None = None) -> None:
    if not db.scalar(select(SuppressionEntry.id).where(SuppressionEntry.org_id == org_id, SuppressionEntry.channel == channel,
                                                        SuppressionEntry.value == value)):
        db.add(SuppressionEntry(org_id=org_id, channel=channel, value=value, reason=reason, note=note))
        db.flush()
    db.add(OutreachConsent(org_id=org_id, channel=channel, value=value, status="withdrawn", basis="express",
                           evidence={"source": note or reason}, granted_at=utcnow()))


# ---------------------------------------------------------------- helpers
def primary_country(biz: Business) -> str | None:
    loc = next((l for l in biz.locations if l.is_primary), biz.locations[0] if biz.locations else None)
    return loc.country_code if loc else None


def pick_recipient(biz: Business, channel: str) -> str | None:
    kind = "email" if channel == "email" else "phone" if channel in ("whatsapp", "sms", "phone") else None
    return next((c.normalized_value for c in biz.contacts if c.kind == kind and c.deleted_at is None), None) if kind else None


def render_custom(body: str, fields: dict) -> str:
    """Fills {name}-style placeholders from an allow-list only (no attribute access, no formatting tricks)."""
    return re.sub(r"\{(\w+)\}", lambda m: str(fields.get(m.group(1), m.group(0))) if m.group(1) in fields else m.group(0), body)


def _count_sent(db: Session, org_id: uuid.UUID, channel: str, since: datetime) -> int:
    return db.scalar(select(func.count()).select_from(OutreachMessage).where(
        OutreachMessage.org_id == org_id, OutreachMessage.channel == channel, OutreachMessage.sent_at >= since)) or 0


# ---------------------------------------------------------------- the gate + send
def send_message(db: Session, org_id: uuid.UUID, message_id: uuid.UUID, user_id: uuid.UUID | None, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    msg = db.scalar(select(OutreachMessage).where(OutreachMessage.id == message_id, OutreachMessage.org_id == org_id))
    if not msg:
        return {"id": str(message_id), "status": "not_found", "reason": "Message not found."}
    if msg.status not in SENDABLE:
        return {"id": str(msg.id), "status": msg.status, "reason": f"Only approved messages can be sent (this one is '{msg.status}')."}
    settings = get_outreach_settings(db, org_id)  # re-read on every message so an emergency stop takes effect immediately
    db.refresh(settings)
    biz = db.scalar(select(Business).where(Business.id == msg.business_id, Business.org_id == org_id, Business.deleted_at.is_(None))
                    .options(selectinload(Business.locations), selectinload(Business.contacts)))

    def block(reasons: list[str], elig: dict | None = None, defer: bool = False):
        msg.eligibility = {**(elig or {}), "eligible": False, "reasons": reasons, "checked_at": now.isoformat()}
        if defer:
            return {"id": str(msg.id), "status": msg.status, "deferred": True, "reason": reasons[0]}
        msg.status, msg.block_reason = "blocked", " ".join(reasons)
        write_audit(db, org_id=org_id, user_id=user_id, action="outreach.blocked", entity_type="outreach_message",
                    entity_id=msg.id, changes={"reasons": reasons, "channel": msg.channel})
        db.commit()
        return {"id": str(msg.id), "status": "blocked", "reason": msg.block_reason}

    if settings.paused:
        return block(["Emergency stop is active. Nothing can be sent until an admin resumes outreach."])
    if not biz:
        return block(["Lead no longer exists."])
    if msg.channel not in compliance.AUTOMATED_CHANNELS:
        return block([f"{msg.channel} messages are sent manually; the platform does not automate this channel."])
    camp = db.get(OutreachCampaign, msg.campaign_id) if msg.campaign_id else None
    if camp:
        if camp.status in ("paused", "stopped"):
            return block([f"The campaign is {camp.status}."])
        if camp.status == "draft":
            camp.status, camp.started_at = "active", now

    cc = primary_country(biz)
    if not cc:
        return block(["The business country is unknown, so country rules cannot be applied."])
    act = db.scalar(select(CountryActivation).where(CountryActivation.org_id == org_id, CountryActivation.country_code == cc))
    if not act:
        return block([f"Outreach for {cc} is not activated. A legal review of the country rules must be recorded first."])
    recipient = msg.recipient or pick_recipient(biz, msg.channel)
    if not recipient:
        return block([f"No {msg.channel} contact is on record for this business."])
    msg.recipient = recipient

    elig = check_eligibility(db, org_id, msg.channel, recipient, now=now, country_code=cc, overrides=act.overrides)
    elig_info = {"country": cc}
    if not elig.eligible:
        return block(elig.reasons, elig_info)

    rule = compliance.rules_for(cc, msg.channel, act.overrides)
    creds = get_credentials(db, org_id, "smtp" if msg.channel == "email" else "whatsapp")
    connected = is_connected(db, org_id, "smtp" if msg.channel == "email" else "whatsapp")
    if not connected:
        return block([f"{'Email (SMTP)' if msg.channel == 'email' else 'WhatsApp'} is not connected. Add credentials and run the connection test."], elig_info)

    template = None
    if msg.channel == "email":
        if not settings.sender_name or not settings.postal_address or not creds.get("from_email"):
            return block(["Sender name and postal address (and a From address) must be set before sending marketing email."], elig_info)
    else:
        convo = db.scalar(select(Conversation).where(Conversation.org_id == org_id, Conversation.channel == "whatsapp",
                                                     Conversation.contact_value == recipient))
        in_window = bool(convo and convo.last_inbound_at and now - _aware(convo.last_inbound_at) < timedelta(hours=24))
        if not in_window:
            from app.models import OutreachTemplate
            template = db.get(OutreachTemplate, msg.template_id) if msg.template_id else None
            if not template or not template.whatsapp_template_name:
                return block(["WhatsApp business-initiated messages require a Meta-approved template. Attach one to this message."], elig_info)
        if not compliance.in_send_window(cc, rule.get("window"), now):
            return block(["Outside permitted sending hours for this country; it will be retried in the window."], elig_info, defer=True)

    st = settings
    if _count_sent(db, org_id, msg.channel, now - timedelta(hours=1)) >= st.hourly_limit:
        return block([f"Hourly sending limit ({st.hourly_limit}) reached."], elig_info, defer=True)
    if _count_sent(db, org_id, msg.channel, now - timedelta(days=1)) >= st.daily_limit:
        return block([f"Daily sending limit ({st.daily_limit}) reached."], elig_info, defer=True)

    try:
        if msg.channel == "email":
            url = f"{get_settings().public_base_url}/api/v1/unsubscribe/{make_unsub_token(org_id, 'email', recipient)}"
            footer = (f"\n\n--\n{st.sender_name}\n{st.postal_address}\n"
                      f"To stop receiving emails from us, unsubscribe here: {url}")
            provider_id = email_smtp.send_email(creds, recipient, msg.subject or "(no subject)", msg.body + footer, url)
            log_api_call(db, org_id, "smtp", "send", "ok")
        else:
            if template is None:
                provider_id = whatsapp.send_text(creds, recipient, msg.body)
            else:
                provider_id = whatsapp.send_template(creds, recipient, template.whatsapp_template_name, msg.language,
                                                      [biz.name, msg.body[:900]])
            log_api_call(db, org_id, "whatsapp", "messages", "ok")
    except (email_smtp.EmailError, whatsapp.WhatsAppError) as exc:
        log_api_call(db, org_id, "smtp" if msg.channel == "email" else "whatsapp", "send", "error", error=str(exc))
        msg.status, msg.error = "failed", str(exc)
        db.commit()
        return {"id": str(msg.id), "status": "failed", "reason": str(exc)}

    msg.status, msg.provider_message_id, msg.sent_at, msg.error, msg.block_reason = "sent", provider_id, now, None, None
    msg.eligibility = {"eligible": True, "reasons": [], "checked_at": now.isoformat(), "country": cc}
    log_activity(db, org_id, biz.id, "outreach", f"{msg.channel} message sent: {msg.subject or msg.body[:80]}", user_id,
                 meta={"message_id": str(msg.id)})
    if biz.stage in ("new", "discovered", "analyzed", "verified", "qualified", "contact_eligible"):
        biz.stage = "contacted"
    write_audit(db, org_id=org_id, user_id=user_id, action="outreach.sent", entity_type="outreach_message", entity_id=msg.id,
                changes={"channel": msg.channel, "country": cc})
    db.commit()
    return {"id": str(msg.id), "status": "sent"}


def send_batch(db: Session, org_id: uuid.UUID, message_ids: list[uuid.UUID], user_id: uuid.UUID | None) -> list[dict]:
    now = datetime.now(timezone.utc)
    out = []
    for mid in message_ids:
        m = db.scalar(select(OutreachMessage).where(OutreachMessage.id == mid, OutreachMessage.org_id == org_id))
        if m and m.scheduled_for and _aware(m.scheduled_for) > now:
            out.append({"id": str(mid), "status": m.status, "scheduled": True, "reason": "Scheduled for later."})
            continue
        out.append(send_message(db, org_id, mid, user_id))
    return out


def process_due_messages(db: Session) -> int:
    """Worker entry point: send approved messages whose scheduled time has arrived."""
    now = datetime.now(timezone.utc)
    rows = db.execute(select(OutreachMessage.id, OutreachMessage.org_id).where(
        OutreachMessage.status == "approved", OutreachMessage.scheduled_for.is_not(None), OutreachMessage.scheduled_for <= now).limit(200)).all()
    for mid, oid in rows:
        send_message(db, oid, mid, None)
    return len(rows)


# ---------------------------------------------------------------- replies
OPT_OUT = re.compile(r"\b(stop|unsubscribe|remove me|do not contact|don'?t contact|opt.?out|band karo|arr[êe]tez|d[ée]sabonn|desuscrib|dar de baja)\b|बंद करो|नहीं चाहिए", re.I)
NEGATIVE = re.compile(r"not interested|no thanks|no thank you|leave me alone|me interesa no|pas int[ée]ress|no me interesa|रुचि नहीं", re.I)
POSITIVE = re.compile(r"\b(interested|yes|sure|call me|demo|pricing|price|quote|tell me more|let'?s talk|schedule|haan|ok(ay)?)\b|रुचि है|int[ée]ress[ée]|me interesa|cu[áa]nto", re.I)


def classify_reply(text: str) -> str:
    if OPT_OUT.search(text) or NEGATIVE.search(text):
        return "negative"
    return "positive" if POSITIVE.search(text) else "neutral"


def record_inbound(db: Session, org_id: uuid.UUID, channel: str, contact_value: str, text: str,
                   provider_id: str | None = None, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    contact = db.scalar(select(BusinessContact).where(BusinessContact.org_id == org_id, BusinessContact.normalized_value == contact_value,
                                                      BusinessContact.deleted_at.is_(None)))
    biz = db.get(Business, contact.business_id) if contact else None
    convo = db.scalar(select(Conversation).where(Conversation.org_id == org_id, Conversation.channel == channel, Conversation.contact_value == contact_value))
    if not convo:
        convo = Conversation(org_id=org_id, business_id=biz.id if biz else None, channel=channel, contact_value=contact_value)
        db.add(convo)
        db.flush()
    convo.last_inbound_at = convo.last_message_at = now
    db.add(ConversationMessage(org_id=org_id, conversation_id=convo.id, direction="in", body=text[:4000], provider_message_id=provider_id))

    sentiment = classify_reply(text)
    last = db.scalar(select(OutreachMessage).where(OutreachMessage.org_id == org_id, OutreachMessage.recipient == contact_value,
                                                    OutreachMessage.channel == channel, OutreachMessage.sent_at.is_not(None))
                     .order_by(OutreachMessage.sent_at.desc()))
    if last:
        last.status, last.replied_at, last.reply_sentiment = "replied", now, sentiment
    if OPT_OUT.search(text) or sentiment == "negative":
        suppress(db, org_id, channel, contact_value, "opt_out", "Recipient asked to stop / declined by reply")
    if biz:
        log_activity(db, org_id, biz.id, "reply", f"Reply received on {channel} ({sentiment}): {text[:140]}", None)
        owner = biz.owner_id
        if sentiment == "positive":
            if biz.stage in ("new", "discovered", "analyzed", "verified", "qualified", "contact_eligible", "contacted"):
                biz.stage = "interested"
            db.add(Task(org_id=org_id, business_id=biz.id, assignee_id=owner, title=f"Reply to {biz.name}", kind="follow_up", due_at=now))
        elif sentiment == "negative":
            biz.stage = "not_interested"
        notify(db, org_id, owner, "reply_received", f"{biz.name} replied ({sentiment})", f"/leads/{biz.id}")
        emit_event(db, org_id, "reply.received", {"business_id": str(biz.id), "sentiment": sentiment, "channel": channel})
    db.commit()
    return {"sentiment": sentiment, "matched_business": bool(biz), "suppressed": sentiment == "negative"}
