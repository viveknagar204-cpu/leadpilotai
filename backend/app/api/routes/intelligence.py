import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import ADMIN, MANAGE, READ, WRITE, Principal, client_ip, require_roles
from app.api.routes.leads import get_lead_or_404
from app.core.db import get_db
from app.models import AiRecommendation, BusinessSignal, LeadScore, ScoringConfig, WebsiteAudit
from app.services import agents as ag
from app.services import analysis
from app.services import scoring
from app.services.audit import write_audit
from app.services.tasks import dispatch_analysis

router = APIRouter(tags=["intelligence"])


@router.post("/leads/{lead_id}/analyze")
def analyze(lead_id: uuid.UUID, p: Principal = Depends(require_roles(*WRITE)), db: Session = Depends(get_db)):
    get_lead_or_404(db, p.org_id, lead_id)
    res = dispatch_analysis(db, p.org_id, lead_id)
    return res or {"status": "queued"}


class BulkIn(BaseModel):
    lead_ids: list[uuid.UUID] = Field(min_length=1, max_length=100)


@router.post("/leads/analyze-bulk", status_code=202)
def analyze_bulk(body: BulkIn, p: Principal = Depends(require_roles(*MANAGE)), db: Session = Depends(get_db)):
    done = 0
    for lid in body.lead_ids:
        get_lead_or_404(db, p.org_id, lid)
        dispatch_analysis(db, p.org_id, lid)
        done += 1
    return {"submitted": done}


class AuditIn(BaseModel):
    business_id: uuid.UUID


@router.post("/website-audits", status_code=201)
def create_audit(body: AuditIn, p: Principal = Depends(require_roles(*WRITE)), db: Session = Depends(get_db)):
    biz = analysis.load_business(db, p.org_id, body.business_id)
    if not biz:
        raise HTTPException(404, "Lead not found.")
    if not biz.website:
        raise HTTPException(422, "This lead has no website to audit.")
    a = analysis.audit_website(db, p.org_id, biz)
    db.commit()
    return _audit_out(a)


def _audit_out(a: WebsiteAudit | None):
    if a is None:
        return None
    return {"id": str(a.id), "url": a.url, "final_url": a.final_url, "status": a.status, "http_status": a.http_status,
            "https": a.https, "response_ms": a.response_ms, "page_bytes": a.page_bytes, "error": a.error,
            "created_at": a.created_at.isoformat(), "title": a.results.get("title"),
            "findings": a.results.get("findings", {}), "technologies": a.results.get("technologies", []),
            "pages_reviewed": a.results.get("pages_reviewed", []), "pagespeed": a.results.get("pagespeed"),
            "note": "Only the homepage was reviewed. 'Not detected' means not visible on that page."}


@router.get("/leads/{lead_id}/audit")
def latest_audit(lead_id: uuid.UUID, p: Principal = Depends(require_roles(*READ)), db: Session = Depends(get_db)):
    get_lead_or_404(db, p.org_id, lead_id)
    a = db.scalar(select(WebsiteAudit).where(WebsiteAudit.business_id == lead_id, WebsiteAudit.org_id == p.org_id)
                  .order_by(WebsiteAudit.created_at.desc()))
    return _audit_out(a)


@router.get("/leads/{lead_id}/recommendations")
def recommendations(lead_id: uuid.UUID, p: Principal = Depends(require_roles(*READ)), db: Session = Depends(get_db)):
    biz = get_lead_or_404(db, p.org_id, lead_id)
    recs = db.scalars(select(AiRecommendation).where(
        AiRecommendation.business_id == lead_id, AiRecommendation.org_id == p.org_id, AiRecommendation.status == "active")
        .order_by(AiRecommendation.confidence.desc())).all()
    sigs = db.scalars(select(BusinessSignal).where(BusinessSignal.business_id == lead_id)).all()
    return {
        "analyzed": biz.scored_at is not None,
        "recommendations": [{"id": str(r.id), "service": r.service, "service_label": ag.SERVICES.get(r.service, r.service),
                             "agent": r.agent, "confidence": r.confidence, "confidence_label": r.confidence_label,
                             "summary": r.summary, "evidence": r.evidence, "problems": r.problems, "pitch": r.pitch,
                             "questions": r.questions, "next_action": r.next_action, "generated_by": r.generated_by}
                            for r in recs],
        "unknowns": [{"key": s.key, "text": s.text} for s in sigs if s.kind == "unknown"],
    }


@router.get("/leads/{lead_id}/score")
def score(lead_id: uuid.UUID, p: Principal = Depends(require_roles(*READ)), db: Session = Depends(get_db)):
    get_lead_or_404(db, p.org_id, lead_id)
    s = db.scalar(select(LeadScore).where(LeadScore.business_id == lead_id, LeadScore.org_id == p.org_id)
                  .order_by(LeadScore.created_at.desc()))
    if not s:
        return {"scored": False}
    return {"scored": True, "total": s.total, "band": s.band, "breakdown": s.breakdown, "weights": s.weights,
            "verification_confidence": s.verification_confidence, "created_at": s.created_at.isoformat(),
            "note": "Sales opportunity score and verification confidence are separate measures."}


class ConfigIn(BaseModel):
    weights: dict[str, float]
    target_industries: list[str] = []


@router.get("/scoring/config")
def get_config(p: Principal = Depends(require_roles(*READ)), db: Session = Depends(get_db)):
    w, t = analysis.get_scoring_config(db, p.org_id)
    return {"weights": w, "target_industries": t, "defaults": scoring.DEFAULT_WEIGHTS,
            "bands": {"hot": "80-100", "warm": "60-79", "cold": "40-59", "low_priority": "0-39"}}


@router.put("/scoring/config")
def put_config(body: ConfigIn, request: Request, p: Principal = Depends(require_roles(*ADMIN)), db: Session = Depends(get_db)):
    err = scoring.validate_weights(body.weights)
    if err:
        raise HTTPException(422, err)
    cfg = db.scalar(select(ScoringConfig).where(ScoringConfig.org_id == p.org_id))
    if not cfg:
        cfg = ScoringConfig(org_id=p.org_id)
        db.add(cfg)
    cfg.weights, cfg.updated_by = body.weights, p.user.id
    cfg.target_industries = [t.strip().lower() for t in body.target_industries if t.strip()] or scoring.DEFAULT_TARGETS
    write_audit(db, org_id=p.org_id, user_id=p.user.id, action="scoring.config_updated", entity_type="scoring_config",
                changes={"weights": body.weights}, ip=client_ip(request))
    db.commit()
    return {"weights": cfg.weights, "target_industries": cfg.target_industries}


@router.get("/website-audits")
def list_audits(p: Principal = Depends(require_roles(*READ)), db: Session = Depends(get_db), limit: int = 100):
    from app.models import Business
    rows = db.execute(select(WebsiteAudit, Business.name).join(Business, Business.id == WebsiteAudit.business_id)
                      .where(WebsiteAudit.org_id == p.org_id, Business.deleted_at.is_(None))
                      .order_by(WebsiteAudit.created_at.desc()).limit(min(limit, 200))).all()
    out = []
    for a, name in rows:
        f = a.results.get("findings", {})
        gaps = [k for k in ("mobile_viewport", "https", "online_booking", "chat_widget", "crm_tracking") if f.get(k, {}).get("status") == "not_detected"]
        out.append({"id": str(a.id), "lead_id": str(a.business_id), "business_name": name, "url": a.url, "status": a.status,
                    "https": a.https, "response_ms": a.response_ms, "gaps": gaps, "created_at": a.created_at.isoformat(), "error": a.error})
    return out
