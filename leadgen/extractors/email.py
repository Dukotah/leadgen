"""
Email extractor (P14) — mine a contact email for a lead.

Two passes:

  1. HOMEPAGE (free, default). Reuse signals.find_emails() over the homepage HTML
     the audit step already stashed on ctx.html — ZERO new network calls. This is
     the only pass that runs unless the deep pass is explicitly enabled, so the
     extractor stays pure/offline for tests and every other caller.

  2. CONTACT-PAGE CRAWL (opt-in, network). Most local businesses publish their
     address on a /contact or /about page, NOT the homepage — that is the single
     biggest reason the pipeline drops ~70% of businesses as "no email". When
     LEADGEN_EMAIL_CONTACT_CRAWL is set AND the homepage yielded nothing, fetch a
     few likely contact/about paths (early-exit on the first real hit) and mine
     those too. Gated by env so it never fires in the default/offline path.
     LEADGEN_EMAIL_CRAWL_CAP bounds how many businesses get the extra fetches in
     one run (a runtime safety valve; default 800).

It only fills a MISSING email — a lead that already carries one (from the source
or an upstream step) is left untouched. find_emails() returns addresses best-first
(info@/hello@/contact@ preferred) and filters junk (logo@2x.png, sentry/example/
wix-system addresses); we take its first survivor whose domain isn't an obvious
site-builder/agency host (that address is the builder's, not the business's).

Never raises to the caller (parsing/network are wrapped), matching the soft-error
dispatch: returns {} when nothing usable is found.
"""

from __future__ import annotations

import os
from urllib.parse import urljoin

from ..audit import fetch
from ..signals import find_emails

NAME = "email"

# Developer/agency/host domains: an address on one of these is almost always the
# site builder's, not the business's. Conservative + easy — only obvious ones.
_AGENCY_DOMAINS = (
    "wix.com",
    "wixpress.com",
    "squarespace.com",
    "weebly.com",
    "godaddy.com",
    "wordpress.com",
    "shopify.com",
    "duda.co",
    "dudamobile.com",
    "webflow.com",
    "sentry.io",
)

# Paths most likely to carry a public contact address, cheapest/likeliest first.
# The crawl early-exits on the first real hit, so a site with /contact costs one
# extra fetch; only an emailless site pays for the full (small) list.
_CONTACT_PATHS = ("contact", "contact-us", "contact.html", "about", "about-us")

# Module-level budget for the deep pass — a soft cap so a huge market can't blow
# the run's time budget on secondary fetches. Reset when the module is reloaded.
_deep_crawls = 0


def _is_agency_domain(email: str) -> bool:
    domain = email.lower().partition("@")[2]
    return any(domain == d or domain.endswith("." + d) for d in _AGENCY_DOMAINS)


def _first_business_email(html: str) -> str | None:
    """First real, non-agency contact email in `html`, or None."""
    try:
        candidates = find_emails(html)
    except Exception:
        return None
    for email in candidates:
        if not _is_agency_domain(email):
            return email
    return None


def _deep_enabled() -> bool:
    return str(os.environ.get("LEADGEN_EMAIL_CONTACT_CRAWL", "")).strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )


def _crawl_budget() -> int:
    try:
        return int(os.environ.get("LEADGEN_EMAIL_CRAWL_CAP", "800") or 800)
    except ValueError:
        return 800


def _crawl_contacts(url: str) -> str | None:
    """Fetch a few contact/about pages and return the first business email found.
    Early-exits on the first hit. Never raises. Homepage is NOT re-fetched (we
    already mined it), so this only pays for the extra pages."""
    base = url if url.startswith("http") else "http://" + url
    for path in _CONTACT_PATHS:
        try:
            r = fetch(urljoin(base, path))
        except Exception:
            continue
        if r is None or getattr(r, "status_code", 600) >= 400:
            continue
        text = getattr(r, "text", "") or ""
        if len(text) < 200:
            continue
        hit = _first_business_email(text)
        if hit:
            return hit
    return None


def extract(rec: dict, ctx) -> dict:
    global _deep_crawls
    # Only fill a MISSING email — never clobber one an upstream source supplied.
    if isinstance(rec, dict) and str(rec.get("email") or "").strip():
        return {}

    # 1) Homepage (free — already fetched by the audit step).
    html = getattr(ctx, "html", None)
    if html:
        hit = _first_business_email(html)
        if hit:
            return {"email": hit}

    # 2) Opt-in deep pass: crawl contact/about pages. Off by default so the
    #    homepage-only, network-free contract holds for tests + other callers.
    if not _deep_enabled():
        return {}
    url = (getattr(ctx, "url", "") or "").strip()
    if not url:
        return {}
    if _deep_crawls >= _crawl_budget():
        return {}
    _deep_crawls += 1
    hit = _crawl_contacts(url)
    return {"email": hit} if hit else {}
