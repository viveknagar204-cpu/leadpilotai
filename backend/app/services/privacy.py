"""Privacy workflows: erase a person's contact data on request and enforce consent-record retention."""
import hashlib
import uuid
from datetime import datetime, timezone

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.models import (BusinessContact, Conversation, ConversationMessage, OutreachConsent, OutreachMessage,
                        SuppressionEntry)
from app.services.audit import write_audit


def value_fingerprint(value: str) -> str:
    return hashlib.sha256(value.lower().encode()).hexdigest()[:12]  # audit logs never store the raw value


def erase_contact(db: Session, org_id: uuid.UUID, value: str, user_id: uuid.UUID | None, keep_suppression: bool = True) -> dict:
    """Deletes the stored contact point and message content for one email/phone. By default the value stays on the
    suppression list so a person who asked for erasure is never contacted again; that is documented, minimal data."""
    v = value.strip().lower() if "@" in value else value.strip()
    out = {}
    out["contacts_deleted"] = db.execute(delete(BusinessContact).where(BusinessContact.org_id == org_id, BusinessContact.normalized_value == v)).rowcount
    convo_ids = [c for c in db.scalars(select(Conversation.id).where(Conversation.org_id == org_id, Conversation.contact_value == v))]
    if convo_ids:
        out["conversation_messages_deleted"] = db.execute(delete(ConversationMessage).where(ConversationMessage.conversation_id.in_(convo_ids))).rowcount
        db.execute(delete(Conversation).where(Conversation.id.in_(convo_ids)))
    out["outreach_messages_redacted"] = db.execute(update(OutreachMessage).where(OutreachMessage.org_id == org_id, OutreachMessage.recipient == v)
                                                   .values(recipient=None, subject=None, body="[erased on request]", evidence=[])).rowcount
    out["consent_records_deleted"] = db.execute(delete(OutreachConsent).where(OutreachConsent.org_id == org_id, OutreachConsent.value == v)).rowcount
    if not keep_suppression:
        out["suppression_deleted"] = db.execute(delete(SuppressionEntry).where(SuppressionEntry.org_id == org_id, SuppressionEntry.value == v)).rowcount
    write_audit(db, org_id=org_id, user_id=user_id, action="privacy.erase", entity_type="contact",
                entity_id=value_fingerprint(v), changes={**out, "kept_suppression": keep_suppression})
    db.commit()
    return out


def retention_sweep(db: Session) -> int:
    """Delete consent records past their retention date."""
    n = db.execute(delete(OutreachConsent).where(OutreachConsent.retention_until.is_not(None),
                                                 OutreachConsent.retention_until < datetime.now(timezone.utc))).rowcount
    db.commit()
    return n
