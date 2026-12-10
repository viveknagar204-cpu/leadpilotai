"""WhatsApp Business Cloud API (official). Business-initiated messages use approved templates only;
free-form text is allowed only inside the 24h customer-service window opened by an inbound message."""
import hashlib
import hmac

import httpx

from app.core.config import get_settings

_TRANSPORT: httpx.BaseTransport | None = None


class WhatsAppError(Exception):
    pass


def _post(creds: dict, payload: dict) -> str:
    url = f"{get_settings().whatsapp_graph_url}/{creds['phone_number_id']}/messages"
    try:
        with httpx.Client(timeout=20, transport=_TRANSPORT) as c:
            r = c.post(url, json={"messaging_product": "whatsapp", **payload},
                       headers={"Authorization": f"Bearer {creds['access_token']}"})
    except httpx.HTTPError as exc:
        raise WhatsAppError(f"Network error ({exc.__class__.__name__}).")
    if r.status_code != 200:
        try:
            msg = r.json().get("error", {}).get("message", "")
        except ValueError:
            msg = ""
        raise WhatsAppError(f"WhatsApp returned {r.status_code}. {msg}".strip())
    msgs = r.json().get("messages") or []
    if not msgs:
        raise WhatsAppError("WhatsApp did not return a message id.")
    return msgs[0]["id"]


def send_template(creds: dict, to: str, template_name: str, language: str, params: list[str]) -> str:
    comps = [{"type": "body", "parameters": [{"type": "text", "text": p} for p in params]}] if params else []
    return _post(creds, {"to": to.lstrip("+"), "type": "template",
                         "template": {"name": template_name, "language": {"code": language}, "components": comps}})


def send_text(creds: dict, to: str, body: str) -> str:
    return _post(creds, {"to": to.lstrip("+"), "type": "text", "text": {"body": body}})


def test_whatsapp(creds: dict) -> tuple[bool, str | None]:
    if not creds.get("access_token") or not creds.get("phone_number_id"):
        return False, "Access token and phone number ID are required."
    try:
        with httpx.Client(timeout=15, transport=_TRANSPORT) as c:
            r = c.get(f"{get_settings().whatsapp_graph_url}/{creds['phone_number_id']}",
                      params={"fields": "display_phone_number"}, headers={"Authorization": f"Bearer {creds['access_token']}"})
    except httpx.HTTPError as exc:
        return False, f"Network error ({exc.__class__.__name__})."
    return (True, None) if r.status_code == 200 else (False, f"WhatsApp returned {r.status_code}.")


def verify_signature(app_secret: str, raw_body: bytes, header: str | None) -> bool:
    if not app_secret or not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.split("=", 1)[1])
