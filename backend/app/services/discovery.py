"""Discovery engine: campaign -> search queries -> provider -> ingest. Never invents records:
if the provider is disconnected or a call fails, nothing is created for that query."""
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.connectors.google_places import ConnectorError, GooglePlacesClient, place_to_record
from app.countries.registry import COUNTRIES
from app.models import CampaignLead, DiscoveryCampaign, DiscoveryJob
from app.services.api_usage import log_api_call
from app.services.audit import write_audit
from app.services.ingest import ingest_record
from app.services.integrations import get_credentials, get_integration, mark_test

MAX_QUERIES = 50


def make_client(api_key: str) -> GooglePlacesClient:  # indirection so tests can inject a mock transport
    return GooglePlacesClient(api_key)


def build_queries(c: DiscoveryCampaign) -> list[str]:
    country = COUNTRIES[c.country_code].name
    terms = [t for t in (c.industries or []) + (c.keywords or []) if t and t.strip()] or ["businesses"]
    places: list[str] = []
    if c.cities:
        for city in c.cities:
            places.append(f"{city}, {c.states[0]}, {country}" if len(c.states or []) == 1 else f"{city}, {country}")
    elif c.states:
        places += [f"{s}, {country}" for s in c.states]
    for pc in c.postal_codes or []:
        places.append(f"{pc}, {country}")
    if not places:
        places = [country]
    queries = [f"{t.strip()} in {p}" for t in terms for p in places]
    return list(dict.fromkeys(queries))[:MAX_QUERIES]


def create_job(db: Session, campaign: DiscoveryCampaign, user_id: uuid.UUID | None) -> DiscoveryJob:
    job = DiscoveryJob(org_id=campaign.org_id, campaign_id=campaign.id, status="queued",
                       queries=build_queries(campaign), triggered_by=user_id,
                       stats={"queries": 0, "places_found": 0, "created": 0, "merged": 0, "failed": 0, "errors": []})
    db.add(job)
    db.flush()
    return job


def run_discovery_job(db: Session, job_id: uuid.UUID | str) -> DiscoveryJob:
    job = db.get(DiscoveryJob, uuid.UUID(str(job_id)))
    campaign = db.get(DiscoveryCampaign, job.campaign_id)
    now = datetime.now(timezone.utc)
    job.status, job.started_at = "running", now
    stats = {"queries": 0, "places_found": 0, "created": 0, "merged": 0, "failed": 0, "errors": []}

    integ = get_integration(db, job.org_id, "google_places")
    creds = get_credentials(db, job.org_id, "google_places")
    if not integ or integ.status != "connected" or not creds.get("api_key"):
        log_api_call(db, job.org_id, "google_places", "searchText", "skipped", error="integration not connected")
        job.status, job.error = "failed", "Google Places is not connected. Add and test an API key under Integrations."
        job.finished_at, job.stats = datetime.now(timezone.utc), stats
        db.commit()
        return job

    client = make_client(creds["api_key"])
    ok_queries = 0
    for q in job.queries:
        stats["queries"] += 1
        try:
            places = client.search_text(q, campaign.country_code, campaign.max_results_per_query)
            log_api_call(db, job.org_id, "google_places", "searchText", "ok", 200, cost_units=1)
            ok_queries += 1
        except ConnectorError as exc:
            log_api_call(db, job.org_id, "google_places", "searchText", "error", exc.http_status, error=str(exc))
            stats["errors"].append(f"{q}: {exc}")
            if exc.http_status in (401, 403):  # bad key / quota: stop burning calls
                mark_test(db, integ, False, str(exc))
                break
            continue
        stats["places_found"] += len(places)
        for place in places:
            rec = place_to_record(place, campaign.country_code, q)
            if rec is None:
                stats["failed"] += 1
                continue
            try:
                with db.begin_nested():
                    res = ingest_record(db, job.org_id, rec)
                    if res.outcome == "failed":
                        stats["failed"] += 1
                        continue
                    stats[res.outcome] += 1
                    if not db.scalar(select(CampaignLead.id).where(
                            CampaignLead.campaign_id == campaign.id, CampaignLead.business_id == res.business.id)):
                        db.add(CampaignLead(org_id=job.org_id, campaign_id=campaign.id,
                                            business_id=res.business.id, job_id=job.id))
            except Exception as exc:  # one bad row must not abort the job
                stats["failed"] += 1
                stats["errors"].append(f"ingest: {exc.__class__.__name__}")

    stats["errors"] = stats["errors"][:20]
    job.stats = stats
    job.status = "failed" if ok_queries == 0 else ("partial" if stats["errors"] else "completed")
    if job.status == "failed":
        job.error = "No search completed successfully."
    job.finished_at = datetime.now(timezone.utc)
    campaign.last_run_at = job.finished_at
    write_audit(db, org_id=job.org_id, user_id=job.triggered_by, action="discovery.job_finished",
                entity_type="discovery_job", entity_id=job.id,
                changes={"status": job.status, **{k: v for k, v in stats.items() if k != "errors"}})
    db.commit()
    return job


def schedule_recurring(db: Session) -> list[uuid.UUID]:
    """Called periodically by the worker. Creates and runs jobs for due recurring campaigns."""
    now = datetime.now(timezone.utc)
    ids = []
    for c in db.scalars(select(DiscoveryCampaign).where(
            DiscoveryCampaign.status == "active", DiscoveryCampaign.recurrence != "none",
            DiscoveryCampaign.deleted_at.is_(None))).all():
        every = timedelta(days=1 if c.recurrence == "daily" else 7)
        last = c.last_run_at
        if last is not None and last.tzinfo is None:
            last = last.replace(tzinfo=timezone.utc)
        if last is None or now - last >= every:
            job = create_job(db, c, None)
            db.commit()
            run_discovery_job(db, job.id)
            ids.append(job.id)
    return ids
