"""
Email authentication posture (SPF and DMARC), read from public DNS.

Two TXT lookups per domain, nothing sent, nothing probed on the business's
servers: whether the domain publishes SPF, whether it publishes DMARC, and whether
that DMARC policy actually blocks anything. A domain missing them is a real,
current, checkable exposure (anyone can send mail that appears to come from the
business, the mechanism behind invoice-redirect fraud), which makes it an honest
opener for IT and security services and a legitimate first job.

Findings, worst first:
    no_spf         no SPF record: anyone can spoof this domain
    dmarc_missing  SPF but no DMARC: receivers are never told to reject spoofs
    dmarc_none     DMARC with p=none: monitoring only, blocks nothing
    spf_soft       SPF ends ~all: spoofed mail is tagged, not rejected
    ok             SPF and an enforcing DMARC policy are both in place

The check is on the WEBSITE's domain (the From line a customer trusts), not a
gmail mailbox the business happens to use.
"""

from __future__ import annotations

import threading
from typing import Any

from .email_rules import site_domain

_FALLBACKS: tuple[list[str] | None, ...] = (None, ["8.8.8.8", "8.8.4.4"], ["1.1.1.1", "1.0.0.1"])
_cache: dict[str, dict[str, str]] = {}
_lock = threading.Lock()

FINDINGS = ("no_spf", "dmarc_missing", "dmarc_none", "spf_soft", "ok")
SEVERITY = {"no_spf": 3, "dmarc_missing": 2, "dmarc_none": 2, "spf_soft": 1, "ok": 0, "": 0}
DETAIL = {
    "no_spf": "no SPF record is published, so anyone on the internet can send email that "
    "looks like it came from this domain",
    "dmarc_missing": "SPF is published but there is no DMARC record, so nothing tells receiving "
    "servers to reject mail that fails the check",
    "dmarc_none": "DMARC is set to p=none, which monitors spoofing but does not stop any of it",
    "spf_soft": "SPF ends in ~all (softfail), so spoofed mail gets tagged rather than rejected",
    "ok": "SPF and an enforcing DMARC policy are both in place",
}


def _txt(name: str, timeout: float = 5.0) -> list[str]:
    """All TXT strings published at `name`, one joined string per record; [] if
    none, unresolvable, or dnspython is missing. Retries public resolvers on a
    timeout (consumer resolvers rate-limit bursts)."""
    try:
        import dns.exception as _exc
        import dns.resolver as _res
    except Exception:  # pragma: no cover
        return []
    for ns in _FALLBACKS:
        try:
            r: Any = _res.Resolver()
            if ns:
                r.nameservers = list(ns)
            r.lifetime = r.timeout = timeout
            out = []
            for rec in r.resolve(name, "TXT"):
                parts = [
                    p.decode("utf-8", "replace") if isinstance(p, bytes) else str(p)
                    for p in rec.strings
                ]
                out.append("".join(parts))
            return out
        except (_res.NXDOMAIN, _res.NoAnswer):
            return []
        except (_exc.Timeout, _res.NoNameservers, OSError):
            continue
        except Exception:
            return []
    return []


def classify(spf: str, dmarc: str) -> str:
    policy = ""
    for chunk in (dmarc or "").split(";"):
        chunk = chunk.strip().lower()
        if chunk.startswith("p="):
            policy = chunk[2:].strip()
    if not spf:
        return "no_spf"
    if not dmarc:
        return "dmarc_missing"
    if policy in ("none", ""):
        return "dmarc_none"
    if spf.strip().lower().endswith("~all"):
        return "spf_soft"
    return "ok"


def check_domain(domain: str) -> dict[str, str]:
    """SPF/DMARC posture for one domain: {mail_finding, mail_detail, spf, dmarc}.
    Cached per process. Blank finding when there is no domain."""
    domain = (domain or "").strip().lower().rstrip(".")
    if not domain:
        return {"mail_finding": "", "mail_detail": "", "spf": "", "dmarc": ""}
    with _lock:
        if domain in _cache:
            return dict(_cache[domain])
    spf = next((t for t in _txt(domain) if t.lower().startswith("v=spf1")), "")
    dmarc = next((t for t in _txt("_dmarc." + domain) if t.lower().startswith("v=dmarc1")), "")
    finding = classify(spf, dmarc)
    out = {
        "mail_finding": finding,
        "mail_detail": DETAIL[finding],
        "spf": spf[:180],
        "dmarc": dmarc[:180],
    }
    with _lock:
        _cache[domain] = out
    return dict(out)


def domain_for_lead(rec: dict) -> str:
    """The domain whose posture matters: the website's; else the email's when it is
    not a personal mailbox provider; else ''."""
    from .email_rules import FREEMAIL, email_domain

    site = site_domain(rec.get("website") or "")
    if site:
        return site
    dom = email_domain(rec.get("email") or "")
    return "" if not dom or dom in FREEMAIL else dom


def check_lead(rec: dict) -> dict[str, str]:
    return check_domain(domain_for_lead(rec))


def clear_cache() -> None:
    with _lock:
        _cache.clear()
