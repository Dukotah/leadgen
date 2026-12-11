"""
Vertical: businesses whose email can be spoofed (no SPF / no DMARC).

Email authentication is published in public DNS, so this is a defect anyone can
check from outside and prove to the owner in one sentence. A domain with no SPF
record or no enforcing DMARC policy lets anyone send mail that appears to come
from the business, the mechanism behind invoice-redirect fraud. Publishing the
records is a small, visible piece of IT work: an honest opener for IT, security
and managed-services outreach.

The pipeline reads the posture during enrichment (leadgen.mail_security); this
vertical only scores it. Businesses with no website domain of their own have no
From line to protect, so they are dropped.
"""

from __future__ import annotations

from .. import Vertical, register
from ..mail_security import SEVERITY
from ._common import BROAD_OSM_TAGS, audit_enrich

_POINTS = {"no_spf": 60, "dmarc_missing": 45, "dmarc_none": 40, "spf_soft": 20}
_WHY = {
    "no_spf": "NO SPF: anyone can send mail as this domain",
    "dmarc_missing": "no DMARC: spoofed mail is never rejected",
    "dmarc_none": "DMARC p=none: monitoring only, blocks nothing",
    "spf_soft": "SPF softfail (~all): spoofed mail is tagged, not rejected",
}


def _score(rec: dict) -> tuple[int, str, str]:
    finding = rec.get("mail_finding") or ""
    points = _POINTS.get(finding, 0)
    reasons = []
    if finding in _WHY:
        reasons.append(_WHY[finding])
        tier = "A" if SEVERITY.get(finding, 0) >= 2 else "B"
        rec["confidence"] = "undeniable" if SEVERITY.get(finding, 0) >= 2 else "provisional"
    else:
        tier = "C"
        rec["confidence"] = "none"
        reasons.append("SPF and DMARC in place" if finding == "ok" else "no own domain to check")
    rec["needs_render"] = "no"
    if rec.get("email"):
        points += 4
        reasons.append("email listed")
    return points, tier, "; ".join(reasons)


def _qualify(rec: dict, *, strict: bool = False) -> tuple[bool, str]:
    finding = rec.get("mail_finding") or ""
    if SEVERITY.get(finding, 0) >= 2:
        return True, _WHY[finding]
    if finding == "spf_soft":
        return (False, "softfail only (strict mode)") if strict else (True, _WHY[finding])
    return False, "SPF and DMARC in place" if finding == "ok" else "no own domain to check"


def _opener(rec: dict) -> str:
    finding = rec.get("mail_finding") or ""
    if finding == "no_spf":
        return "Your domain publishes no SPF record, so anyone can send email as you. It is a 20-minute fix."
    if finding in ("dmarc_missing", "dmarc_none"):
        return "Your domain has no enforcing DMARC policy, so spoofed invoices from your name get through."
    return "Email authentication is a quick, visible win."


COLUMNS = [
    ("Tier", "tier"),
    ("Score", "score"),
    ("Business", "name"),
    ("Category", "category"),
    ("City", "city"),
    ("Phone", "phone"),
    ("Website", "website"),
    ("mail_finding", "mail_finding"),
    ("mail_detail", "mail_detail"),
    ("Why a lead", "why"),
    ("Pitch", "opener"),
    ("Address", "address"),
    ("Source", "source"),
    ("Source URL", "source_url"),
]

register(
    Vertical(
        key="email_security",
        label="Businesses whose email can be spoofed (no SPF/DMARC)",
        description=(
            "Reads each website domain's SPF and DMARC records from DNS and keeps the "
            "businesses anyone could send mail as: an honest, checkable opener for IT and "
            "security services."
        ),
        overture_categories=[],
        osm_tags=BROAD_OSM_TAGS,
        keep_chains=False,
        score_fn=_score,
        enrich_fn=audit_enrich,
        opener_fn=_opener,
        qualify_fn=_qualify,
        columns=COLUMNS,
    )
)
