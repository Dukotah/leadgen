"""
owner extractor — find the business's decision-maker (owner/manager) from the
already-fetched homepage HTML and write it to the lead record.

This is a thin adapter: the real work lives in the tested
``leadgen.enrich.find_decision_maker(pages, titles)`` helper. We feed it the
homepage HTML the audit step already fetched (ctx.html) as a one-entry
``{url: html}`` "pages" map and a seniority-ordered title vocabulary, then map
its ``(name, title)`` result onto the contract keys:

    owner_name  -> CSV "owner_name"   (bridge alias: owner/owner_name)
    owner_title -> CSV "Owner Title"

No network, no new deps, no shared-file edits — read ctx.html only.
"""

from __future__ import annotations

from ..enrich import find_decision_maker

NAME = "owner"

# Seniority order (most senior first). find_decision_maker treats this list as a
# ranking, so when several titled people appear on the page the most senior one
# wins. Longer/compound titles are matched first inside the helper, so
# "broker/owner" won't be shadowed by "owner". Lowercase-insensitive matching.
_TITLES = [
    "Founder & CEO",
    "Owner & Operator",
    "Co-Founder",
    "Founder",
    "CEO",
    "President",
    "Principal",
    "Managing Partner",
    "Partner",
    "Managing Director",
    "Proprietor",
    "Broker/Owner",
    "Owner/Operator",
    "Owner",
    "General Manager",
    "Managing Member",
    "Director",
    "Office Manager",
    "Manager",
]


def extract(rec: dict, ctx) -> dict:
    """Return {"owner_name", "owner_title"} when a decision-maker is found in
    ctx.html, else {} (never clobbers existing values with blanks)."""
    html = getattr(ctx, "html", None)
    if not html:
        return {}

    # Don't redo work if both fields are already populated upstream.
    if rec.get("owner_name") and rec.get("owner_title"):
        return {}

    try:
        url = getattr(ctx, "url", "") or "http://x.invalid/"
        name, title = find_decision_maker({url: html}, _TITLES)
    except Exception:
        # Soft-fail: a parsing hiccup must not break this or other extractors.
        return {}

    if not name:
        return {}

    out: dict = {"owner_name": name}
    if title:
        out["owner_title"] = title
    return out
