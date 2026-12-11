"""
Free evidence that an email address is alive: the business publishes it itself.

A DNS MX lookup proves a domain accepts mail, never that a mailbox exists. The
strongest evidence available without a paid verifier or an SMTP probe is that
the business's own live website shows the exact address today: the business
maintains that page, and a dead mailbox is exactly what gets removed from it.

``assess()`` reads pages the pipeline has already fetched (the homepage from the
audit, plus any contact pages from leadgen.contacts) and returns one of:

    published         the exact address appears on the business's own site
    domain_published  the site shows a different mailbox on the same domain
    consumer          a personal mailbox provider; publication is rare and optional
    not_published     the site is alive but shows no such address
    site_dead         the site is unreachable or parked
    no_site           nothing to check against

The email gate turns `published` into a deliverable verdict and `site_dead` on an
own-domain address into a risky one; the evidence itself is exported as
`email_evidence` so a person can see why.
"""

from __future__ import annotations

import re

from .contacts import PARKED_RE
from .email_rules import FREEMAIL, email_domain, reg_domain, site_domain
from .signals import find_emails

PUBLISHED = "published"
DOMAIN_PUBLISHED = "domain_published"
CONSUMER = "consumer"
NOT_PUBLISHED = "not_published"
SITE_DEAD = "site_dead"
NO_SITE = "no_site"


def _obfuscated_forms(email: str) -> list[re.Pattern[str]]:
    """Patterns for the ways sites hide an address from harvesters: "name [at]
    domain", "name(at)domain.com", "name AT domain DOT com"."""
    local, _, dom = email.partition("@")
    loc, dom_re = re.escape(local), re.escape(dom)
    d_dot = re.escape(dom).replace(r"\.", r"\s*(?:\.|\[dot\]|\(dot\)|\sdot\s)\s*")
    at = r"\s*(?:@|\[at\]|\(at\)|\sat\s|&#64;|&commat;)\s*"
    return [re.compile(loc + at + dom_re, re.I), re.compile(loc + at + d_dot, re.I)]


def address_on_pages(email: str, pages: dict[str, str]) -> str:
    """The url of the first page that shows `email` (plain or lightly obfuscated), or ''."""
    email = (email or "").strip().lower()
    if not email or "@" not in email:
        return ""
    pats = _obfuscated_forms(email)
    for url, html in (pages or {}).items():
        text = html or ""
        if email in text.lower() or any(p.search(text) for p in pats):
            return url
    return ""


def assess(
    email: str, website: str, pages: dict[str, str], *, reachable: bool | None
) -> tuple[str, str]:
    """(evidence, detail) for one lead. `pages` are url -> html already fetched;
    `reachable` is the audit's verdict on the homepage (None = never fetched)."""
    email = (email or "").strip().lower()
    if not email:
        return "", ""
    dom = email_domain(email)
    if dom in FREEMAIL:
        return CONSUMER, "personal mailbox provider; publication is optional"
    site = site_domain(website)
    if not site:
        return NO_SITE, "no website to check against"
    if reachable is False:
        return SITE_DEAD, "the business's site is unreachable or parked"
    alive_pages = {u: h for u, h in (pages or {}).items() if h and not PARKED_RE.search(h[:20000])}
    if not alive_pages:
        return (
            (SITE_DEAD, "the business's site is parked")
            if pages
            else (NOT_PUBLISHED, "no page content to check")
        )
    where = address_on_pages(email, alive_pages)
    if where:
        return PUBLISHED, f"published on {where}"
    for html in alive_pages.values():
        for other in find_emails(html):
            if reg_domain(email_domain(other)) == reg_domain(dom) and other.lower() != email:
                return DOMAIN_PUBLISHED, f"site publishes {other.lower()}, not this address"
    return NOT_PUBLISHED, "site is live but does not show this address"
