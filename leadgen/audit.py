"""
HTTP + website auditing — shared, vertical-agnostic (polite UA, timeout, retry,
builder/SSL/mobile checks) so every vertical fetches the same safe way.

Set the LEADGEN_UA env var to advertise your own contact string when crawling.
"""

from __future__ import annotations

import os
import re
import time
from urllib.parse import urljoin, urlparse

import requests

from ._version import __version__
from .net import BlockedURL, RateLimiter, is_public_url

_UA_ENV = os.environ.get("LEADGEN_UA", "").strip()
_contact = ""


def set_contact(contact: str | None) -> None:
    """Add a contact (an email or URL) to the user agent so a site owner who sees
    the request in their logs can tell who sent it. Printable ASCII only, short;
    an empty value clears it. LEADGEN_UA, when set, still wins outright."""
    global _contact
    clean = "".join(ch for ch in str(contact or "") if 32 <= ord(ch) < 127 and ch not in "();")
    _contact = clean.strip()[:120]


def user_agent() -> str:
    """The User-Agent sent on every request, read at call time so a GUI setting
    takes effect without a restart."""
    if _UA_ENV:
        return _UA_ENV
    tail = _contact or "lead-gen research tool"
    return f"LeadGen/{__version__} (+https://github.com/Dukotah/leadgen; {tail})"


UA = user_agent()  # import-time snapshot, kept for backwards compatibility
AUDIT_TIMEOUT = 6

# Domains that mean "no real website" — a social/listing page, not an owned site.
WEAK_DOMAINS = (
    "yelp.com",
    "yelp.to",
    "facebook.com",
    "fb.com",
    "instagram.com",
    "yellowpages.com",
    "localsearch.com",
    "google.com",
    "youtube.com",
    "linkedin.com",
    "twitter.com",
    "x.com",
    "tiktok.com",
    "pinterest.com",
    "groupon.com",
    "nextdoor.com",
    "linktr.ee",
    "linktree.com",
    "business.site",
    "wixsite.com",
    "mapquest.com",
    "tripadvisor.com",
)

# Hosts that are listings/marketplaces, never a business's own site. Kept public
# for verticals that want a wider "not a real website" net than WEAK_DOMAINS.
DIRECTORY_HOSTS = WEAK_DOMAINS + (
    "wikipedia.org",
    "bbb.org",
    "manta.com",
    "chamberofcommerce.com",
    "indeed.com",
    "glassdoor.com",
    "apple.com",
    "bing.com",
    "duckduckgo.com",
    "amazon.com",
    "doordash.com",
    "ubereats.com",
    "grubhub.com",
    "opentable.com",
    "zillow.com",
    "realtor.com",
    "redfin.com",
    "trulia.com",
    "homes.com",
)


def hostname(url: str) -> str:
    if not url:
        return ""
    u = url if "://" in url else "http://" + url
    try:
        return (urlparse(u).hostname or "").lower()
    except Exception:
        return ""


def is_weak_url(url: str) -> tuple[bool, str]:
    """(is_weak, matched_domain). Matches on host boundary, not substring, so
    "x.com" won't flag "fedex.com"."""
    if not url:
        return True, "no website"
    host = hostname(url)
    for d in WEAK_DOMAINS:
        if host == d or host.endswith("." + d):
            return True, d
    return False, ""


# Courtesy controls shared by every homepage fetch: honour robots.txt and never
# hit the same host faster than once per HOST_INTERVAL_S (enrichment visits many
# distinct hosts in parallel, so this costs nothing in practice).
HOST_INTERVAL_S = float(os.environ.get("LEADGEN_HOST_INTERVAL", "1.0"))
_LIMITER = RateLimiter(HOST_INTERVAL_S)


MAX_REDIRECTS = 5


def polite_get(url: str, timeout: int = AUDIT_TIMEOUT) -> requests.Response | None:
    """GET with the project UA, robots.txt respected and per-host pacing.

    Redirects are followed by hand so EVERY hop is checked: only public web
    addresses are fetched (BlockedURL otherwise) and robots.txt is consulted for
    each host. Returns None when robots.txt forbids a hop; transport errors
    propagate to the caller.
    """
    from . import robots  # local import: robots imports from this module

    current = url
    for _ in range(MAX_REDIRECTS + 1):
        if not is_public_url(current):
            raise BlockedURL(current)
        if not robots.allowed(current):
            return None
        _LIMITER.wait(hostname(current))
        r = requests.get(
            current, headers={"User-Agent": user_agent()}, timeout=timeout, allow_redirects=False
        )
        location = (
            getattr(r, "headers", {}).get("Location") if getattr(r, "is_redirect", False) else None
        )
        if not location:
            return r
        current = urljoin(current, location)
    raise requests.TooManyRedirects(f"more than {MAX_REDIRECTS} redirects: {url}")


def fetch(url: str, timeout: int = AUDIT_TIMEOUT) -> requests.Response | None:
    """GET a URL politely; return the Response or None on any failure."""
    if not url:
        return None
    if not url.startswith("http"):
        url = "http://" + url
    try:
        return polite_get(url, timeout=timeout)
    except Exception:
        return None


DIY_BUILDERS = ("Wix", "Weebly", "GoDaddy Sites", "Site123", "Jimdo")


def _blank_audit() -> dict:
    return {
        "reachable": False,
        "https": False,
        "load_ms": None,
        "mobile_viewport": False,
        "builder": "",
        "title": "",
        "size_kb": None,
        "html": "",
        "final_url": "",
        "audit_notes": [],
    }


def audit_from_html(
    html: str, final_url: str, *, reachable: bool = True, load_ms: int | None = None
) -> dict:
    """Compute quality signals from already-fetched HTML (no network).

    Shared by audit_website() and by demo/offline mode, so a fixture page scores
    exactly the way a live fetch would. final_url decides HTTPS (after redirects).
    """
    out = _blank_audit()
    out["reachable"] = reachable
    out["https"] = (final_url or "").startswith("https://")
    out["load_ms"] = load_ms
    out["html"] = html or ""
    out["final_url"] = final_url or ""
    out["size_kb"] = round(len((html or "").encode("utf-8", "replace")) / 1024, 1)
    low = (html or "")[:50000].lower()
    if 'name="viewport"' in low:
        out["mobile_viewport"] = True
    tm = re.search(r"<title>([^<]+)</title>", html or "", re.IGNORECASE)
    if tm:
        out["title"] = tm.group(1).strip()[:100]
    for sig, b in [
        ("wix.com", "Wix"),
        ("squarespace", "Squarespace"),
        ("weebly", "Weebly"),
        ("godaddy", "GoDaddy Sites"),
        ("wordpress", "WordPress"),
        ("shopify", "Shopify"),
        ("webflow", "Webflow"),
        ("duda", "Duda"),
        ("site123", "Site123"),
        ("jimdo", "Jimdo"),
    ]:
        if sig in low:
            out["builder"] = b
            break
    if load_ms and load_ms > 4000:
        out["audit_notes"].append(f"Slow load ({load_ms}ms)")
    if not out["mobile_viewport"]:
        out["audit_notes"].append("No mobile viewport")
    if not out["https"]:
        out["audit_notes"].append("No HTTPS")
    if out["builder"] in DIY_BUILDERS:
        out["audit_notes"].append(f"DIY-builder ({out['builder']})")
    return out


def audit_website(url: str) -> dict:
    """Fetch a homepage and report basic quality signals (HTTPS/mobile/load/builder)."""
    out = _blank_audit()
    if not url:
        return out
    if not url.startswith("http"):
        url = "http://" + url
    out["https"] = url.startswith("https://")
    try:
        t0 = time.time()
        r = polite_get(url, timeout=AUDIT_TIMEOUT)
        if r is None:
            out["audit_notes"].append("Skipped: robots.txt disallows")
            return out
        ms = int((time.time() - t0) * 1000)
        return audit_from_html(r.text, r.url, reachable=r.status_code < 400, load_ms=ms)
    except BlockedURL:
        out["audit_notes"].append("Skipped: not a public web address")
    except requests.exceptions.SSLError:
        out["audit_notes"].append("SSL / broken cert")
    except requests.exceptions.Timeout:
        out["audit_notes"].append(f"Timeout (>{AUDIT_TIMEOUT}s)")
    except Exception as e:
        out["audit_notes"].append(f"Unreachable: {type(e).__name__}")
    return out
