"""Duplicate detection. Conservative: a wrong merge corrupts two leads, a missed
merge only costs one extra row, so weak signals (phone/email) must be backed by
a similar name.
"""
import uuid

from rapidfuzz import fuzz
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Business, BusinessContact, BusinessLocation

NAME_CITY_THRESHOLD = 92
CONTACT_NAME_THRESHOLD = 60


def find_duplicate(db: Session, org_id: uuid.UUID, *, normalized_name: str, domain: str | None,
                   phones: list[str], emails: list[str], city_normalized: str | None,
                   country_code: str) -> tuple[Business | None, str | None]:
    if domain:
        b = db.scalar(select(Business).where(
            Business.org_id == org_id, Business.domain == domain, Business.deleted_at.is_(None)))
        if b:
            return b, "domain"

    values = [(v, "phone") for v in phones] + [(v, "email") for v in emails]
    for value, kind in values:
        rows = db.scalars(
            select(Business).join(BusinessContact, BusinessContact.business_id == Business.id).where(
                Business.org_id == org_id, Business.deleted_at.is_(None),
                BusinessContact.kind == kind, BusinessContact.normalized_value == value,
                BusinessContact.deleted_at.is_(None))
        ).unique().all()
        for b in rows:
            if fuzz.token_set_ratio(normalized_name, b.normalized_name) >= CONTACT_NAME_THRESHOLD:
                return b, kind

    if city_normalized:
        candidates = db.scalars(
            select(Business).join(BusinessLocation, BusinessLocation.business_id == Business.id).where(
                Business.org_id == org_id, Business.deleted_at.is_(None),
                BusinessLocation.country_code == country_code,
                BusinessLocation.city_normalized == city_normalized)
        ).unique().all()
        best = max(candidates, key=lambda c: fuzz.ratio(normalized_name, c.normalized_name), default=None)
        if best and fuzz.ratio(normalized_name, best.normalized_name) >= NAME_CITY_THRESHOLD:
            return best, "name_city"
    return None, None
