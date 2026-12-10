"""Verification jobs. Statuses are earned from evidence and stay conservative."""
import uuid
from datetime import datetime, timedelta, timezone

import dns.exception
import dns.resolver
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import Business, BusinessContact


def _mx_lookup(domain: str) -> bool | None:
    """True = domain accepts mail, False = it cannot, None = could not tell (transient)."""
    try:
        return len(dns.resolver.resolve(domain, "MX", lifetime=5)) > 0
    except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer):
        return False
    except (dns.exception.DNSException, OSError):
        return None


def verify_email_contacts(db: Session, org_id: uuid.UUID, resolver=_mx_lookup, limit: int = 500) -> dict:
    """'verified' for an email means: syntax valid and its domain publishes MX records.
    It does NOT prove the mailbox exists or that the person consented to marketing."""
    out = {"checked": 0, "verified": 0, "invalid": 0, "inconclusive": 0}
    rows = db.scalars(select(BusinessContact).where(
        BusinessContact.org_id == org_id, BusinessContact.kind == "email",
        BusinessContact.verification_status == "unverified", BusinessContact.deleted_at.is_(None)).limit(limit)).all()
    cache: dict[str, bool | None] = {}
    for c in rows:
        domain = c.normalized_value.rsplit("@", 1)[-1]
        if domain not in cache:
            cache[domain] = resolver(domain)
        out["checked"] += 1
        res = cache[domain]
        if res is True:
            c.verification_status, out["verified"] = "verified", out["verified"] + 1
        elif res is False:
            c.verification_status, out["invalid"] = "invalid", out["invalid"] + 1
        else:
            out["inconclusive"] += 1
    db.commit()
    return out


def mark_outdated(db: Session, org_id: uuid.UUID, days: int | None = None) -> int:
    cutoff = datetime.now(timezone.utc) - timedelta(days=days or get_settings().freshness_days)
    n = 0
    for b in db.scalars(select(Business).where(
            Business.org_id == org_id, Business.deleted_at.is_(None),
            Business.verification_status == "business_verified", Business.last_verified_at.is_not(None))).all():
        lv = b.last_verified_at if b.last_verified_at.tzinfo else b.last_verified_at.replace(tzinfo=timezone.utc)
        if lv < cutoff:
            b.verification_status, n = "outdated", n + 1
    db.commit()
    return n
