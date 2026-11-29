"""
Vertical: web-design leads — the shipped worked example.

Target: local businesses with no website, a social-only presence, or a weak/slow
DIY site — i.e. good prospects for a web designer. This is the reference vertical:
read it alongside docs/ADD_A_VERTICAL.md to build your own.

It shows the full pattern: an enrich_fn that audits each site, a score_fn that
turns those signals into a tier, and an opener_fn that drafts a pitch angle. The
enrich_fn is written to also work offline (demo mode) by reading bundled HTML
from ctx, so `--demo` / the GUI "Try a demo" button need no network.
"""

from __future__ import annotations

from .. import Vertical, qualify, register
from ..audit import DIY_BUILDERS
from ._common import BROAD_OSM_TAGS, audit_enrich

CONFIG = {"diy_builders": DIY_BUILDERS}

# Confidence level -> outreach tier. Undeniable problems (no site, social-only,
# dead, no-HTTPS) are the easy sell and rank A. Suspected problems from brittle
# HTML signals are held at B and flagged "needs render" — never trusted as proven
# until a browser render confirms them (see qualify.render_confirms). A clean HTTPS site is C and the
# qualify gate drops it before it reaches the export.
_TIER = {qualify.UNDENIABLE: "A", qualify.PROVISIONAL: "B", qualify.NONE: "C"}


def _score(rec: dict) -> tuple[int, str, str]:
    """Tier + reasons from the shared qualify.assess, so the score and the gate's
    keep/drop verdict are always derived from the same facts and can't disagree."""
    a = qualify.assess(rec)
    score = a["points"]
    reasons = list(a["reasons"])
    tier = _TIER.get(a["level"], "C")
    pending_render = a["needs_render"] and qualify.render_confirms(rec) is None
    if pending_render:
        reasons.append("needs render to confirm")
    if rec.get("phone"):
        score += 4
        reasons.append("phone listed")
    # Surface the confidence level + render-pending flag for the export columns
    # (display only; the keep/drop decision lives in the qualify gate).
    rec["confidence"] = a["level"]
    rec["needs_render"] = "yes" if pending_render else "no"
    return score, tier, "; ".join(reasons)


def _qualify(rec: dict, *, strict: bool = False) -> tuple[bool, str]:
    return qualify.qualifies(rec, strict=strict)


def _opener(rec: dict) -> str:
    site = (rec.get("website") or "").lower()
    if not site:
        return f"No website — pitch a 1-page site ranking for '{rec.get('category', '')} {rec.get('city', '')}'."
    if "facebook" in site or "instagram" in site:
        return "Social-only — pitch a real site that ranks on Google."
    if site.startswith("http://"):
        return "HTTP only — Chrome flags it 'Not secure'. Quick rebuild + SSL."
    return "Has a site — verify quality before pitching."


COLUMNS = [
    ("Tier", "tier"),
    ("Score", "score"),
    ("Confidence", "confidence"),
    ("Needs render", "needs_render"),
    ("Business", "name"),
    ("Category", "category"),
    ("City", "city"),
    ("Phone", "phone"),
    ("Website", "website"),
    ("Why a lead", "why"),
    ("Pitch", "opener"),
    ("Address", "address"),
    ("Source", "source"),
    ("Source URL", "source_url"),
]

register(
    Vertical(
        key="web_design",
        label="Local businesses that need a website",
        description=(
            "Finds local businesses with an undeniable web problem — no "
            "website, a social-only page, a dead/insecure site — plus "
            "render-checkable suspects, and drops clean sites."
        ),
        overture_categories=[],  # all categories; broad by design
        osm_tags=BROAD_OSM_TAGS,
        keep_chains=False,  # chains don't buy from local web designers
        score_fn=_score,
        enrich_fn=audit_enrich,
        opener_fn=_opener,
        qualify_fn=_qualify,
        config=CONFIG,
        columns=COLUMNS,
    )
)
