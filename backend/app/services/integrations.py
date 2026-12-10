"""Integration registry + credential storage. Status is only 'connected' after a real successful test."""
import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.crypto import decrypt_json, encrypt_json
from app.models import Integration

PROVIDERS: dict[str, dict] = {
    "google_places": {"label": "Google Places API", "fields": ["api_key"], "secret": ["api_key"]},
    "pagespeed": {"label": "Google PageSpeed Insights", "fields": ["api_key"], "secret": ["api_key"]},
    "llm": {"label": "AI model provider", "fields": ["provider", "api_key", "model", "base_url"], "secret": ["api_key"]},
    "smtp": {"label": "Email (SMTP)", "fields": ["host", "port", "username", "password", "from_email", "from_name", "postal_address"],
             "secret": ["password"]},
    "whatsapp": {"label": "WhatsApp Business Cloud API",
                 "fields": ["access_token", "phone_number_id", "app_secret", "verify_token"],
                 "secret": ["access_token", "app_secret", "verify_token"]},
    "n8n": {"label": "n8n webhook", "fields": ["webhook_url"], "secret": ["webhook_url"]},
}


def get_integration(db: Session, org_id: uuid.UUID, provider: str) -> Integration | None:
    return db.scalar(select(Integration).where(Integration.org_id == org_id, Integration.provider == provider))


def get_credentials(db: Session, org_id: uuid.UUID, provider: str) -> dict:
    integ = get_integration(db, org_id, provider)
    return decrypt_json(integ.encrypted_credentials) if integ else {}


def is_connected(db: Session, org_id: uuid.UUID, provider: str) -> bool:
    integ = get_integration(db, org_id, provider)
    return bool(integ and integ.status == "connected")


def save_credentials(db: Session, org_id: uuid.UUID, provider: str, creds: dict) -> Integration:
    spec = PROVIDERS[provider]
    clean = {k: str(v).strip() for k, v in creds.items() if k in spec["fields"] and str(v).strip()}
    integ = get_integration(db, org_id, provider)
    if not integ:
        integ = Integration(org_id=org_id, provider=provider)
        db.add(integ)
    existing = decrypt_json(integ.encrypted_credentials)
    merged = {**existing, **clean}  # blank fields keep the stored value
    integ.encrypted_credentials = encrypt_json(merged)
    integ.status = "configured"  # not "connected" until tested with the real provider
    integ.last_error = None
    db.flush()
    return integ


def describe(integ: Integration | None, provider: str) -> dict:
    spec = PROVIDERS[provider]
    creds = decrypt_json(integ.encrypted_credentials) if integ else {}
    masked = {}
    for f in spec["fields"]:
        v = creds.get(f)
        if not v:
            masked[f] = None
        elif f in spec["secret"]:
            masked[f] = "••••" + v[-4:] if len(v) > 8 else "••••"
        else:
            masked[f] = v
    return {"provider": provider, "label": spec["label"], "status": integ.status if integ else "disconnected",
            "fields": spec["fields"], "values": masked,
            "last_tested_at": integ.last_tested_at.isoformat() if integ and integ.last_tested_at else None,
            "last_error": integ.last_error if integ else None}


def mark_test(db: Session, integ: Integration, ok: bool, error: str | None = None) -> None:
    integ.status = "connected" if ok else "error"
    integ.last_error = None if ok else (error or "Test failed")[:500]
    integ.last_tested_at = datetime.now(timezone.utc)
