"""
Tests for the beginner-friendly features: offline demo mode, CRM dedupe,
friendly errors. Run:  python leadgen/tests/test_features.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from leadgen import get_vertical, run_pipeline
from leadgen.diagnostics import explain_empty_result, friendly_error
from leadgen.pipeline import load_crm_names


def test_demo_mode_runs_offline_and_tiers():
    v = get_vertical("web_design")
    leads = run_pipeline(v, market="(demo)", demo=True, enrich=True, log=lambda *_: None)
    # the clean modern site (Evergreen Dental) is "no obvious issues" — the qualify
    # gate drops it before demo-building, so 4 of the 5 demo businesses survive.
    assert len(leads) == 4, f"expected 4 qualified demo leads, got {len(leads)}"
    names = {lead["name"] for lead in leads}
    assert "Evergreen Dental" not in names, "clean site should be gated out"
    # every lead got scored + an opener + a qualify verdict
    assert all("tier" in r and "opener" in r and r.get("qualified") == "yes" for r in leads)
    # the no-website business should be the top lead
    assert leads[0]["name"] == "Summit Plumbing Co", [lead["name"] for lead in leads]
    assert "NO WEBSITE" in leads[0]["why"]
    # the Wix cafe is now an HTTPS suspect: Tier B, flagged for a render to confirm
    cafe = next(r for r in leads if r["name"] == "Sunrise Cafe")
    assert cafe["tier"] == "B" and cafe["audit"]["builder"] == "Wix"
    assert cafe["needs_render"] == "yes" and cafe["confidence"] == "provisional"
    # the unreachable site is an undeniable Tier A
    auto = next(r for r in leads if r["name"] == "Old Town Auto Repair")
    assert auto["tier"] == "A" and "unreachable" in auto["why"]


def test_demo_mode_keeps_clean_site_when_gate_off():
    # With qualify=False the gate is bypassed, so the clean Tier-C site is retained —
    # proving the drop is the gate's doing, not the scorer's.
    v = get_vertical("web_design")
    leads = run_pipeline(
        v, market="(demo)", demo=True, enrich=True, qualify=False, log=lambda *_: None
    )
    assert len(leads) == 5
    dental = next(r for r in leads if r["name"] == "Evergreen Dental")
    assert dental["tier"] == "C" and "no obvious issues" in dental["why"]


def test_crm_dedupe_removes_existing():
    csv_text = 'Company name,Phone\nSummit Plumbing Co,555\n"Evergreen Dental, LLC",555\n'
    names = load_crm_names(csv_text, is_text=True)
    assert names, "no names parsed"
    v = get_vertical("web_design")
    leads = run_pipeline(
        v, market="(demo)", demo=True, enrich=True, exclude_names=names, log=lambda *_: None
    )
    got = {lead["name"] for lead in leads}
    assert "Summit Plumbing Co" not in got, "CRM dedupe failed to remove Summit"
    assert "Evergreen Dental" not in got, "normalized CRM match failed"
    assert "Bella Hair Studio" in got, "wrongly removed a non-CRM lead"


def test_load_crm_names_various_headers():
    assert load_crm_names("Business,City\nAcme Plumbing,Reno\n", is_text=True) == {"acmeplumbing"}
    assert load_crm_names("name\nThe Smith Team\n", is_text=True) == {"smith"}
    # no header match → falls back to first column
    assert load_crm_names("foo,bar\nWidget Co,x\n", is_text=True) == {"widget"}
    assert load_crm_names("", is_text=True) == set()


def test_friendly_error_translates():
    assert "place name" in friendly_error("could not resolve market 'Xyz'").lower()
    assert "openstreetmap" in friendly_error("All Overpass mirrors failed (HTTP 403)").lower()
    assert "network" in friendly_error("Host not in allowlist").lower()
    # unknown errors pass through unchanged
    assert friendly_error("some weird thing") == "some weird thing"


def test_explain_empty_result():
    msg = explain_empty_result("Tiny Town, MT", ("overture",), "web-design leads")
    assert "Tiny Town" in msg and "larger" in msg.lower()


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
            import traceback

            failed += 1
            print(f"  ERROR {fn.__name__}: {type(e).__name__}: {e}")
            traceback.print_exc()
    print(f"\n{len(fns) - failed}/{len(fns)} passed")
    return failed


if __name__ == "__main__":
    raise SystemExit(_run_all())


def test_demo_showcases_the_extractors():
    # The bundled cafe page carries owner, socials, hours and a founding year, so the
    # demo (and the packaged-app smoke test) proves extraction works end to end.
    leads = run_pipeline(
        get_vertical("web_design"), market="(demo)", demo=True, log=lambda *_: None
    )
    cafe = next(r for r in leads if r["name"] == "Sunrise Cafe")
    assert cafe["owner_name"] == "Maria Santos" and cafe["owner_title"] == "Owner"
    assert cafe["instagram"] and cafe["facebook"]
    assert cafe["hours"].startswith("Mon-Fri") and cafe["founded_year"] == "2011"
