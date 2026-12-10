"""Single entry point for turning a discovered business into a lead.

Used by CSV import and every discovery connector, so deduplication, provenance
and the "never auto-verify" rule behave identically regardless of source.
"""
import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.countries.registry import COUNTRIES
from app.models import Business, BusinessContact, BusinessLocation, BusinessSource, utcnow
from app.services.dedupe import find_duplicate
from app.services.normalize import (normalize_city, normalize_email, normalize_name, normalize_phone,
                                    parse_website)


@dataclass
class BusinessRecord:
    name: str
    country_code: str
    city: str | None = None
    state: str | None = None
    postal_code: str | None = None
    address_line: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    website: str | None = None
    phones: list[str] = field(default_factory=list)
    emails: list[str] = field(default_factory=list)
    industry: str | None = None
    description: str | None = None
    source_type: str = "manual"
    source_name: str = ""
    source_url: str | None = None
    reliability: str = "user_provided"
    external_id: str | None = None
    import_batch_id: uuid.UUID | None = None
    # Set only by connectors whose provider states the operating status of the business.
    provider_status: str | None = None  # "operational" | "closed" | None (unknown)
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass
class IngestResult:
    outcome: str  # created | merged | failed
    business: Business | None = None
    matched_on: str | None = None
    warnings: list[str] = field(default_factory=list)
    error: str | None = None


def _apply_provider_status(biz: Business, status: str | None) -> None:
    """Verification is earned from a provider's statement, never assumed."""
    if status == "operational":
        if biz.verification_status in ("unverified", "partially_verified", "outdated"):
            biz.verification_status = "business_verified"
        biz.last_verified_at = utcnow()
    elif status == "closed":
        biz.verification_status = "invalid"
        biz.last_verified_at = utcnow()


def ingest_record(db: Session, org_id: uuid.UUID, rec: BusinessRecord) -> IngestResult:
    name = (rec.name or "").strip()
    if not name:
        return IngestResult("failed", error="Missing business name.")
    cc = (rec.country_code or "").upper()
    if cc not in COUNTRIES:
        return IngestResult("failed", error="Country is missing or not supported.")
    region = COUNTRIES[cc].phone_region
    warnings: list[str] = []

    website, domain, social_platform, social_url = parse_website(rec.website)
    if rec.website and not website and not social_platform:
        warnings.append(f"Website '{rec.website[:80]}' is not a valid public URL and was ignored.")
    phones, emails = [], []
    for raw in rec.phones:
        p = normalize_phone(raw, region)
        phones.append(p) if p else warnings.append(f"Phone '{raw[:40]}' is not valid for {cc} and was ignored.")
    for raw in rec.emails:
        e = normalize_email(raw)
        emails.append(e) if e else warnings.append(f"Email '{raw[:80]}' is not valid and was ignored.")
    phones, emails = list(dict.fromkeys(phones)), list(dict.fromkeys(emails))

    n_name = normalize_name(name)
    city = (rec.city or "").strip() or None
    city_norm = normalize_city(city)

    existing, matched_on = None, None
    if rec.external_id:
        existing = db.scalar(
            select(Business).join(BusinessSource, BusinessSource.business_id == Business.id).where(
                Business.org_id == org_id, Business.deleted_at.is_(None),
                BusinessSource.source_type == rec.source_type, BusinessSource.external_id == rec.external_id))
        matched_on = "external_id" if existing else None
    if not existing:
        existing, matched_on = find_duplicate(
            db, org_id, normalized_name=n_name, domain=domain, phones=phones, emails=emails,
            city_normalized=city_norm, country_code=cc)

    if existing:
        biz = existing
        if not biz.industry and rec.industry:
            biz.industry = rec.industry[:120]
        if not biz.description and rec.description:
            biz.description = rec.description
        if not biz.website and website:
            biz.website, biz.domain = website, domain
        if social_platform:
            biz.social_profiles = {**(biz.social_profiles or {}), social_platform: social_url}
        have = {(c.kind, c.normalized_value) for c in biz.contacts if c.deleted_at is None}
        _add_contacts(biz, org_id, phones, emails, have)
        if not biz.locations:
            _add_location(biz, org_id, rec, cc, city, city_norm)
        outcome = "merged"
    else:
        biz = Business(
            org_id=org_id, name=name[:300], normalized_name=n_name[:300],
            industry=rec.industry[:120] if rec.industry else None, description=rec.description,
            website=website, domain=domain,
            social_profiles={social_platform: social_url} if social_platform else {},
            verification_status="unverified", website_status="unknown", stage="discovered")
        db.add(biz)
        db.flush()
        _add_location(biz, org_id, rec, cc, city, city_norm)
        _add_contacts(biz, org_id, phones, emails, set())
        outcome = "created"

    _apply_provider_status(biz, rec.provider_status)
    src_url = rec.source_url if rec.source_url and rec.source_url.startswith(("http://", "https://")) else None
    db.add(BusinessSource(
        org_id=org_id, business_id=biz.id, source_type=rec.source_type, source_name=rec.source_name[:300],
        source_url=src_url, external_id=rec.external_id, import_batch_id=rec.import_batch_id,
        reliability=rec.reliability, raw=rec.raw))
    db.flush()
    return IngestResult(outcome, biz, matched_on, warnings)


def _add_location(biz, org_id, rec, cc, city, city_norm):
    biz.locations.append(BusinessLocation(
        org_id=org_id, address_line=rec.address_line, city=city, city_normalized=city_norm, state=rec.state,
        postal_code=rec.postal_code, country_code=cc, latitude=rec.latitude, longitude=rec.longitude,
        is_primary=True))


def _add_contacts(biz, org_id, phones, emails, have):
    for kind, values in (("phone", phones), ("email", emails)):
        for v in values:
            if (kind, v) not in have:
                biz.contacts.append(BusinessContact(org_id=org_id, kind=kind, value=v, normalized_value=v,
                                                    verification_status="unverified"))
                have.add((kind, v))
