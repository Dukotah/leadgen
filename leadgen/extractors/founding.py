"""
Founding-roster extractor (P8).

Mines two "company maturity" facts out of the already-fetched homepage HTML:

  founded_year  <- the year the business was founded, parsed from the common
                   "Since 1998 / Founded 2015 / Est. 1985 / serving ... since
                   1992 / established in 1985" phrasings that show up in
                   about/hero copy and footers.
  team_size     <- a team-size estimate produced by reusing the existing
                   enrich.estimate_roster() over the homepage (distinct staff
                   profile slugs / license numbers / team-card containers,
                   de-duplicated so image+name links don't double-count).

Pure + offline: reads ctx.html only, never fetches the network, never raises to
the caller (all risky parsing is wrapped). Returns {} when nothing is found so a
blank cell is left rather than clobbering anything.
"""

from __future__ import annotations

import re
from datetime import datetime

from ..enrich import estimate_roster

NAME = "founding"

# The plausible range for a real founding year. Lower bound rules out stray
# 4-digit numbers (addresses, model numbers); upper bound is "this year" so a
# typo'd future year can't slip in.
_MIN_YEAR = 1800


def _max_year() -> int:
    try:
        return datetime.now().year
    except Exception:
        return 2100


# Founding-phrase patterns. Each captures a 4-digit (19xx/20xx) year that is
# explicitly tied to a founding/establishment cue, so a random year elsewhere on
# the page (e.g. a copyright "© 2024" or a blog date) is NOT picked up.
#
#   "Since 1998"                       -> 1998
#   "Founded 2015" / "Founded in 2015" -> 2015
#   "Est. 1985" / "Established 1985"   -> 1985
#   "serving the area since 1992"      -> 1992
#   "in business since 1977"           -> 1977
#   "family owned since 2003"          -> 2003
#   "proudly serving ... since 2010"   -> 2010
_FOUND_CUE = (
    r"(?:founded|established|est\.?|"
    r"(?:proudly\s+)?serving[^.<>\d]{0,60}?since|"
    r"in\s+business\s+since|"
    r"(?:family[\s\-]*owned|locally[\s\-]*owned|operating|open)"
    r"[^.<>\d]{0,40}?since|"
    r"since)"
)
# Optional filler between the cue word and the year: "in", "the year", a colon,
# an em-dash, whitespace — but NOT a sentence boundary or another number.
_FILLER = r"(?:\s*(?:in|the\s+year|on)\b)?[\s:–—\-]*"
_YEAR = r"((?:18|19|20)\d{2})"

_FOUND_RE = re.compile(_FOUND_CUE + _FILLER + _YEAR, re.IGNORECASE)


def _strip_tags(html: str) -> str:
    """Collapse HTML to readable text so a cue and its year aren't split by an
    inline tag (e.g. 'Since <strong>1998</strong>')."""
    text = re.sub(r"<[^>]+>", " ", html)
    return re.sub(r"\s+", " ", text)


def _parse_founded_year(html: str) -> str:
    """Return the founding year as a string, or '' when no founding phrase is
    found. When several founding phrases appear, the EARLIEST plausible year
    wins (the year a business was founded is its oldest such reference)."""
    if not html:
        return ""
    text = _strip_tags(html)
    hi = _max_year()
    best: int | None = None
    for m in _FOUND_RE.finditer(text):
        try:
            yr = int(m.group(1))
        except (TypeError, ValueError):
            continue
        if _MIN_YEAR <= yr <= hi and (best is None or yr < best):
            best = yr
    return str(best) if best is not None else ""


def extract(rec: dict, ctx) -> dict:
    html = getattr(ctx, "html", None)
    out: dict = {}

    # founded_year — wrapped so a regex/parse hiccup can't break the lead.
    try:
        year = _parse_founded_year(html or "")
        if year:
            out["founded_year"] = year
    except Exception:
        pass

    # team_size — reuse the shared roster estimator over the homepage HTML.
    # estimate_roster() expects {url: html}; 0 means "unknown" -> leave blank.
    try:
        if html:
            url = getattr(ctx, "url", "") or "home"
            size = estimate_roster({url: html})
            if isinstance(size, int) and size > 0:
                out["team_size"] = size
    except Exception:
        pass

    return out
