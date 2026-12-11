"""
Look harder for a person and an address: the contact and staff pages.

The homepage extractors find an owner or an email when the homepage lists one. A
dentist, a law office or a contractor usually puts "Jane Ruiz, Office Manager" and
info@ on /contact, /about or /team instead. This module fetches a few of those
pages for one business (politely: robots.txt, pacing, public addresses only, our
own User-Agent, at most MAX_PAGES per site) and runs the same tested extractors
over them.

A missing contact is a fine outcome; a wrong one is not. Nothing here invents
anything: a name must sit next to a title, an address must appear on the
business's own pages, and pages off the business's host are never followed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlsplit

from .audit import fetch, hostname
from .enrich import find_decision_maker
from .signals import find_emails

MAX_PAGES = 4  # per business, beyond the homepage already fetched

# Where small businesses put people and addresses, most common first.
CANDIDATE_PATHS = (
    "contact",
    "contact-us",
    "about",
    "about-us",
    "team",
    "our-team",
    "staff",
    "meet-the-team",
    "leadership",
    "contact.html",
    "about.html",
)

# Titles that mark a decision-maker, most senior first (find_decision_maker treats
# the order as seniority).
TITLES = [
    "owner",
    "co-owner",
    "founder",
    "co-founder",
    "ceo",
    "president",
    "principal",
    "managing partner",
    "partner",
    "director",
    "practice manager",
    "office manager",
    "general manager",
    "manager",
    "broker",
]

# Links on the homepage that look like a contact or staff page.
_LINK_RE = re.compile(r"""<a\b[^>]*href=["']([^"'#]+)["'][^>]*>(.*?)</a>""", re.I | re.S)
_CONTACTISH = re.compile(
    r"contact|about|team|staff|people|our-story|leadership|reach|connect", re.I
)

# Alive at the HTTP level, dead as a business.
PARKED_RE = re.compile(
    r"domain (?:is )?(?:parked|for sale)|buy this domain|parked free|sedoparking|"
    r"this domain may be for sale|account suspended|coming soon.{0,40}(?:godaddy|wix|squarespace)",
    re.I,
)


@dataclass
class ContactResult:
    pages: dict[str, str] = field(default_factory=dict)  # url -> html (fetched here)
    emails: list[str] = field(default_factory=list)  # best first, lowercase, deduped
    email_source: str = ""  # url the first email was seen on
    owner_name: str = ""
    owner_title: str = ""
    owner_source: str = ""

    def as_fields(self) -> dict[str, str]:
        """Flat record fields, blank where nothing was found."""
        out: dict[str, str] = {}
        if self.emails:
            out["email_source_url"] = self.email_source
        if self.owner_name:
            out["owner_name"] = self.owner_name
            out["owner_title"] = self.owner_title
            out["owner_source_url"] = self.owner_source
        return out


def _base(url: str) -> str:
    u = url if "://" in url else "http://" + url
    p = urlsplit(u)
    return f"{p.scheme}://{p.netloc}/"


def candidate_urls(website: str, homepage_html: str = "") -> list[str]:
    """The pages worth fetching after the homepage: contact-ish links the homepage
    itself advertises (same host only), then the standard paths. Deduped, capped."""
    base = _base(website)
    host = hostname(base)
    urls: list[str] = []
    seen: set[str] = set()

    def add(u: str) -> None:
        u = u.split("#", 1)[0]
        if (
            u
            and u not in seen
            and hostname(u) == host
            and not u.lower().startswith(("mailto:", "tel:"))
        ):
            seen.add(u)
            urls.append(u)

    for href, text in _LINK_RE.findall(homepage_html or ""):
        if href.lower().startswith(("mailto:", "tel:", "javascript:")):
            continue
        label = re.sub(r"<[^>]+>", " ", text)
        if _CONTACTISH.search(href) or _CONTACTISH.search(label):
            add(urljoin(base, href))
    for path in CANDIDATE_PATHS:
        add(urljoin(base, path))
    return urls[:MAX_PAGES]


def _own_domain(email: str, website: str) -> bool:
    from .email_rules import belongs_to_business

    return belongs_to_business(email, website)


def crawl(
    website: str, homepage_html: str = "", *, fetcher=fetch, max_pages: int = MAX_PAGES
) -> ContactResult:
    """Fetch up to `max_pages` contact/staff pages of one business and extract an
    email and a decision-maker. `fetcher(url)` must return a requests-like
    response (status_code, text, url) or None; the default is the polite fetch."""
    result = ContactResult()
    if not website:
        return result
    for url in candidate_urls(website, homepage_html)[:max_pages]:
        r = fetcher(url)
        if r is None or getattr(r, "status_code", 999) >= 400:
            continue
        html = getattr(r, "text", "") or ""
        if len(html) < 120 or PARKED_RE.search(html[:20000]):
            continue
        final = getattr(r, "url", url) or url
        if hostname(final) != hostname(website) and hostname(final).replace("www.", "") != hostname(
            website
        ).replace("www.", ""):
            continue  # redirected off their site
        result.pages[final] = html

    pages = dict(result.pages)
    if homepage_html:
        pages = {_base(website): homepage_html, **pages}

    # Emails: the business's own addresses first; a gmail is fine; never a third party.
    seen: set[str] = set()
    for url, html in result.pages.items():
        for e in find_emails(html):
            e = e.lower()
            if e in seen or not _own_domain(e, website):
                continue
            seen.add(e)
            result.emails.append(e)
            if not result.email_source:
                result.email_source = url
    name, title = find_decision_maker(pages, TITLES)
    if name:
        result.owner_name, result.owner_title = name, title
        for url, html in result.pages.items():
            if name in re.sub(r"<[^>]+>", " ", html):
                result.owner_source = url
                break
        else:
            result.owner_source = _base(website)
    return result
