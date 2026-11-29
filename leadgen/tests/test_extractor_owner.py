"""
Offline tests for the `owner` extractor (leadgen/extractors/owner.py).

Confirms it wires the tested find_decision_maker() into the extractor contract:
  * sets owner_name / owner_title from fixture homepage HTML
  * returns {} (no clobber) when nothing / no HTML is found
  * is discovered by the registry and runs through run_extractors dispatch

All pure + offline: feeds fixture HTML through extract()/build_ctx(); no network.
Run:  python -m pytest -q leadgen/tests/test_extractor_owner.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from leadgen.extractors import ExtractCtx, build_ctx, registry, run_extractors
from leadgen.extractors.owner import NAME, extract
from leadgen.tests import fixtures as F


def _ctx(html, url="http://x.test/"):
    return ExtractCtx(html=html, url=url)


# ── direct extract() behaviour ────────────────────────────────────────────────


def test_extract_finds_owner_from_team_page():
    out = extract({}, _ctx(F.TEAM_PAGE))
    # TEAM_PAGE lists "Maria Reyes — Owner" (the senior title on the page).
    assert out["owner_name"] == "Maria Reyes", out
    assert "owner" in out["owner_title"].lower(), out


def test_extract_blank_when_no_decision_maker():
    # DUP_LINKS has people but no Name+Title pairing → nothing to claim.
    assert extract({}, _ctx(F.DUP_LINKS)) == {}


def test_extract_blank_when_no_html():
    assert extract({}, _ctx(None)) == {}
    assert extract({}, _ctx("")) == {}


def test_extract_skips_when_already_populated():
    rec = {"owner_name": "Existing Owner", "owner_title": "President"}
    # Both already set → don't overwrite from the page.
    assert extract(rec, _ctx(F.TEAM_PAGE)) == {}


def test_extract_never_raises_returns_dict():
    # Garbage HTML must not raise; worst case returns {}.
    out = extract({}, _ctx("<<<>>> not real html &&& %%%"))
    assert isinstance(out, dict)


# ── registry discovery + dispatch ─────────────────────────────────────────────


def test_owner_is_registered():
    assert any(n == NAME for n, _ in registry()), [n for n, _ in registry()]


def test_run_extractors_sets_owner_keys_on_rec():
    rec = {
        "name": "Reyes & Co",
        "audit": {"html": F.TEAM_PAGE, "reachable": True, "final_url": "http://reyes.test/"},
    }
    run_extractors(rec, build_ctx(rec))
    assert rec.get("owner_name") == "Maria Reyes", rec
    assert "owner" in (rec.get("owner_title") or "").lower(), rec


def _run_all():
    fns = [g for n, g in sorted(globals().items()) if n.startswith("test_")]
    failed = 0
    for fn in fns:
        try:
            fn()
            print(f"  PASS {fn.__name__}")
        except AssertionError as e:
            failed += 1
            print(f"  FAIL {fn.__name__}: {e}")
        except Exception as e:
            failed += 1
            print(f"  ERROR {fn.__name__}: {type(e).__name__}: {e}")
    print(f"\n{len(fns) - failed}/{len(fns)} passed")
    return failed


if __name__ == "__main__":
    raise SystemExit(_run_all())
