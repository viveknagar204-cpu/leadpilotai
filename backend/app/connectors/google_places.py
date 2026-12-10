"""Google Places (New) Text Search connector.

Uses only the official API with the organization's own key. Every call is logged.
NOTE: Google's terms restrict how long Places content may be stored and how it may be used;
the organization must confirm its use complies. See docs/compliance-notes.md.
"""
import httpx

from app.core.config import get_settings
from app.services.ingest import BusinessRecord

FIELD_MASK = ",".join([
    "places.id", "places.displayName", "places.formattedAddress", "places.addressComponents", "places.location",
    "places.websiteUri", "places.nationalPhoneNumber", "places.internationalPhoneNumber", "places.businessStatus",
    "places.googleMapsUri", "places.primaryTypeDisplayName", "nextPageToken"])


class ConnectorError(Exception):
    def __init__(self, message: str, http_status: int | None = None):
        super().__init__(message)
        self.http_status = http_status


def _component(components: list[dict], *types: str) -> str | None:
    for c in components or []:
        if any(t in c.get("types", []) for t in types):
            return c.get("longText") or c.get("shortText")
    return None


def place_to_record(place: dict, country_code: str, query: str) -> BusinessRecord | None:
    name = (place.get("displayName") or {}).get("text")
    if not name or not place.get("id"):
        return None  # never fabricate: incomplete provider rows are skipped
    comps = place.get("addressComponents") or []
    status = {"OPERATIONAL": "operational", "CLOSED_PERMANENTLY": "closed"}.get(place.get("businessStatus"))
    loc = place.get("location") or {}
    phone = place.get("internationalPhoneNumber") or place.get("nationalPhoneNumber")
    return BusinessRecord(
        name=name, country_code=country_code, city=_component(comps, "locality", "postal_town", "sublocality"),
        state=_component(comps, "administrative_area_level_1"), postal_code=_component(comps, "postal_code"),
        address_line=place.get("formattedAddress"), latitude=loc.get("latitude"), longitude=loc.get("longitude"),
        website=place.get("websiteUri"), phones=[phone] if phone else [],
        industry=(place.get("primaryTypeDisplayName") or {}).get("text"),
        source_type="google_places", source_name=f"Google Places: {query}"[:300],
        source_url=place.get("googleMapsUri"), reliability="api_provider", external_id=place["id"],
        provider_status=status, raw={"business_status": place.get("businessStatus"), "query": query})


class GooglePlacesClient:
    def __init__(self, api_key: str, transport: httpx.BaseTransport | None = None):
        self.api_key = api_key
        self.transport = transport

    def search_text(self, query: str, region_code: str, limit: int = 20) -> list[dict]:
        """Returns raw places. Raises ConnectorError on any failure (callers must not invent results)."""
        places: list[dict] = []
        token = None
        with httpx.Client(timeout=20, transport=self.transport) as client:
            while len(places) < limit:
                body = {"textQuery": query, "regionCode": region_code, "pageSize": min(20, limit - len(places))}
                if token:
                    body["pageToken"] = token
                try:
                    r = client.post(get_settings().google_places_url, json=body, headers={
                        "X-Goog-Api-Key": self.api_key, "X-Goog-FieldMask": FIELD_MASK})
                except httpx.HTTPError as exc:
                    raise ConnectorError(f"Network error calling Google Places: {exc.__class__.__name__}")
                if r.status_code != 200:
                    try:
                        msg = r.json().get("error", {}).get("message", "")
                    except ValueError:
                        msg = ""
                    raise ConnectorError(f"Google Places returned {r.status_code}. {msg}".strip(), r.status_code)
                data = r.json()
                places.extend(data.get("places", []))
                token = data.get("nextPageToken")
                if not token:
                    break
        return places[:limit]
