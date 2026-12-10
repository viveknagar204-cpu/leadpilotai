"""Outbound events to n8n (or any webhook) so teams can build their own workflows. Optional and failure-tolerant."""
import hashlib
import hmac
import json
import uuid

import httpx
from sqlalchemy.orm import Session

from app.services.api_usage import log_api_call
from app.services.integrations import get_credentials, is_connected

_TRANSPORT: httpx.BaseTransport | None = None


def _post(url: str, event: str, payload: dict) -> int:
    body = json.dumps({"event": event, "data": payload}, default=str)
    with httpx.Client(timeout=10, transport=_TRANSPORT) as c:
        return c.post(url, content=body, headers={"Content-Type": "application/json"}).status_code


def emit_event(db: Session, org_id: uuid.UUID, event: str, payload: dict) -> bool:
    if not is_connected(db, org_id, "n8n"):
        return False
    url = get_credentials(db, org_id, "n8n").get("webhook_url")
    try:
        code = _post(url, event, payload)
        log_api_call(db, org_id, "n8n", event, "ok" if code < 400 else "error", code)
        return code < 400
    except httpx.HTTPError as exc:
        log_api_call(db, org_id, "n8n", event, "error", error=exc.__class__.__name__)
        return False


def test_webhook(creds: dict) -> tuple[bool, str | None]:
    if not creds.get("webhook_url", "").startswith("https://"):
        return False, "Webhook URL must start with https://"
    try:
        code = _post(creds["webhook_url"], "ping", {})
        return (True, None) if code < 400 else (False, f"Webhook returned {code}.")
    except httpx.HTTPError as exc:
        return False, f"Could not reach webhook ({exc.__class__.__name__})."
