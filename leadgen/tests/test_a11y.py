"""
Offline tests for the a11y (ADA / accessibility) extractor.

Pure stdlib, inline-HTML fixtures, no network — mirrors test_signals.py /
test_extractor_socials.py. Covers:
  * a clean, accessible page  -> high score, severity "none", no top issues
  * a deliberately broken page -> low score, correct violation count, and the
    top_issues ordered by penalty contributed (highest first)
  * None / empty / whitespace HTML -> all four fields blank, never raises
  * registry discovery + dispatch persists the fields onto the lead record

Run:  python -m pytest -q leadgen/tests/test_a11y.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from leadgen.extractors import build_ctx, reload_extractors, run_extractors
from leadgen.extractors.a11y import NAME, extract, scan

# ── fixtures ──────────────────────────────────────────────────────────────────

CLEAN = """
<html lang="en">
<head>
  <title>Evergreen Dental — Boulder</title>
  <meta name="viewport" content="width=device-width, initial-scale=1">
</head>
<body>
  <h1>Evergreen Dental</h1>
  <img src="/team.jpg" alt="Our dental team">
  <a href="/book">Book an appointment</a>
  <form>
    <label for="email">Email</label>
    <input id="email" type="email">
    <label for="msg">Message</label>
    <textarea id="msg"></textarea>
    <input type="hidden" name="csrf" value="x">
    <input type="submit" value="Send">
  </form>
  <button>Submit</button>
</body>
</html>
"""

# Broken on purpose: no lang, no title, no viewport, no h1, two alt-less images,
# an unlabeled text input + an unlabeled select, an empty link, an empty button,
# and a positive tabindex.
BROKEN = """
<html>
<head></head>
<body>
  <img src="/a.jpg">
  <img src="/b.jpg">
  <form>
    <input type="text" name="name">
    <select name="topic"><option>Hi</option></select>
  </form>
  <a href="/empty"></a>
  <button></button>
  <div tabindex="3">focus trap</div>
</body>
</html>
"""


def _rec(html):
    return {
        "name": "Test Biz",
        "website": "https://x.example",
        "audit": {"html": html, "reachable": True},
    }


# ── clean page ────────────────────────────────────────────────────────────────


def test_clean_page_scores_high_none_severity():
    out = scan(CLEAN)
    assert out["a11y_score"] >= 90, out
    assert out["a11y_severity"] == "none"
    assert out["a11y_violations"] == 0
    assert out["a11y_top_issues"] == ""


# ── broken page ───────────────────────────────────────────────────────────────


def test_broken_page_low_score_and_violations():
    out = scan(BROKEN)
    # 2 imgs + 2 form fields + lang + title + viewport + 1 link + h1 + 1 button
    # + tabindex = 11 occurrences.
    assert out["a11y_violations"] == 11, out
    assert out["a11y_score"] < 50, out
    assert out["a11y_severity"] == "critical", out


def test_broken_page_top_issues_ordered_by_penalty():
    out = scan(BROKEN)
    issues = out["a11y_top_issues"].split("; ")
    assert len(issues) == 3, issues
    # Penalties: form fields 2*6=12, images 2*5=10, lang 10, ... so the top is
    # form fields, then images and lang tied at 10 (images appended first -> wins
    # tie via stable sort). Top three: form > images > lang.
    assert issues[0] == "Form fields without labels", issues
    assert "Images missing alt text" in issues
    assert "No page language set" in issues
    # never includes a lower-penalty check like the h1 (6) in the top 3
    assert "No main heading (H1)" not in issues


def test_severity_band_mapping():
    # exact boundary behavior of the contract
    from leadgen.extractors.a11y import _severity_for

    assert _severity_for(100) == "none"
    assert _severity_for(90) == "none"
    assert _severity_for(89) == "moderate"
    assert _severity_for(75) == "moderate"
    assert _severity_for(74) == "serious"
    assert _severity_for(50) == "serious"
    assert _severity_for(49) == "critical"
    assert _severity_for(0) == "critical"


def test_score_floors_at_zero_never_negative():
    # A pathological page with tons of alt-less images must not go below 0.
    nasty = "<html><body>" + ("<img src=x>" * 100) + "</body></html>"
    out = scan(nasty)
    assert out["a11y_score"] >= 0


# ── not-scanned (blank) cases ─────────────────────────────────────────────────


def test_none_html_blank_fields_no_crash():
    out = scan(None)
    assert out == {
        "a11y_score": "",
        "a11y_violations": "",
        "a11y_severity": "",
        "a11y_top_issues": "",
    }


def test_empty_and_whitespace_html_blank():
    for h in ("", "   \n\t  "):
        out = scan(h)
        assert out["a11y_score"] == ""
        assert out["a11y_severity"] == ""


def test_extract_missing_html_returns_blank():
    rec = {"name": "No Site", "audit": {}}
    out = extract(rec, build_ctx(rec))
    assert out["a11y_score"] == ""
    assert out["a11y_severity"] == ""


# ── registry discovery + dispatch ─────────────────────────────────────────────


def test_registry_discovers_a11y():
    names = [n for n, _ in reload_extractors()]
    assert NAME in names, names


def test_dispatch_persists_fields_onto_record():
    rec = _rec(BROKEN)
    run_extractors(rec, build_ctx(rec))
    assert rec["a11y_severity"] == "critical"
    assert isinstance(rec["a11y_score"], int)
    assert rec["a11y_violations"] == 11
    assert rec["a11y_top_issues"]


def test_dispatch_clean_record():
    rec = _rec(CLEAN)
    run_extractors(rec, build_ctx(rec))
    assert rec["a11y_severity"] == "none"
    assert rec["a11y_score"] >= 90


if __name__ == "__main__":
    fns = [g for n, g in sorted(globals().items()) if n.startswith("test_")]
    failed = 0
    for fn in fns:
        try:
            fn()
            print(f"  PASS {fn.__name__}")
        except Exception as e:
            failed += 1
            print(f"  FAIL {fn.__name__}: {type(e).__name__}: {e}")
    print(f"\n{len(fns) - failed}/{len(fns)} passed")
    raise SystemExit(failed)
