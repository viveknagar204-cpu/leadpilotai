"""Country registry. Add a country by adding one entry; no core code changes.

`compliance_reviewed` stays False until a qualified person reviews the legal
configuration (Phase 6). Campaign activation for a country must check it.
"""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Country:
    code: str
    name: str
    currency: str
    timezones: tuple[str, ...]
    languages: tuple[str, ...]
    phone_region: str
    phone_example: str
    subdivision_label: str
    postal_label: str
    data_sources: tuple[str, ...] = field(default_factory=tuple)
    compliance_reviewed: bool = False


COUNTRIES: dict[str, Country] = {
    "IN": Country("IN", "India", "INR", ("Asia/Kolkata",), ("en", "hi"), "IN",
                  "+91 98765 43210", "State", "PIN code",
                  ("google_places", "csv_import")),
    "US": Country("US", "United States", "USD",
                  ("America/New_York", "America/Chicago", "America/Denver", "America/Los_Angeles"),
                  ("en", "es"), "US", "+1 (415) 555-0132", "State", "ZIP code",
                  ("google_places", "csv_import")),
    "CA": Country("CA", "Canada", "CAD",
                  ("America/Toronto", "America/Vancouver", "America/Edmonton", "America/Halifax"),
                  ("en", "fr"), "CA", "+1 (416) 555-0132", "Province", "Postal code",
                  ("google_places", "csv_import")),
}

_ALIASES = {
    "india": "IN", "ind": "IN", "in": "IN",
    "usa": "US", "us": "US", "u.s.": "US", "u.s.a.": "US", "united states": "US",
    "united states of america": "US", "america": "US",
    "canada": "CA", "ca": "CA", "can": "CA",
}


def resolve_country(value: str | None) -> str | None:
    if not value:
        return None
    key = value.strip().lower()
    if key in _ALIASES:
        return _ALIASES[key]
    up = key.upper()
    return up if up in COUNTRIES else None
