import ipaddress
import re
import unicodedata
from urllib.parse import urlparse

import phonenumbers
from email_validator import EmailNotValidError, validate_email

LEGAL_SUFFIXES = {
    "pvt", "private", "ltd", "limited", "llc", "llp", "inc", "incorporated", "corp",
    "corporation", "co", "company", "pllc", "plc", "gmbh", "opc", "lp", "pc",
}
# Hosts that are platforms, not a business's own website.
SOCIAL_HOSTS = {
    "facebook.com": "facebook", "fb.com": "facebook", "instagram.com": "instagram",
    "linkedin.com": "linkedin", "twitter.com": "twitter", "x.com": "twitter",
    "youtube.com": "youtube", "wa.me": "whatsapp", "justdial.com": "justdial",
    "yelp.com": "yelp", "maps.google.com": "google_maps", "goo.gl": "google_maps",
}


def normalize_name(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    s = s.replace("&", " and ")
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    tokens = [t for t in s.split() if t not in LEGAL_SUFFIXES]
    return " ".join(tokens) or re.sub(r"\s+", " ", s).strip()


def normalize_city(city: str | None) -> str | None:
    if not city or not city.strip():
        return None
    return re.sub(r"[^a-z0-9\s]", "", unicodedata.normalize("NFKD", city).encode("ascii", "ignore").decode().lower()).strip() or None


def normalize_email(email: str | None) -> str | None:
    if not email:
        return None
    try:
        return validate_email(email.strip(), check_deliverability=False).normalized.lower()
    except EmailNotValidError:
        return None


def normalize_phone(phone: str | None, region: str | None) -> str | None:
    """Returns E.164 only for numbers that are actually valid for the region."""
    if not phone or not str(phone).strip():
        return None
    try:
        num = phonenumbers.parse(str(phone).strip(), region)
    except phonenumbers.NumberParseException:
        return None
    if not phonenumbers.is_valid_number(num):
        return None
    return phonenumbers.format_number(num, phonenumbers.PhoneNumberFormat.E164)


def _is_public_hostname(host: str) -> bool:
    if host in {"localhost"} or host.endswith((".local", ".internal", ".localhost")):
        return False
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_global
    except ValueError:
        pass
    parts = host.split(".")
    return len(parts) >= 2 and parts[-1].isalpha() and 2 <= len(parts[-1]) <= 24 \
        and all(re.fullmatch(r"[a-z0-9-]{1,63}", p) and not p.startswith("-") and not p.endswith("-") for p in parts)


def parse_website(raw: str | None) -> tuple[str | None, str | None, str | None, str | None]:
    """Returns (website_url, domain, social_platform, social_url).

    Syntax/public-host validation only. This never marks a website verified;
    reachability is checked by the website analyzer in a later phase.
    """
    if not raw or not str(raw).strip():
        return None, None, None, None
    value = str(raw).strip()
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", value):
        value = "https://" + value
    try:
        parsed = urlparse(value)
    except ValueError:
        return None, None, None, None
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return None, None, None, None
    host = parsed.hostname.lower().removeprefix("www.")
    if not _is_public_hostname(host):
        return None, None, None, None
    for social_host, platform in SOCIAL_HOSTS.items():
        if host == social_host or host.endswith("." + social_host):
            return None, None, platform, value
    return value, host, None, None
