"""Orchestrates one analysis run: audit website -> build evidence signals -> agents -> score."""
import uuid
from datetime import datetime, timezone

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session, selectinload

from app.models import (AiRecommendation, Business, BusinessSignal, DetectedTechnology, LeadScore, ScoringConfig,
                        WebsiteAudit)
from app.countries.registry import COUNTRIES
from app.core.config import get_settings
from app.services import agents as ag
from app.services import llm as llm_mod
from app.services import scoring
from app.services.api_usage import log_api_call
from app.services.audit import write_audit
from app.services.events import emit_event
from app.services.integrations import get_credentials, is_connected
from app.services.pagespeed import fetch_pagespeed
from app.services.safe_fetch import SafeFetcher
from app.services.website_analyzer import analyze_html

SITE_KEYS = ["https", "mobile_viewport", "contact_form", "online_booking", "ecommerce", "chat_widget", "whatsapp_link",
             "crm_tracking", "analytics", "app_store_links", "faq_content", "phone_visible", "email_visible", "cms",
             "stale_site", "accessibility", "performance"]
CONTEXT = [("industry_retail", ag.RETAIL, "typically sell products that can be sold online"),
           ("industry_appointments", ag.APPOINTMENT, "typically work by appointment"),
           ("industry_enquiries", ag.ENQUIRY_HEAVY, "typically receive many repeat customer questions"),
           ("industry_followups", ag.FOLLOWUP_HEAVY, "typically manage long enquiry follow-up cycles"),
           ("industry_app", ag.APP_FRIENDLY, "typically have customers who return often")]


def make_fetcher() -> SafeFetcher:  # tests replace this
    return SafeFetcher(delay=0.5)


def load_business(db: Session, org_id: uuid.UUID, business_id: uuid.UUID) -> Business | None:
    return db.scalar(select(Business).where(Business.id == business_id, Business.org_id == org_id, Business.deleted_at.is_(None))
                     .options(selectinload(Business.locations), selectinload(Business.contacts), selectinload(Business.sources)))


def audit_website(db: Session, org_id: uuid.UUID, biz: Business, fetcher=None) -> WebsiteAudit | None:
    if not biz.website:
        return None
    fetcher = fetcher or make_fetcher()
    res = fetcher.fetch(biz.website)
    audit = WebsiteAudit(org_id=org_id, business_id=biz.id, url=biz.website, final_url=res.final_url, status=res.status,
                         http_status=res.http_status, response_ms=res.elapsed_ms, page_bytes=res.size, error=res.error,
                         https=(res.final_url or biz.website).startswith("https://"), results={})
    if res.status == "ok":
        phones = [c.value for c in biz.contacts if c.kind == "phone"]
        audit.results = analyze_html(res, biz.name, phones, biz.website)
        if is_connected(db, org_id, "pagespeed"):
            ps = fetch_pagespeed(get_credentials(db, org_id, "pagespeed")["api_key"], res.final_url or biz.website)
            log_api_call(db, org_id, "pagespeed", "runPagespeed", "ok" if ps["status"] == "ok" else "error",
                         error=ps.get("error"))
            audit.results["pagespeed"] = ps
            if ps["status"] == "ok" and ps["performance_score"] < 50:
                audit.results["findings"]["performance"] = {
                    "status": "detected", "evidence": f"Google PageSpeed mobile performance score is {ps['performance_score']}/100.",
                    "value": ps}
        else:
            audit.results["pagespeed"] = {"status": "not_connected"}
    db.add(audit)
    db.flush()
    for t in audit.results.get("technologies", []):
        db.add(DetectedTechnology(org_id=org_id, business_id=biz.id, audit_id=audit.id, name=t["name"],
                                  category=t["category"], evidence=t["evidence"][:300]))
    # website status is earned from evidence
    if res.status == "ok":
        assoc = audit.results["findings"]["domain_association"]["status"] == "detected"
        biz.website_status = "verified" if assoc else "unconfirmed"
        if assoc and biz.verification_status == "unverified":
            biz.verification_status = "partially_verified"
    elif res.status == "unreachable":
        biz.website_status = "unreachable"
    return audit


def build_signals(biz: Business, audit: WebsiteAudit | None) -> list[ag.Signal]:
    sig: list[ag.Signal] = []
    if not biz.website:
        sig.append(ag.Signal("website_missing", "detected", "No official website is listed in our records for this business."))
    elif audit is None or audit.status != "ok":
        reason = {"unreachable": "The listed website could not be reached.",
                  "blocked_by_robots": "The website asks automated tools not to review it (robots.txt), so it was not reviewed.",
                  "blocked_unsafe": "The website address could not be safely reviewed."}.get(audit.status if audit else "", "The website has not been analysed yet.")
        if audit and audit.status == "unreachable":
            sig.append(ag.Signal("website_unreachable", "detected", f"{reason} {audit.error or ''}".strip()))
        for k in SITE_KEYS:
            sig.append(ag.Signal(k, "unknown", f"Not reviewed: {reason}"))
    else:
        for k in SITE_KEYS:
            f = audit.results["findings"].get(k)
            if f:
                sig.append(ag.Signal(k, "detected" if f["status"] == "detected" else "not_detected", f["evidence"]))
    for key, group, why in CONTEXT:
        if ag.industry_in(biz.industry, group):
            sig.append(ag.Signal(key, "context", f"Businesses in '{biz.industry}' {why} (industry assumption, not observed for this business)."))
    return sig


def _score_inputs(biz: Business, signals: list[ag.Signal]):
    kinds = {s.key: s.kind for s in signals}
    emails = [c for c in biz.contacts if c.kind == "email" and c.deleted_at is None]
    loc = biz.locations[0] if biz.locations else None
    return {
        "industry": biz.industry, "verification_status": biz.verification_status, "last_verified_at": biz.last_verified_at,
        "has_phone": any(c.kind == "phone" and c.deleted_at is None for c in biz.contacts), "has_email": bool(emails),
        "email_verified": any(c.verification_status == "verified" for c in emails), "has_website": bool(biz.website),
        "website_ok": biz.website_status in ("verified", "unconfirmed"), "website_verified": biz.website_status == "verified",
        "source_count": len(biz.sources), "location_count": len(biz.locations),
        "country_supported": bool(loc and loc.country_code in COUNTRIES)}, kinds


def get_scoring_config(db: Session, org_id: uuid.UUID) -> tuple[dict, list[str]]:
    cfg = db.scalar(select(ScoringConfig).where(ScoringConfig.org_id == org_id))
    if cfg and cfg.weights:
        return cfg.weights, cfg.target_industries or scoring.DEFAULT_TARGETS
    return dict(scoring.DEFAULT_WEIGHTS), list(scoring.DEFAULT_TARGETS)


def _enhance(llm, biz: Business, drafts: list[ag.Draft]) -> dict[str, dict]:
    """Optional LLM polish. Only the evidence is supplied; unsafe or malformed output is discarded."""
    out = {}
    for d in drafts[:3]:
        facts = [e.text for e in d.evidence if e.kind in ("detected", "not_detected")]
        if not facts:
            continue
        prompt = (f"Business: {biz.name} ({biz.industry or 'industry unknown'}).\nService to position: {ag.SERVICES[d.service]}.\n"
                  "Observed facts (use ONLY these):\n- " + "\n- ".join(facts) +
                  '\nReturn JSON {"summary": "<one sentence>", "pitch": "<two sentences, internal sales angle>"}. '
                  "Do not claim the business loses customers, money or revenue. Do not promise results or invent facts.")
        try:
            data = llm_mod.parse_json_object(llm.complete("You write cautious, factual B2B sales notes.", prompt, 300))
        except llm_mod.LLMError:
            continue
        if data and llm_mod.is_safe_copy(str(data.get("summary", ""))) and llm_mod.is_safe_copy(str(data.get("pitch", ""))):
            out[d.service] = {"summary": str(data["summary"])[:500], "pitch": str(data["pitch"])[:900]}
    return out


def analyze_business(db: Session, org_id: uuid.UUID, business_id: uuid.UUID, fetcher=None, user_id=None) -> dict:
    biz = load_business(db, org_id, business_id)
    if not biz:
        raise LookupError("Lead not found.")
    audit = audit_website(db, org_id, biz, fetcher)
    signals = build_signals(biz, audit)

    db.execute(delete(BusinessSignal).where(BusinessSignal.business_id == biz.id))
    for s in signals:
        db.add(BusinessSignal(org_id=org_id, business_id=biz.id, key=s.key, kind=s.kind, text=s.text[:400],
                              source="industry_context" if s.kind == "context" else ("business_record" if s.key == "website_missing" else "website_audit")))

    ctx = ag.Ctx(biz.industry, signals, location_count=len(biz.locations))
    drafts = [d for analyst in ag.ANALYSTS for d in analyst(ctx)]
    final = ag.sales_intelligence(drafts)

    llm = llm_mod.get_llm(db, org_id)
    polished = _enhance(llm, biz, final) if llm else {}

    db.execute(update(AiRecommendation).where(AiRecommendation.business_id == biz.id, AiRecommendation.status == "active")
               .values(status="superseded"))
    for d in final:
        p = polished.get(d.service)
        name = ag.SERVICES[d.service]
        top = next((e.text for e in d.evidence if e.kind in ("detected", "not_detected")), "")
        db.add(AiRecommendation(
            org_id=org_id, business_id=biz.id, service=d.service, agent=d.agent, confidence=d.confidence,
            confidence_label=ag.label_for(d.confidence),
            summary=p["summary"] if p else f"{name}: {top}",
            evidence=[{"key": e.key, "kind": e.kind, "text": e.text} for e in d.evidence],
            problems=d.problems, pitch=p["pitch"] if p else ag.build_pitch(biz.name, d),
            questions=d.questions, next_action=ag.next_action(d), generated_by="llm+rules" if p else "rules"))

    weights, targets = get_scoring_config(db, org_id)
    inputs, kinds = _score_inputs(biz, signals)
    res = scoring.compute_score(biz=inputs, recs={d.service: d.confidence for d in final}, signals=kinds,
                                weights=weights, targets=targets, freshness_days=get_settings().freshness_days)
    db.add(LeadScore(org_id=org_id, business_id=biz.id, total=res["total"], band=res["band"], breakdown=res["breakdown"],
                     weights=weights, verification_confidence=res["verification_confidence"]))
    biz.lead_score, biz.score_band, biz.scored_at = res["total"], res["band"], datetime.now(timezone.utc)
    if biz.stage in ("new", "discovered"):
        biz.stage = "analyzed"
    write_audit(db, org_id=org_id, user_id=user_id, action="lead.analyzed", entity_type="business", entity_id=biz.id,
                changes={"score": res["total"], "band": res["band"], "services": [d.service for d in final],
                         "website_audit": audit.status if audit else "no_website"})
    db.commit()
    if res["band"] == "hot":
        emit_event(db, org_id, "lead.hot", {"business_id": str(biz.id), "name": biz.name, "score": res["total"]})
        db.commit()
    return {"audit_status": audit.status if audit else "no_website", "recommendations": len(final),
            "score": res["total"], "band": res["band"]}
