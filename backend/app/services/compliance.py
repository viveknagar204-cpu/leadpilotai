"""Configurable, country-aware outreach rules.

THESE ARE STARTING CONFIGURATIONS, NOT LEGAL ADVICE. They are deliberately conservative and every country
stays inactive for an organization until a named person records a legal review (CountryActivation).
Hard rules that no configuration can relax: suppression always wins; marketing text/WhatsApp/phone need
documented consent; the platform never places calls or sends SMS (no connector), so those are manual only.
"""
from dataclasses import dataclass, field
from datetime import datetime, time
from zoneinfo import ZoneInfo

from app.countries.registry import COUNTRIES

EMAIL_RULE = {"requires_consent": True, "overridable": True, "bases": ["express", "implied_existing_relationship", "inquiry", "conspicuous_publication"],
              "implied_expiry_months": {"implied_existing_relationship": 24, "inquiry": 6},
              "requires_unsubscribe": True, "requires_sender_identity": True, "window": None}
WA_RULE = {"requires_consent": True, "overridable": False, "bases": ["express"], "implied_expiry_months": {},
           "requires_template_for_first_contact": True, "window": (9, 20)}
MANUAL = {"requires_consent": True, "overridable": False, "bases": ["express"], "implied_expiry_months": {}, "automated": False}

RULES: dict[str, dict] = {
    "CA": {
        "email": {**EMAIL_RULE, "notes": [
            "CASL requires express or valid implied consent before commercial electronic messages.",
            "Implied consent from an existing relationship lapses after 24 months; from an enquiry, after 6 months.",
            "Messages must identify the sender, include contact details and a working unsubscribe mechanism.",
            "Quebec recipients: French-language communication rules may apply."]},
        "whatsapp": {**WA_RULE, "notes": ["Treated as a commercial electronic message under CASL; express consent only."]},
        "sms": {**MANUAL, "notes": ["No SMS connector exists; send manually and only with express consent."]},
        "phone": {**MANUAL, "notes": ["Telemarketing rules and the National DNCL apply; the platform never places calls."]},
        "linkedin": {**MANUAL, "notes": ["Manual only, per LinkedIn terms."]},
    },
    "US": {
        "email": {**EMAIL_RULE, "notes": [
            "CAN-SPAM is an opt-out regime: no prior consent is required by statute, but opt-outs must be honoured within 10 business days,",
            "headers must be truthful and a physical postal address is required.",
            "This platform defaults to requiring documented permission. An owner can relax it after a legal review (see overrides)."]},
        "whatsapp": {**WA_RULE, "notes": ["Marketing messages need prior express consent; Meta's opt-in policy also applies."]},
        "sms": {**MANUAL, "notes": ["TCPA requires prior express (written, for marketing) consent. No SMS connector exists."]},
        "phone": {**MANUAL, "notes": ["TCPA and the National Do Not Call Registry apply; the platform never places calls."]},
        "linkedin": {**MANUAL, "notes": ["Manual only, per LinkedIn terms."]},
    },
    "IN": {
        "email": {**EMAIL_RULE, "notes": [
            "Personal data handling falls under the DPDP Act, 2023; keep consent evidence and honour withdrawal.",
            "Defaults to requiring documented permission; confirm requirements with counsel."]},
        "whatsapp": {**WA_RULE, "notes": ["Meta requires opt-in; DPDP consent applies to personal data."]},
        "sms": {**MANUAL, "notes": ["TRAI commercial-communication rules (DLT registration, DND scrubbing) apply. No SMS connector exists."]},
        "phone": {**MANUAL, "notes": ["TRAI telemarketing rules and DND registry apply; the platform never places calls."]},
        "linkedin": {**MANUAL, "notes": ["Manual only, per LinkedIn terms."]},
    },
}
# Fallback for any country added to the registry before rules are written: strictest settings.
STRICT_DEFAULT = {ch: {**(EMAIL_RULE if ch == "email" else MANUAL), "notes": ["No country rules configured: strictest defaults apply."]}
                  for ch in ("email", "whatsapp", "sms", "phone", "linkedin")}
AUTOMATED_CHANNELS = {"email", "whatsapp"}


def rules_for(country_code: str | None, channel: str, overrides: dict | None = None) -> dict:
    base = dict((RULES.get(country_code or "", STRICT_DEFAULT)).get(channel, MANUAL))
    ov = (overrides or {}).get(channel)
    if ov and base.get("overridable") and set(ov) <= {"requires_consent"}:
        base.update(ov)  # only whitelisted keys, only on overridable rules
    return base


def in_send_window(country_code: str, window: tuple[int, int] | None, now: datetime) -> bool:
    """Every timezone of the country must currently be inside the window (conservative for multi-zone countries)."""
    if not window:
        return True
    c = COUNTRIES.get(country_code)
    zones = c.timezones if c else ("UTC",)
    for z in zones:
        local = now.astimezone(ZoneInfo(z)).time()
        if not (time(window[0]) <= local < time(window[1])):
            return False
    return True


def effective_expiry(basis: str, granted_at: datetime, expires_at: datetime | None, rule: dict) -> datetime | None:
    months = rule.get("implied_expiry_months", {}).get(basis)
    if not months:
        return expires_at
    y, m = divmod(granted_at.month - 1 + months, 12)
    try:
        lapse = granted_at.replace(year=granted_at.year + y, month=m + 1)
    except ValueError:
        lapse = granted_at.replace(year=granted_at.year + y, month=m + 1, day=28)
    return min(lapse, expires_at) if expires_at else lapse
