"""Run a job inline (dev/test) or hand it to the Celery worker (production)."""
from app.core.config import get_settings


def dispatch_discovery(db, job_id):
    if get_settings().celery_eager:
        from app.services.discovery import run_discovery_job
        return run_discovery_job(db, job_id)
    from app.worker import celery_app
    celery_app.send_task("leadpilot.run_discovery_job", args=[str(job_id)])


def dispatch_analysis(db, org_id, business_id):
    if get_settings().celery_eager:
        from app.services.analysis import analyze_business
        return analyze_business(db, org_id, business_id)
    from app.worker import celery_app
    celery_app.send_task("leadpilot.analyze_lead", args=[str(org_id), str(business_id)])
