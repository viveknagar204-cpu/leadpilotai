import uuid
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models import Notification, SalesActivity


def log_activity(db: Session, org_id: uuid.UUID, business_id: uuid.UUID, kind: str, summary: str,
                 user_id: uuid.UUID | None = None, deal_id: uuid.UUID | None = None, meta: dict | None = None) -> SalesActivity:
    a = SalesActivity(org_id=org_id, business_id=business_id, user_id=user_id, kind=kind, summary=summary[:2000],
                      deal_id=deal_id, meta=meta or {}, occurred_at=datetime.now(timezone.utc))
    db.add(a)
    return a


def notify(db: Session, org_id: uuid.UUID, user_id: uuid.UUID | None, kind: str, title: str, link: str | None = None) -> None:
    if user_id:
        db.add(Notification(org_id=org_id, user_id=user_id, kind=kind, title=title[:300], link=link))
