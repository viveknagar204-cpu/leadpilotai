import uuid

from sqlalchemy.orm import Session

from app.models import ApiUsage


def log_api_call(db: Session, org_id: uuid.UUID | None, provider: str, endpoint: str, status: str,
                 http_status: int | None = None, cost_units: float = 0.0, error: str | None = None) -> None:
    db.add(ApiUsage(org_id=org_id, provider=provider, endpoint=endpoint[:300], status=status,
                    http_status=http_status, cost_units=cost_units, error=(error or None) and error[:500]))
    db.flush()
