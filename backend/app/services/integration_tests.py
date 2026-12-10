"""Real connectivity tests per provider. 'connected' is only ever set from a passing result here."""
import uuid

from sqlalchemy.orm import Session

from app.connectors.google_places import ConnectorError
from app.services.api_usage import log_api_call
from app.services.integrations import get_credentials


def run_test(db: Session, org_id: uuid.UUID, provider: str) -> tuple[bool, str | None]:
    creds = get_credentials(db, org_id, provider)
    try:
        if provider == "google_places":
            if not creds.get("api_key"):
                return False, "API key is missing."
            from app.services import discovery
            discovery.make_client(creds["api_key"]).search_text("coffee shop", "US", 1)
            log_api_call(db, org_id, "google_places", "searchText(test)", "ok", 200, 1)
            return True, None
        if provider == "smtp":
            from app.connectors.email_smtp import test_smtp
            return test_smtp(creds)
        if provider == "whatsapp":
            from app.connectors.whatsapp import test_whatsapp
            ok, err = test_whatsapp(creds)
            log_api_call(db, org_id, "whatsapp", "phone_number(test)", "ok" if ok else "error", error=err)
            return ok, err
        if provider == "llm":
            from app.services.llm import test_llm
            ok, err = test_llm(creds)
            log_api_call(db, org_id, "llm", "complete(test)", "ok" if ok else "error", error=err)
            return ok, err
        if provider == "pagespeed":
            from app.services.pagespeed import test_pagespeed
            ok, err = test_pagespeed(creds)
            log_api_call(db, org_id, "pagespeed", "runPagespeed(test)", "ok" if ok else "error", error=err)
            return ok, err
        if provider == "n8n":
            from app.services.events import test_webhook
            return test_webhook(creds)
    except ConnectorError as exc:
        log_api_call(db, org_id, provider, "test", "error", exc.http_status, error=str(exc))
        return False, str(exc)
    except Exception as exc:
        return False, f"{exc.__class__.__name__}: {exc}"[:300]
    return False, "No test is available for this provider."
