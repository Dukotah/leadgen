"""
Offline decency rules every outbound email address must pass BEFORE any network
verification. Pure string logic; safe to import anywhere; never raises.

  * BLOCKED_TLDS — never cold-email government / education / military addresses,
    whatever the source sheet says.
  * The wrong-organization rule — the address must belong to the business the
    lead is about: its own site's registered domain, or a personal mailbox
    provider (a plumber on gmail is normal). A third party's corporate domain
    (the web designer, the directory, the franchisor) is a harvested address
    that would reach a stranger.

Deliverability (MX / SMTP) lives in ``leadgen.deliverability``; this module is
the cheap gate that runs first.
"""

from __future__ import annotations

import re

# Personal mailbox providers: exempt from the wrong-organization rule.
FREEMAIL = frozenset(
    {
        "gmail.com",
        "googlemail.com",
        "yahoo.com",
        "ymail.com",
        "hotmail.com",
        "outlook.com",
        "live.com",
        "msn.com",
        "aol.com",
        "icloud.com",
        "me.com",
        "mac.com",
        "att.net",
        "comcast.net",
        "sbcglobal.net",
        "pacbell.net",
        "protonmail.com",
        "proton.me",
        "earthlink.net",
        "sonic.net",
        "gmx.com",
        "gmx.net",
        "mail.com",
        "verizon.net",
        "bellsouth.net",
    }
)

# Never cold-email these no matter what the sheet says.
BLOCKED_TLDS = (".gov", ".edu", ".mil")


def reg_domain(host: str) -> str:
    """Registered-ish domain: the last two labels. Good enough for .com/.net; errs
    toward NOT matching on multi-part public suffixes, which errs toward
    rejecting — the safe direction for a cold-outreach gate."""
    parts = [p for p in (host or "").lower().strip().split(".") if p]
    return ".".join(parts[-2:]) if len(parts) >= 2 else (host or "").lower()


def site_domain(url: str) -> str:
    """Registered domain of a website URL ('' when unparseable)."""
    m = re.match(r"^(?:https?://)?(?:www\.)?([^/:?#]+)", (url or "").strip(), re.I)
    return reg_domain(m.group(1)) if m else ""


def email_domain(email: str) -> str:
    return (email or "").rsplit("@", 1)[-1].strip().lower()


def is_blocked_tld(email: str) -> bool:
    return email_domain(email).endswith(BLOCKED_TLDS)


def belongs_to_business(email: str, website: str) -> bool:
    """The wrong-organization rule. True when the address plausibly belongs to
    the business: a personal mailbox, the business's own site domain, or any
    domain when the business has no website to compare against (deliverability
    is the gate for those)."""
    dom = email_domain(email)
    if not dom:
        return False
    if dom in FREEMAIL:
        return True
    site = site_domain(website)
    if not site:
        return True
    return reg_domain(dom) == site


def reject_reason(email: str, website: str = "") -> str:
    """'' when the address passes every offline rule, else a short reason."""
    if not (email or "").strip():
        return "no email"
    if is_blocked_tld(email):
        return "blocked TLD (.gov/.edu/.mil)"
    if not belongs_to_business(email, website):
        return f"wrong organization ({email_domain(email)} is not {site_domain(website)})"
    return ""
