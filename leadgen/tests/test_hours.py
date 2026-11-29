"""
Offline tests for the business-hours extractor (item P4,
leadgen/extractors/hours.py).

Feeds fixture HTML variants through extract() and asserts the normalized
``hours`` string, plus the absent case (no hours -> {}). Also exercises
discovery + dispatch via reload_extractors() / build_ctx() to prove the module
is auto-registered and merges onto the lead record.

No network. Run:
  python -m pytest -q leadgen/tests/test_hours.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from leadgen.extractors import build_ctx, reload_extractors, run_extractors
from leadgen.extractors.hours import extract

# ── fixtures ──────────────────────────────────────────────────────────────────

# (a) schema.org JSON-LD openingHoursSpecification.
JSONLD_SPEC = """
<html><head>
<script type="application/ld+json">
{
  "@context": "https://schema.org",
  "@type": "LocalBusiness",
  "name": "Acme Plumbing",
  "openingHoursSpecification": [
    {"@type":"OpeningHoursSpecification",
     "dayOfWeek":["https://schema.org/Monday","https://schema.org/Tuesday",
                  "https://schema.org/Wednesday","https://schema.org/Thursday",
                  "https://schema.org/Friday"],
     "opens":"09:00","closes":"17:00"},
    {"@type":"OpeningHoursSpecification",
     "dayOfWeek":"https://schema.org/Saturday",
     "opens":"10:00","closes":"14:00"}
  ]
}
</script></head><body><h1>Acme Plumbing</h1></body></html>
"""

# (a') schema.org openingHours short-string form.
JSONLD_STRING = """
<html><head>
<script type="application/ld+json">
{"@context":"https://schema.org","@type":"Restaurant","name":"Joe's Diner",
 "openingHours":["Mo-Fr 08:00-20:00","Sa 09:00-15:00"]}
</script></head><body>Joe's Diner</body></html>
"""

# (b) free-text "Mon-Fri 9-5" style prose.
TEXT_PROSE = """
<html><body>
<div class="hours">
  <p>Hours: Monday - Friday: 9:00 AM - 5:00 PM</p>
  <p>Saturday: 10am to 2pm</p>
  <p>Sunday: Closed</p>
</div>
</body></html>
"""

# (c) a simple hours table.
TABLE = """
<html><body>
<table class="opening-hours">
  <tr><td>Mon</td><td>9:00 - 18:00</td></tr>
  <tr><td>Tue</td><td>9:00 - 18:00</td></tr>
  <tr><td>Wed</td><td>9:00 - 18:00</td></tr>
  <tr><td>Sat</td><td>10:00 - 16:00</td></tr>
</table>
</body></html>
"""

# absent case — a real page with no hours anywhere.
NO_HOURS = """
<html><head><title>Bright Smile Dental</title></head>
<body><h1>Bright Smile Dental</h1><p>Modern dentistry. Book online.</p></body></html>
"""


class _Ctx:
    def __init__(self, html):
        self.html = html


# ── direct extract() tests ────────────────────────────────────────────────────


def test_jsonld_opening_hours_specification():
    out = extract({}, _Ctx(JSONLD_SPEC))
    assert out == {"hours": "Mon-Fri 9-17; Sat 10-14"}, out


def test_jsonld_opening_hours_string():
    out = extract({}, _Ctx(JSONLD_STRING))
    assert out == {"hours": "Mon-Fri 8-20; Sat 9-15"}, out


def test_free_text_prose():
    out = extract({}, _Ctx(TEXT_PROSE))
    assert out == {"hours": "Mon-Fri 9a-5p; Sat 10a-2p; Sun Closed"}, out


def test_simple_table():
    out = extract({}, _Ctx(TABLE))
    # Mon-Wed collapse into a range; Sat is separate (not consecutive with Wed).
    assert out == {"hours": "Mon-Wed 9-18; Sat 10-16"}, out


def test_absent_returns_empty():
    assert extract({}, _Ctx(NO_HOURS)) == {}


def test_no_html_returns_empty():
    assert extract({}, _Ctx(None)) == {}


def test_never_raises_on_garbage_jsonld():
    bad = (
        '<html><head><script type="application/ld+json">'
        "{ this is not json ::: }</script></head><body>x</body></html>"
    )
    # must not raise; just returns {} (no usable hours)
    assert extract({}, _Ctx(bad)) == {}


# ── discovery + dispatch (module is auto-registered) ──────────────────────────


def test_registered_and_merges_onto_rec():
    names = [n for n, _ in reload_extractors()]
    assert "hours" in names, names
    rec = {"name": "Acme Plumbing", "audit": {"html": JSONLD_SPEC, "reachable": True}}
    run_extractors(rec, build_ctx(rec))
    assert rec["hours"] == "Mon-Fri 9-17; Sat 10-14"


def test_dispatch_does_not_set_hours_when_absent():
    rec = {"name": "Bright Smile", "audit": {"html": NO_HOURS, "reachable": True}}
    run_extractors(rec, build_ctx(rec))
    assert "hours" not in rec or rec["hours"] in (None, "")


if __name__ == "__main__":
    import pytest

    raise SystemExit(pytest.main([__file__, "-q"]))
