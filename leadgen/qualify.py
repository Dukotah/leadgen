"""
Qualification gate — decide, per lead, whether a business is *really* in need of
web work *before* we spend effort enriching it further and building a demo.

The wide-net scrapers surface far more businesses than are worth pursuing. The
old scoring promoted a lead to "bad" on brittle HTML guesses (a missing viewport
string, one slow fetch, the word "wix" in the markup), so polished sites kept
landing in the pipeline. This module narrows that to leads whose problem is
*undeniable* — the easy sell — and holds everything merely *suspect* for a real
browser render before trusting it.

Three confidence levels, by how undeniable the web problem is:

  "undeniable"  A real, owner-visible defect provable from a cheap HTTP fetch
                alone: no website, a social/directory-only presence, a dead or
                unreachable site, a broken SSL cert, or HTTP-only (Chrome shows
                "Not secure"). These QUALIFY now — nothing to argue with.

  "provisional" A *suspected* problem from brittle HTML signals (no viewport meta,
                a single slow fetch, an old footer year, a DIY builder). These
                misfire often, so on their own they DO NOT qualify yet — they are
                held pending a real browser render (Phase 2) and flagged
                needs_render. Until the render exists they are kept-but-flagged in
                "balanced" mode, or dropped in "strict" mode.

  "none"        A reachable HTTPS site with no cheap red flag — "no obvious issues".
                Not worth our time against a wide net; the gate drops it.

The Phase-2 render verdict plugs in at render_confirms(): once a lead carries a
rec["render"] dict (from the Windows-Chrome headless check), a provisional lead
becomes confirmed-bad (qualifies) or cleared (dropped). Nothing here touches the
network; assess() reads only fields the audit already populated.

CURRENT_YEAR is fixed (matching verticals/outdated_site) so staleness — and thus
tests — stay deterministic; bump it yearly alongside that vertical.
"""

from __future__ import annotations

from .audit import DIY_BUILDERS, is_weak_url

# Confidence levels.
UNDENIABLE = "undeniable"
PROVISIONAL = "provisional"
NONE = "none"

# Tunables (kept here so a vertical/config can override without touching logic).
SLOW_MS = 4000  # a single homepage fetch slower than this is "maybe slow"
CURRENT_YEAR = 2026
STALE_BEFORE = CURRENT_YEAR - 3  # a footer copyright year <= this reads as "stale"

# Point weights — used only to *rank* leads within a tier, never to decide the
# tier (the confidence level decides that). Undeniable problems outrank suspects.
_UNDENIABLE_POINTS = {
    "no_website": 60,
    "social_only": 45,
    "unreachable": 50,
    "ssl_broken": 50,
    "no_https": 40,
}
_PROVISIONAL_POINTS = {
    "not_mobile_friendly": 14,
    "slow_load": 10,
    "diy_builder": 12,
    "stale_site": 16,
}


def _mk(level: str, reasons: list[tuple[str, str]], *, needs_render: bool = False) -> dict:
    """Pack an assessment: level, human reasons, machine codes, ranking points.

    `reasons` is a list of (human_reason, tag_code). Points are looked up from the
    per-level weight tables so the score never drifts from the reason that earned it.
    """
    table = _UNDENIABLE_POINTS if level == UNDENIABLE else _PROVISIONAL_POINTS
    points = sum(table.get(code, 0) for _, code in reasons)
    return {
        "level": level,
        "reasons": [r for r, _ in reasons],
        "codes": [c for _, c in reasons],
        "points": points,
        "needs_render": needs_render,
    }


def assess(rec: dict) -> dict:
    """Classify one lead's web problem from the cheap audit the pipeline already ran.

    Returns {level, reasons, codes, points, needs_render}. Pure; network-free;
    never raises. This is the single source of truth — both the vertical's score_fn
    and the gate read it, so a lead's tier and its qualify verdict can never disagree.
    """
    if not isinstance(rec, dict):
        return _mk(NONE, [("no record", "no_issues")])

    site = (rec.get("website") or "").strip()
    if not site:
        return _mk(UNDENIABLE, [("NO WEBSITE", "no_website")])

    weak, why = is_weak_url(site)
    if weak:
        return _mk(UNDENIABLE, [(f"social/directory only ({why})", "social_only")])

    audit = rec.get("audit") or {}
    if not audit:
        # A real domain we never fetched — we can't judge it, so treat as suspect
        # (held for a render) rather than waved through as fine.
        return _mk(PROVISIONAL, [("site not yet audited", "not_audited")], needs_render=True)

    if not audit.get("reachable"):
        notes = " ".join(audit.get("audit_notes") or []).lower()
        if "ssl" in notes or "cert" in notes:
            return _mk(UNDENIABLE, [("broken SSL / cert", "ssl_broken")])
        return _mk(UNDENIABLE, [("site unreachable / dead", "unreachable")])

    if not audit.get("https"):
        return _mk(UNDENIABLE, [("no HTTPS (Chrome 'Not secure')", "no_https")])

    # Reachable HTTPS site — only soft, render-checkable signals remain. We word
    # these as "maybe …" so nobody mistakes a guess for a proven defect.
    soft: list[tuple[str, str]] = []
    if not audit.get("mobile_viewport"):
        soft.append(("maybe not mobile-friendly", "not_mobile_friendly"))
    if (audit.get("load_ms") or 0) > SLOW_MS:
        soft.append((f"maybe slow ({audit.get('load_ms')}ms)", "slow_load"))
    if (audit.get("builder") or "") in DIY_BUILDERS:
        soft.append((f"DIY builder ({audit.get('builder')})", "diy_builder"))
    year = _copyright_year(audit.get("html") or "")
    if year is not None and year <= STALE_BEFORE:
        soft.append((f"maybe stale footer ({year})", "stale_site"))

    if soft:
        return _mk(PROVISIONAL, soft, needs_render=True)
    return _mk(NONE, [("reachable HTTPS site, no obvious issues", "no_issues")])


def _copyright_year(html: str):
    """Footer copyright year via signals.copyright_year, imported lazily so qualify
    stays importable even if signals' deps shift. Returns None on any failure."""
    if not html:
        return None
    try:
        from . import signals

        return signals.copyright_year(html)
    except Exception:  # pragma: no cover - defensive
        return None


def render_confirms(rec: dict):
    """Phase-2 seam. Read rec["render"] (the Windows-Chrome headless verdict) and
    return True (render proves the site is bad), False (render clears it), or None
    (no render run yet).

    The Phase-2 check is expected to populate rec["render"] with, at minimum:
        {"mobile_ok": bool, "load_ms": int, "looks_dated": bool}
    Until that exists this returns None and provisional leads stay unconfirmed.
    """
    if not isinstance(rec, dict):
        return None
    r = rec.get("render")
    if not r:
        return None
    bad = (
        r.get("mobile_ok") is False
        or r.get("looks_dated") is True
        or (r.get("load_ms") or 0) > SLOW_MS
    )
    return bool(bad)


def qualifies(rec: dict, *, strict: bool = False) -> tuple[bool, str]:
    """Should this lead clear the gate (get enriched further + a demo)? -> (keep, reason).

    - undeniable  -> keep (the easy sell).
    - none        -> drop ("no obvious issues" — not worth a wide net's time).
    - provisional -> defer to the render verdict if present; otherwise keep-but-
                     flagged in balanced mode, or drop in strict mode.

    strict=True is the aggressive net: only undeniable + render-confirmed survive,
    so unproven suspects are dropped rather than carried as needs-render.
    """
    a = assess(rec)
    reason = "; ".join(a["reasons"])
    level = a["level"]

    if level == UNDENIABLE:
        return True, reason
    if level == NONE:
        return False, reason

    # provisional
    rc = render_confirms(rec)
    if rc is True:
        return True, f"render-confirmed: {reason}"
    if rc is False:
        return False, f"render cleared: {reason}"
    if strict:
        return False, f"unconfirmed (needs render): {reason}"
    return True, f"provisional (needs render): {reason}"


def confidence(rec: dict) -> str:
    """The bare confidence level for a lead — 'undeniable' | 'provisional' | 'none'."""
    return assess(rec)["level"]


def needs_render(rec: dict) -> bool:
    """True if this lead is a suspect whose problem a browser render still has to
    confirm (i.e. provisional and no render verdict yet)."""
    a = assess(rec)
    return bool(a["needs_render"]) and render_confirms(rec) is None
