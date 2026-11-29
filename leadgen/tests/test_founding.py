"""
Offline tests for the founding-roster extractor (P8).

Covers:
  * founded_year parsed from several real phrasings (Since / Founded / Est. /
    "serving ... since" / "in business since" / inline-tag-split year)
  * the no-match case returns no founded_year
  * team_size reuses estimate_roster over the homepage fixture (and de-dups the
    image+name double-link trap)
  * the earliest founding year wins when several appear; copyright years and
    blog dates are NOT mistaken for the founding year
  * dispatch through the auto-discovering registry (build_ctx / run_extractors)

All offline — no network is touched.
Run:  python -m pytest -q leadgen/tests/test_founding.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from leadgen.extractors import build_ctx, reload_extractors, run_extractors
from leadgen.extractors.founding import NAME, _parse_founded_year, extract
from leadgen.tests.fixtures import DUP_LINKS, TEAM_PAGE


class _Ctx:
    """Minimal stand-in for ExtractCtx for direct extract() unit tests."""

    def __init__(self, html, url="http://acme.example"):
        self.html = html
        self.url = url
        self.soup = None
        self.audit = {}
        self.rec = {}
        self.config = {}


# ── founded_year phrasings ─────────────────────────────────────────────────────


def test_year_phrasings():
    cases = {
        "<p>Since 1998 we have served the valley.</p>": "1998",
        "<p>Founded 2015 in Petaluma.</p>": "2015",
        "<p>Founded in 2015.</p>": "2015",
        "<p>Est. 1985</p>": "1985",
        "<p>Established 1985</p>": "1985",
        "<p>Established in 1972 by the Reyes family.</p>": "1972",
        "<p>Proudly serving the North Bay since 1992.</p>": "1992",
        "<p>In business since 1977.</p>": "1977",
        "<p>Family owned and operated since 2003.</p>": "2003",
        "<p>Locally owned since 2010</p>": "2010",
    }
    for html, expected in cases.items():
        assert _parse_founded_year(html) == expected, (html, _parse_founded_year(html))


def test_year_split_by_inline_tag():
    # "Since <strong>1998</strong>" — tag between cue and year must still match.
    assert _parse_founded_year("<p>Since <strong>1998</strong>.</p>") == "1998"


def test_earliest_founding_year_wins():
    html = "<p>Founded 2001. Serving the area since 1995.</p>"
    assert _parse_founded_year(html) == "1995"


def test_no_match_cases():
    assert _parse_founded_year("") == ""
    assert _parse_founded_year("<p>We sell 1998 model widgets.</p>") == ""
    assert _parse_founded_year("<footer>© 2024 Acme Inc.</footer>") == ""
    assert _parse_founded_year("<p>Open Mon-Fri 9-5.</p>") == ""


def test_future_year_rejected():
    # A typo'd future year is implausible for a founding date.
    assert _parse_founded_year("<p>Founded 2999.</p>") == ""


# ── extract() returns the right rec keys ───────────────────────────────────────


def test_extract_sets_founded_year_and_team_size():
    html = "<p>Founded in 1999.</p>" + TEAM_PAGE
    out = extract({}, _Ctx(html))
    assert out["founded_year"] == "1999"
    # TEAM_PAGE has four distinct /team/<slug> profile links.
    assert out["team_size"] == 4


def test_extract_team_size_dedups_double_links():
    # DUP_LINKS links every person twice (image + name) -> must count 3, not 6.
    out = extract({}, _Ctx(DUP_LINKS))
    assert out["team_size"] == 3


def test_extract_empty_when_nothing_found():
    out = extract({}, _Ctx("<p>Welcome to our shop.</p>"))
    assert out == {}


def test_extract_handles_none_html():
    out = extract({}, _Ctx(None))
    assert out == {}


# ── dispatch through the registry ──────────────────────────────────────────────


def test_registered_and_dispatches():
    reg = reload_extractors()
    assert NAME in [n for n, _ in reg]

    rec = {
        "name": "Reyes & Co",
        "audit": {
            "html": "<p>Established 1985.</p>" + TEAM_PAGE,
            "final_url": "https://reyes.example",
            "reachable": True,
        },
    }
    run_extractors(rec, build_ctx(rec))
    assert rec["founded_year"] == "1985"
    assert rec["team_size"] == 4


if __name__ == "__main__":
    import pytest

    raise SystemExit(pytest.main(["-q", __file__]))
