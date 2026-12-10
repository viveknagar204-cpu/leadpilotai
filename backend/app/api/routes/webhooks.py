import json

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.connectors.whatsapp import verify_signature
from app.core.crypto import decrypt_json
from app.core.db import get_db
from app.models import Integration, OutreachMessage
from app.services import outreach
from app.services.api_usage import log_api_call
from app.api.deps import auth_rate_limit
from datetime import datetime, timezone
import hmac

router = APIRouter(tags=["webhooks"])
STATUS_MAP = {"sent": "sent", "delivered": "delivered", "read": "read", "failed": "failed"}


def _org_for_phone_number(db: Session, phone_number_id: str):
    for integ in db.scalars(select(Integration).where(Integration.provider == "whatsapp", Integration.status == "connected")):
        creds = decrypt_json(integ.encrypted_credentials)
        if creds.get("phone_number_id") == phone_number_id:
            return integ, creds
    return None, {}


@router.get("/webhooks/whatsapp")
def whatsapp_verify(db: Session = Depends(get_db), mode: str = Query(None, alias="hub.mode"),
                    token: str = Query(None, alias="hub.verify_token"), challenge: str = Query(None, alias="hub.challenge")):
    if mode == "subscribe" and token and challenge:
        for integ in db.scalars(select(Integration).where(Integration.provider == "whatsapp")):
            vt = decrypt_json(integ.encrypted_credentials).get("verify_token", "")
            if vt and hmac.compare_digest(vt, token):
                return Response(challenge, media_type="text/plain")
    raise HTTPException(403, "Verification failed.")


@router.post("/webhooks/whatsapp")
async def whatsapp_events(request: Request, db: Session = Depends(get_db)):
    raw = await request.body()
    try:
        payload = json.loads(raw)
        changes = [c for e in payload.get("entry", []) for c in e.get("changes", [])]
        phone_id = changes[0]["value"]["metadata"]["phone_number_id"]
    except (ValueError, KeyError, IndexError, TypeError):
        raise HTTPException(400, "Malformed payload.")
    integ, creds = _org_for_phone_number(db, phone_id)
    # Nothing is processed unless the signature matches that organization's app secret.
    if not integ or not verify_signature(creds.get("app_secret", ""), raw, request.headers.get("X-Hub-Signature-256")):
        raise HTTPException(403, "Invalid signature.")
    log_api_call(db, integ.org_id, "whatsapp", "webhook", "ok")
    now = datetime.now(timezone.utc)
    for ch in changes:
        v = ch.get("value", {})
        for st in v.get("statuses", []):
            m = db.scalar(select(OutreachMessage).where(OutreachMessage.org_id == integ.org_id, OutreachMessage.provider_message_id == st.get("id")))
            new = STATUS_MAP.get(st.get("status"))
            if m and new and m.status in ("sent", "delivered", "read", "failed") and not (m.status == "read" and new == "delivered"):
                m.status = new
                if new in ("delivered", "read") and not m.delivered_at:
                    m.delivered_at = now
                if new == "failed":
                    m.error = (st.get("errors") or [{}])[0].get("title", "Delivery failed")
        for im in v.get("messages", []):
            if im.get("type") == "text":
                outreach.record_inbound(db, integ.org_id, "whatsapp", "+" + im["from"].lstrip("+"), im["text"]["body"], im.get("id"), now)
    db.commit()
    return {"ok": True}


_PAGE = "<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>Unsubscribe</title><body style='font-family:system-ui;max-width:480px;margin:15vh auto;padding:0 1rem'>{}</body>"


def _do_unsub(db: Session, token: str) -> bool:
    data = outreach.read_unsub_token(token)
    if not data:
        return False
    outreach.suppress(db, data["org_id"], data["channel"], data["value"], "opt_out", "Unsubscribed via email link")
    from app.services.audit import write_audit
    write_audit(db, org_id=data["org_id"], user_id=None, action="suppression.unsubscribe_link", entity_type="suppression")
    db.commit()
    return True


@router.get("/unsubscribe/{token}", response_class=HTMLResponse, dependencies=[Depends(auth_rate_limit)])
def unsubscribe_page(token: str, db: Session = Depends(get_db)):
    if _do_unsub(db, token):
        return _PAGE.format("<h1>You're unsubscribed</h1><p>You will not receive further emails from us.</p>")
    return HTMLResponse(_PAGE.format("<h1>Link not valid</h1><p>This unsubscribe link is invalid or damaged.</p>"), status_code=400)


@router.post("/unsubscribe/{token}", dependencies=[Depends(auth_rate_limit)])
def unsubscribe_one_click(token: str, db: Session = Depends(get_db)):
    if not _do_unsub(db, token):
        raise HTTPException(400, "Invalid link.")
    return {"unsubscribed": True}
