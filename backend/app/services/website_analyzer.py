"""Turns a fetched homepage into structured, evidence-bearing findings.

Only the homepage is reviewed. 'not_detected' therefore means "not visible on the page reviewed",
never "the business does not have it"."""
import re
from datetime import datetime, timezone
from urllib.parse import urlparse

from bs4 import BeautifulSoup
from rapidfuzz import fuzz

from app.services.normalize import normalize_name
from app.services.safe_fetch import FetchResult

TECH_RULES: list[tuple[str, str, list[str]]] = [  # (name, category, html needles)
    ("WordPress", "cms", ["wp-content", "wp-includes", 'content="wordpress']),
    ("Wix", "cms", ["wixstatic.com", "wix.com"]),
    ("Squarespace", "cms", ["squarespace.com", "static1.squarespace"]),
    ("Webflow", "cms", ["webflow.com", 'data-wf-page']),
    ("Joomla", "cms", ['content="joomla']),
    ("Drupal", "cms", ['content="drupal', "/sites/default/files"]),
    ("Shopify", "ecommerce", ["cdn.shopify.com", "shopify.theme"]),
    ("WooCommerce", "ecommerce", ["woocommerce"]),
    ("Magento", "ecommerce", ["mage/cookies", "magento"]),
    ("Calendly", "booking", ["calendly.com"]),
    ("Acuity Scheduling", "booking", ["acuityscheduling.com"]),
    ("SimplyBook.me", "booking", ["simplybook"]),
    ("Setmore", "booking", ["setmore.com"]),
    ("Booksy", "booking", ["booksy.com"]),
    ("OpenTable", "booking", ["opentable."]),
    ("Zocdoc", "booking", ["zocdoc.com"]),
    ("Tawk.to", "chat", ["tawk.to"]), ("Intercom", "chat", ["intercom.io", "intercomcdn"]),
    ("Drift", "chat", ["drift.com", "js.driftt.com"]), ("Crisp", "chat", ["crisp.chat"]),
    ("Tidio", "chat", ["tidio.co", "tidiochat"]), ("LiveChat", "chat", ["livechatinc.com"]),
    ("Zendesk", "chat", ["zopim", "zendesk.com/embeddable"]), ("Freshchat", "chat", ["freshchat"]),
    ("HubSpot", "crm", ["js.hs-scripts.com", "hubspot.com", "hs-analytics"]),
    ("Zoho", "crm", ["zoho.com", "zohopublic", "salesiq.zoho"]),
    ("Salesforce", "crm", ["salesforce.com", "pardot"]),
    ("Google Analytics", "analytics", ["googletagmanager.com", "google-analytics.com", "gtag("]),
    ("Meta Pixel", "analytics", ["connect.facebook.net", "fbq("]),
]
BOOKING_TEXT = re.compile(r"book (an? )?(appointment|now|a table|online|a visit|a consultation)|schedule (an? )?(appointment|visit|call)|reserve (a )?table|online booking", re.I)
CART_TEXT = re.compile(r"add to cart|add to basket|view cart|checkout|buy now", re.I)
APP_LINK = re.compile(r"play\.google\.com/store/apps|apps\.apple\.com", re.I)
FAQ_TEXT = re.compile(r"\bfaq\b|frequently asked", re.I)


def analyze_html(fetch: FetchResult, business_name: str, business_phones: list[str], url: str) -> dict:
    """Returns the findings dict. Each finding: {status: detected|not_detected, evidence: str}."""
    html = fetch.text
    soup = BeautifulSoup(html, "html.parser")
    low = html.lower()
    text = soup.get_text(" ", strip=True)
    f: dict = {}

    def put(key, detected: bool, yes: str, no: str):
        f[key] = {"status": "detected" if detected else "not_detected", "evidence": yes if detected else no}

    parsed = urlparse(fetch.final_url or url)
    put("https", parsed.scheme == "https", "Page is served over HTTPS.", "Page was served over plain HTTP, not HTTPS.")

    viewport = soup.find("meta", attrs={"name": re.compile("^viewport$", re.I)})
    put("mobile_viewport", viewport is not None, "A responsive viewport meta tag is present.",
        "No responsive viewport meta tag was found on the homepage.")

    forms = soup.find_all("form")
    contact_form = any(fm.find(["textarea"]) or fm.find("input", attrs={"type": re.compile("email|tel", re.I)}) for fm in forms)
    put("contact_form", contact_form, "A contact or enquiry form is present.", "No contact or enquiry form was found on the homepage.")

    tech = []
    for name, cat, needles in TECH_RULES:
        hit = next((n for n in needles if n in low), None)
        if hit:
            tech.append({"name": name, "category": cat, "evidence": f"Page source references '{hit}'."})
    cats = {t["category"]: t for t in tech}  # first hit per category
    by_cat = lambda c: [t for t in tech if t["category"] == c]

    booking_link = BOOKING_TEXT.search(text) or by_cat("booking")
    put("online_booking", bool(booking_link),
        "Online booking is offered (" + (by_cat("booking")[0]["name"] if by_cat("booking") else "booking call-to-action text") + ").",
        "No online booking or appointment option was visible on the homepage.")
    ecommerce = bool(by_cat("ecommerce")) or bool(CART_TEXT.search(text))
    put("ecommerce", ecommerce, "Online selling signals found (" + (by_cat("ecommerce")[0]["name"] if by_cat("ecommerce") else "cart/checkout text") + ").",
        "No online shop or cart functionality was visible on the homepage.")
    wa = "wa.me/" in low or "api.whatsapp.com" in low
    put("chat_widget", bool(by_cat("chat")), "A live chat or chatbot widget is installed (" + (by_cat("chat")[0]["name"] if by_cat("chat") else "") + ").",
        "No chat or chatbot widget was detected on the homepage.")
    put("whatsapp_link", wa, "A WhatsApp contact link is present.", "No WhatsApp contact link was found on the homepage.")
    put("crm_tracking", bool(by_cat("crm")), "CRM/marketing tooling detected (" + (by_cat("crm")[0]["name"] if by_cat("crm") else "") + ").",
        "No CRM or marketing-automation scripts were detected on the homepage.")
    put("analytics", bool(by_cat("analytics")), "Analytics or ad tracking is installed.", "No analytics or ad-tracking scripts were detected.")
    put("app_store_links", bool(APP_LINK.search(html)), "Links to a mobile app listing are present.", "No links to a mobile app were found on the homepage.")
    put("faq_content", bool(FAQ_TEXT.search(text)), "FAQ content or an FAQ link is present.", "No FAQ section or link was found on the homepage.")
    put("phone_visible", bool(soup.select('a[href^="tel:"]')) or bool(re.search(r"\+?\d[\d\s().-]{8,}\d", text)),
        "A phone number is visible.", "No phone number was visible on the homepage.")
    put("email_visible", bool(soup.select('a[href^="mailto:"]')), "An email link is present.", "No email link was found on the homepage.")

    cms = (by_cat("cms") or [None])[0]
    gen = soup.find("meta", attrs={"name": re.compile("^generator$", re.I)})
    f["cms"] = {"status": "detected" if cms else "not_detected",
                "evidence": f"Built with {cms['name']}." if cms else "The website platform could not be reliably identified.",
                "value": cms["name"] if cms else (gen.get("content") if gen else None)}

    years = [int(y) for y in re.findall(r"(?:©|&copy;|copyright)[^0-9]{0,20}((?:19|20)\d{2})", html, re.I)]
    this_year = datetime.now(timezone.utc).year
    if years:
        y = max(years)
        f["stale_site"] = {"status": "detected" if y <= this_year - 3 else "not_detected",
                           "evidence": f"The footer copyright year is {y}." if y <= this_year - 3 else f"The footer copyright year is {y}.",
                           "value": y}
    imgs = soup.find_all("img")
    missing_alt = [i for i in imgs if not (i.get("alt") or "").strip()]
    f["accessibility"] = {"status": "detected" if (imgs and len(missing_alt) / len(imgs) > 0.5) or not soup.find("html", attrs={"lang": True}) else "not_detected",
                          "evidence": f"{len(missing_alt)} of {len(imgs)} images have no alt text; page language {'is' if soup.find('html', attrs={'lang': True}) else 'is not'} declared.",
                          "value": {"images": len(imgs), "missing_alt": len(missing_alt)}}
    slow = (fetch.elapsed_ms or 0) > 3000 or (fetch.size or 0) > 2_500_000
    f["performance"] = {"status": "detected" if slow else "not_detected",
                        "evidence": f"The homepage took {fetch.elapsed_ms} ms and was {round((fetch.size or 0) / 1024)} KB.",
                        "value": {"response_ms": fetch.elapsed_ms, "bytes": fetch.size}}

    # does this site actually belong to this business?
    title = (soup.title.string.strip() if soup.title and soup.title.string else "")
    h1 = " ".join(h.get_text(" ", strip=True) for h in soup.find_all("h1"))
    haystack = normalize_name(f"{title} {h1} {text[:3000]}")
    digits = re.sub(r"\D", "", text)
    name_match = fuzz.partial_ratio(normalize_name(business_name), haystack) >= 85 if haystack else False
    phone_match = any(re.sub(r"\D", "", p)[-9:] in digits for p in business_phones if len(re.sub(r"\D", "", p)) >= 9)
    f["domain_association"] = {"status": "detected" if (name_match or phone_match) else "not_detected",
                               "evidence": "The site mentions the business name or its phone number." if (name_match or phone_match)
                               else "The business name and phone number were not found on the site, so it could not be confirmed as theirs."}
    meta_desc = soup.find("meta", attrs={"name": re.compile("^description$", re.I)})
    return {"title": title[:200], "meta_description": (meta_desc.get("content") or "")[:300] if meta_desc else None,
            "findings": f, "technologies": tech, "pages_reviewed": [fetch.final_url or url]}
