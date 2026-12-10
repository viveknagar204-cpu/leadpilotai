import httpx

_TRANSPORT: httpx.BaseTransport | None = None
URL = "https://www.googleapis.com/pagespeedonline/v5/runPagespeed"


def fetch_pagespeed(api_key: str, url: str) -> dict:
    try:
        with httpx.Client(timeout=60, transport=_TRANSPORT) as c:
            r = c.get(URL, params={"url": url, "strategy": "mobile", "category": "performance", "key": api_key})
    except httpx.HTTPError as exc:
        return {"status": "error", "error": exc.__class__.__name__}
    if r.status_code != 200:
        return {"status": "error", "error": f"HTTP {r.status_code}"}
    score = r.json().get("lighthouseResult", {}).get("categories", {}).get("performance", {}).get("score")
    if score is None:
        return {"status": "error", "error": "No score returned"}
    return {"status": "ok", "strategy": "mobile", "performance_score": round(score * 100)}


def test_pagespeed(creds: dict) -> tuple[bool, str | None]:
    if not creds.get("api_key"):
        return False, "API key is missing."
    res = fetch_pagespeed(creds["api_key"], "https://example.com")
    return (True, None) if res["status"] == "ok" else (False, res.get("error"))
