"""
Socials extractor (P2) — persist the business's own social profiles.

The audit step already mines the homepage; signals.detect_socials() finds the
social handles/URL-tails linked from the page (skipping share/login/widget
links). This extractor just wires that existing detection into the registry so
the handles land on the lead record (and therefore the wide CRM/builder export):

    facebook  instagram  linkedin  twitter  youtube

Reads ONLY ctx.html (no network). Returns {} when nothing is found; never raises
to the caller (risky parsing is wrapped, matching the soft-error dispatch style).
TikTok is detected by detect_socials() too but has no export column in the Phase-A
contract, so it is intentionally not set here.
"""

from __future__ import annotations

from ..signals import detect_socials

NAME = "socials"

# rec keys that have a matching export column in the Phase-A contract.
_KEYS = ("facebook", "instagram", "linkedin", "twitter", "youtube")


def extract(rec: dict, ctx) -> dict:
    html = getattr(ctx, "html", None)
    if not html:
        return {}
    try:
        found = detect_socials(html)
    except Exception:
        # Defensive: detect_socials already tolerates junk, but never let a
        # parsing surprise break this extractor (the dispatch would skip us, but
        # returning {} keeps the lead's other facts intact deterministically).
        return {}
    if not isinstance(found, dict):
        return {}

    out: dict[str, str] = {}
    for key in _KEYS:
        handle = found.get(key)
        if handle:
            out[key] = str(handle).strip()
    return out
