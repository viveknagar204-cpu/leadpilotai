"""Explainable 0-100 lead score. Every component stores its points and reasons; missing evidence is
flagged 'unknown' and scores zero rather than being guessed. Verification confidence is kept separate."""
from datetime import datetime, timedelta, timezone

DEFAULT_WEIGHTS = {"business_fit": 15, "website_opportunity": 20, "automation_opportunity": 20,
                   "ai_crm_opportunity": 15, "contact_quality": 10, "activity_freshness": 10, "purchasing_potential": 10}
DEFAULT_TARGETS = ["health", "hospital", "dental", "education", "school", "college", "coaching", "restaurant", "hotel",
                   "retail", "e-commerce", "real estate", "construction", "manufactur", "automotive", "logistics",
                   "travel", "hospitality", "financ", "professional", "legal", "software", "agency", "startup", "fitness",
                   "beauty", "salon", "event", "wholesale", "agricultur"]
BANDS = [(80, "hot"), (60, "warm"), (40, "cold"), (0, "low_priority")]
VERIFY_BASE = {"business_verified": 70, "partially_verified": 40, "outdated": 30, "unverified": 10, "invalid": 0}


def band_for(total: int) -> str:
    return next(b for lo, b in BANDS if total >= lo)


def validate_weights(w: dict) -> str | None:
    if set(w) != set(DEFAULT_WEIGHTS):
        return "Weights must include exactly: " + ", ".join(DEFAULT_WEIGHTS)
    if any((not isinstance(v, (int, float))) or v < 0 for v in w.values()):
        return "Weights must be non-negative numbers."
    if round(sum(w.values())) != 100:
        return f"Weights must add up to 100 (currently {round(sum(w.values()))})."
    return None


def _top(recs: dict[str, float], services: list[str], n: int = 1) -> float:
    vals = sorted((recs.get(s, 0.0) for s in services), reverse=True)[:n]
    return sum(vals) / n if vals else 0.0


def compute_score(*, biz: dict, recs: dict[str, float], signals: dict[str, str], weights: dict, targets: list[str],
                  freshness_days: int = 180) -> dict:
    """biz keys: industry, verification_status, last_verified_at, has_phone, has_email, email_verified, has_website,
    website_ok, source_count, location_count, country_supported. signals: key -> kind."""
    comps: dict[str, dict] = {}

    def comp(name, fraction, reasons, unknown=False):
        w = weights[name]
        comps[name] = {"score": round(w * max(0.0, min(1.0, fraction)), 1), "max": w, "reasons": reasons, "unknown": unknown}

    # business fit
    reasons, frac = [], 0.0
    ind = (biz.get("industry") or "").lower()
    if not ind:
        reasons.append("Industry is unknown.")
    elif any(t in ind for t in targets):
        frac += 0.55
        reasons.append(f"Industry '{biz['industry']}' is in your target list.")
    else:
        reasons.append(f"Industry '{biz['industry']}' is outside your target list.")
    if biz.get("country_supported"):
        frac += 0.15
        reasons.append("Located in a supported country.")
    if biz.get("verification_status") == "invalid":
        frac, reasons = 0.0, ["The business appears closed or invalid."]
    elif biz.get("verification_status") == "business_verified":
        frac += 0.3
        reasons.append("Business existence is verified.")
    comp("business_fit", frac, reasons, unknown=not ind)

    reviewed = signals.get("website_missing") == "detected" or biz.get("website_ok") or signals.get("website_unreachable") == "detected"
    web = recs.get("website_development", 0.0) + 0.0
    comp("website_opportunity", web,
         [f"Website opportunity confidence {round(web * 100)}%."] if web else
         (["No website issues found on the pages reviewed."] if reviewed else ["Website not reviewed yet."]),
         unknown=not reviewed)
    auto = max(recs.get("business_process_automation", 0.0), recs.get("api_integration", 0.0))
    comp("automation_opportunity", auto, [f"Automation opportunity confidence {round(auto * 100)}%."] if auto else
         ["No automation evidence."], unknown=not reviewed and auto == 0)
    aicrm = _top(recs, ["ai_chatbot", "ai_agent_development", "crm_development"], 2)
    comp("ai_crm_opportunity", aicrm, [f"AI/CRM opportunity confidence {round(aicrm * 100)}%."] if aicrm else
         ["No AI or CRM evidence."], unknown=not reviewed and aicrm == 0)

    pts, reasons = 0.0, []
    if biz.get("has_phone"):
        pts += 0.4; reasons.append("A valid public phone number is on record.")
    if biz.get("has_email"):
        pts += 0.3; reasons.append("A public business email is on record.")
    if biz.get("email_verified"):
        pts += 0.2; reasons.append("The email domain accepts mail.")
    if biz.get("has_website"):
        pts += 0.1
    comp("contact_quality", pts, reasons or ["No contact details on record."], unknown=False)

    now = datetime.now(timezone.utc)
    lv = biz.get("last_verified_at")
    reasons, frac = [], 0.0
    if lv:
        lv = lv if lv.tzinfo else lv.replace(tzinfo=timezone.utc)
        if now - lv <= timedelta(days=freshness_days):
            frac += 0.7; reasons.append("Verified recently.")
        else:
            reasons.append("Last verification is older than the freshness window.")
    if signals.get("stale_site") == "not_detected":
        frac += 0.3; reasons.append("The website shows recent activity.")
    comp("activity_freshness", frac, reasons or ["No freshness evidence."], unknown=not lv)

    # Observable digital-investment signals only. Revenue, budget and company size are never inferred.
    pts, reasons = 0.0, []
    if signals.get("ecommerce") == "detected":
        pts += 0.35; reasons.append("Sells online.")
    if biz.get("location_count", 1) > 1:
        pts += 0.3; reasons.append("Operates from several locations.")
    if signals.get("analytics") == "detected":
        pts += 0.2; reasons.append("Invests in analytics or advertising tracking.")
    if signals.get("cms") == "detected":
        pts += 0.15; reasons.append("Runs on a managed website platform.")
    comp("purchasing_potential", pts, (reasons + ["Observable signals only; revenue and budget are not estimated."]),
         unknown=not reasons)

    total = round(sum(c["score"] for c in comps.values()))
    vc = VERIFY_BASE.get(biz.get("verification_status"), 10)
    vc += 10 if biz.get("website_verified") else 0
    vc += 10 if biz.get("email_verified") else 0
    vc += 10 if biz.get("source_count", 1) >= 2 else 0
    return {"total": total, "band": band_for(total), "breakdown": comps, "verification_confidence": min(100, vc)}
