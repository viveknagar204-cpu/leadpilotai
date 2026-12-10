import logging

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api.routes import (analytics, auth, compliance, crm, dashboard, discovery, intelligence, leads, meta,
                            outreach, privacy, webhooks)
from app.core.config import get_settings
from app.core.db import get_engine

import uuid

from app.core.logging import request_id_var, setup_logging

setup_logging(get_settings().log_level)
log = logging.getLogger("leadpilot")
if get_settings().sentry_dsn:
    import sentry_sdk
    sentry_sdk.init(dsn=get_settings().sentry_dsn, send_default_pii=False, traces_sample_rate=0.1,
                    environment=get_settings().app_env)


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(title="LeadPilot AI API", version="0.1.0", docs_url="/api/docs", openapi_url="/api/openapi.json")
    app.add_middleware(CORSMiddleware, allow_origins=s.cors_origin_list, allow_credentials=True,
                       allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                       allow_headers=["Authorization", "Content-Type", "X-LeadPilot-Client"])

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        rid = request.headers.get("X-Request-ID", "")[:64] or uuid.uuid4().hex
        token = request_id_var.set(rid)
        try:
            resp = await call_next(request)
        finally:
            request_id_var.reset(token)
        resp.headers["X-Request-ID"] = rid
        if s.cookie_secure:
            resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "no-referrer")
        resp.headers.setdefault("Cache-Control", "no-store")
        return resp

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):
        log.exception("unhandled error on %s", request.url.path)
        return JSONResponse({"detail": "Something went wrong on our side."}, status_code=500)

    for r in (auth.router, leads.router, dashboard.router, compliance.router, meta.router, discovery.router, intelligence.router, crm.router, analytics.router, outreach.router, webhooks.router, privacy.router):
        app.include_router(r, prefix="/api/v1")

    @app.get("/api/health", tags=["system"])
    def health():
        with get_engine().connect() as c:
            c.execute(text("SELECT 1"))
        return {"status": "ok"}

    return app


app = create_app()
