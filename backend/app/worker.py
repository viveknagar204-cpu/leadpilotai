"""Celery worker: `celery -A app.worker.celery_app worker -B`. In dev/tests jobs run inline (CELERY_EAGER=true)."""
from celery import Celery

from app.core.config import get_settings
from app.core.db import get_session_factory

settings = get_settings()
celery_app = Celery("leadpilot", broker=settings.redis_url, backend=settings.redis_url)
celery_app.conf.beat_schedule = {
    "recurring-discovery": {"task": "leadpilot.schedule_recurring", "schedule": 3600.0},
    "due-outreach": {"task": "leadpilot.process_due_outreach", "schedule": 300.0},
    "retention-sweep": {"task": "leadpilot.retention_sweep", "schedule": 86400.0},
    "freshness-sweep": {"task": "leadpilot.freshness_sweep", "schedule": 86400.0},
}


def _session():
    return get_session_factory()()


@celery_app.task(name="leadpilot.run_discovery_job")
def run_discovery_job_task(job_id: str):
    from app.services.discovery import run_discovery_job
    with _session() as db:
        run_discovery_job(db, job_id)


@celery_app.task(name="leadpilot.analyze_lead")
def analyze_lead_task(org_id: str, business_id: str, user_id: str | None = None):
    import uuid
    from app.services.analysis import analyze_business
    with _session() as db:
        analyze_business(db, uuid.UUID(org_id), uuid.UUID(business_id))


@celery_app.task(name="leadpilot.schedule_recurring")
def schedule_recurring_task():
    from app.services.discovery import schedule_recurring
    with _session() as db:
        schedule_recurring(db)


@celery_app.task(name="leadpilot.freshness_sweep")
def freshness_sweep_task():
    from sqlalchemy import select
    from app.models import Organization
    from app.services.verification import mark_outdated
    with _session() as db:
        for org_id in db.scalars(select(Organization.id)).all():
            mark_outdated(db, org_id)


@celery_app.task(name="leadpilot.process_due_outreach")
def process_due_outreach_task():
    from app.services.outreach import process_due_messages
    with _session() as db:
        process_due_messages(db)


@celery_app.task(name="leadpilot.retention_sweep")
def retention_sweep_task():
    from app.services.privacy import retention_sweep
    with _session() as db:
        retention_sweep(db)
