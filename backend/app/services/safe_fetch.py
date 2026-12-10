"""Polite, SSRF-safe page fetching: public IPs only (re-checked on every redirect), robots.txt honoured,
size/time limits, honest User-Agent. Never bypasses blocks, logins, CAPTCHAs or rate limits."""
import ipaddress
import socket
import time
from dataclasses import dataclass
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx

USER_AGENT = "LeadPilotBot/1.0 (business research; respects robots.txt)"
MAX_BYTES = 1_500_000
MAX_REDIRECTS = 3
TIMEOUT = 10


def default_resolve(host: str) -> list[str]:
    try:
        return list({ai[4][0] for ai in socket.getaddrinfo(host, None)})
    except socket.gaierror:
        return []


@dataclass
class FetchResult:
    status: str  # ok | unreachable | blocked_by_robots | blocked_unsafe | error
    final_url: str | None = None
    http_status: int | None = None
    text: str = ""
    elapsed_ms: int | None = None
    size: int | None = None
    error: str | None = None


class SafeFetcher:
    def __init__(self, transport: httpx.BaseTransport | None = None, resolve=default_resolve, delay: float = 0.0):
        self.transport, self.resolve, self.delay = transport, resolve, delay

    def _classify(self, url: str) -> str:
        """'public' | 'unsafe' (private/invalid target) | 'nodns' (domain does not resolve)."""
        host = urlparse(url).hostname
        if not host or urlparse(url).scheme not in ("http", "https"):
            return "unsafe"
        ips = self.resolve(host)
        if not ips:
            return "nodns"
        try:
            return "public" if all(ipaddress.ip_address(ip).is_global for ip in ips) else "unsafe"
        except ValueError:
            return "unsafe"

    def _public(self, url: str) -> bool:
        return self._classify(url) == "public"

    def _robots_allows(self, client: httpx.Client, url: str) -> bool:
        p = urlparse(url)
        robots_url = f"{p.scheme}://{p.netloc}/robots.txt"
        if not self._public(robots_url):
            return False
        try:
            r = client.get(robots_url, headers={"User-Agent": USER_AGENT})
        except httpx.HTTPError:
            return True  # robots.txt unreachable: standard convention is to proceed
        if r.status_code in (401, 403):
            return False  # access restricted: do not crawl
        if r.status_code != 200:
            return True
        rp = RobotFileParser()
        rp.parse(r.text[:200_000].splitlines())
        return rp.can_fetch(USER_AGENT, url)

    def fetch(self, url: str) -> FetchResult:
        kind = self._classify(url)
        if kind == "nodns":
            return FetchResult("unreachable", final_url=url, error="The domain does not resolve (no DNS record).")
        if kind != "public":
            return FetchResult("blocked_unsafe", error="Address is not a public web host.")
        start = time.monotonic()
        with httpx.Client(timeout=TIMEOUT, transport=self.transport, follow_redirects=False) as client:
            if not self._robots_allows(client, url):
                return FetchResult("blocked_by_robots", final_url=url, error="robots.txt does not allow this page.")
            current = url
            for _ in range(MAX_REDIRECTS + 1):
                if not self._public(current):
                    return FetchResult("blocked_unsafe", final_url=current, error="Redirected to a non-public address.")
                if self.delay:
                    time.sleep(self.delay)
                try:
                    with client.stream("GET", current, headers={"User-Agent": USER_AGENT, "Accept": "text/html"}) as r:
                        if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("location"):
                            current = urljoin(current, r.headers["location"])
                            continue
                        body = b""
                        for chunk in r.iter_bytes():
                            body += chunk
                            if len(body) > MAX_BYTES:
                                break
                        ms = int((time.monotonic() - start) * 1000)
                        if r.status_code >= 400:
                            return FetchResult("unreachable", current, r.status_code, elapsed_ms=ms,
                                               error=f"Website returned HTTP {r.status_code}.")
                        ctype = r.headers.get("content-type", "")
                        if "html" not in ctype and ctype:
                            return FetchResult("error", current, r.status_code, elapsed_ms=ms, error="Not an HTML page.")
                        return FetchResult("ok", current, r.status_code, body.decode(r.encoding or "utf-8", "replace"),
                                           ms, len(body))
                except httpx.HTTPError as exc:
                    return FetchResult("unreachable", current, error=f"Could not connect ({exc.__class__.__name__}).")
            return FetchResult("error", current, error="Too many redirects.")
