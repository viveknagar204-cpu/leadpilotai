import uuid

from sqlalchemy.orm import Session

from app.models import AuditLog


def write_audit(db: Session, *, org_id: uuid.UUID | None, user_id: uuid.UUID | None, action: str,
                entity_type: str, entity_id: object | None = None, changes: dict | None = None,
                ip: str | None = None) -> None:
    db.add(AuditLog(org_id=org_id, user_id=user_id, action=action, entity_type=entity_type,
                    entity_id=str(entity_id) if entity_id else None, changes=changes or {},
                    ip_address=ip))
