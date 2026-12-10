"""Outreach eligibility gate. FAILS CLOSED: unless every requirement is positively
established the contact is not eligible. Having a public phone/email is never
consent. Country-specific rules (CASL expiry, TCPA, etc.) are layered on in Phase 6.
"""
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import CHANNELS, OutreachConsent, SuppressionEntry
from app.services import compliance
from app.services.normalize import normalize_email


@dataclass
class Eligibility:
    eligible: bool
    reasons: list[str] = field(default_factory=list)


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def normalize_target(channel: str, value: str) -> str | None:
    value = (value or "").strip()
    if channel == "email":
        return normalize_email(value)
    return value if value else None  # phones must already be E.164


def is_suppressed(db: Session, org_id: uuid.UUID, channel: str, value: str) -> bool:
    candidates = {value}
    if channel == "email" and "@" in value:
        candidates.add("@" + value.split("@", 1)[1])  # domain-level suppression
    hit = db.scalar(select(SuppressionEntry.id).where(
        SuppressionEntry.org_id == org_id,
        SuppressionEntry.channel.in_([channel, "all"]),
        SuppressionEntry.value.in_(candidates)).limit(1))
    return hit is not None


def check_eligibility(db: Session, org_id: uuid.UUID, channel: str, value: str,
                      now: datetime | None = None, country_code: str | None = None,
                      overrides: dict | None = None) -> Eligibility:
    now = now or datetime.now(timezone.utc)
    if channel not in CHANNELS:
        return Eligibility(False, [f"Unknown channel '{channel}'."])
    target = normalize_target(channel, value)
    if not target:
        return Eligibility(False, ["Recipient address is missing or invalid."])
    if is_suppressed(db, org_id, channel, target):
        return Eligibility(False, ["Recipient is on the suppression list."])

    rule = compliance.rules_for(country_code, channel, overrides)
    latest = db.scalars(
        select(OutreachConsent).where(
            OutreachConsent.org_id == org_id, OutreachConsent.channel == channel,
            OutreachConsent.value == target)
        .order_by(OutreachConsent.created_at.desc())).first()
    if not rule.get("requires_consent", True):
        return Eligibility(True, [])  # only reachable via an owner-approved override of an overridable rule
    if latest is None:
        return Eligibility(False, ["No consent record on file for this channel."])
    if latest.status != "granted":
        return Eligibility(False, ["Consent was withdrawn."])
    if rule.get("bases") and latest.basis not in rule["bases"] and latest.basis != "other":
        return Eligibility(False, [f"Consent basis '{latest.basis}' is not accepted for {channel} in this country."])
    if latest.basis == "other" and country_code:
        return Eligibility(False, ["Consent basis 'other' is not accepted when country rules apply."])
    expiry = compliance.effective_expiry(latest.basis, _aware(latest.granted_at), _aware(latest.expires_at), rule)
    if expiry and expiry <= now:
        return Eligibility(False, ["Consent has expired."])
    if latest.retention_until and _aware(latest.retention_until) <= now:
        return Eligibility(False, ["Consent record is past its retention period."])
    if not latest.evidence:
        return Eligibility(False, ["Consent has no recorded evidence."])
    return Eligibility(True, [])
