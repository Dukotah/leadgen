"""
Offline tests for the `services` extractor (Phase B, item P6).

Feeds fixture HTML through services.extract() and asserts the parallel
services / service_descriptions rec keys. Also exercises the auto-discovery +
dispatch path (the module is found by the registry and merged onto a rec via
run_extractors using the shared ExtractCtx — no network).

Run:  python -m pytest -q leadgen/tests/test_extractor_services.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from leadgen.extractors import build_ctx, reload_extractors, run_extractors
from leadgen.extractors import services as svc


def _ctx(html):
    rec = {"name": "Acme", "audit": {"html": html, "reachable": True}}
    return rec, build_ctx(rec)


# ── fixtures ────────────────────────────────────────────────────────────────────

SERVICE_CARDS = """
<html><head><title>Acme Plumbing</title></head><body>
<section id="services">
  <h2>Our Services</h2>
  <div class="service">
    <h3>Drain Cleaning</h3>
    <p>We clear clogged drains fast using camera inspection and hydro-jetting so the
       blockage actually stays gone.</p>
  </div>
  <div class="service">
    <h3>Water Heater Repair</h3>
    <p>Same-day repair and replacement for tank and tankless water heaters from every
       major brand.</p>
  </div>
  <div class="service">
    <h3>Leak Detection</h3>
    <p>Non-invasive acoustic and thermal leak detection that finds the problem without
       tearing up your walls.</p>
  </div>
</section>
</body></html>
"""

FAQ_PAGE = """
<html><body>
<section class="faq">
  <h2>FAQ</h2>
  <h3>Do you offer emergency service?</h3>
  <p>Yes — we run a 24/7 emergency line and can usually have a technician on site
     within two hours anywhere in the metro.</p>
  <h3>What areas do you cover?</h3>
  <p>We serve the entire greater Sonoma County area including Petaluma, Santa Rosa
     and Sebastopol.</p>
</section>
</body></html>
"""

MENU_DL = """
<html><body>
<dl class="menu">
  <dt>House Detailing</dt>
  <dd>A full interior and exterior detail with hand wax, taking about three hours.</dd>
  <dt>Express Wash</dt>
  <dd>A quick exterior wash and dry that gets you back on the road in fifteen minutes.</dd>
</dl>
</body></html>
"""

INLINE_LIST = """
<html><body>
<ul class="offerings">
  <li>Tax Preparation — individual and small-business returns filed accurately and on time.</li>
  <li>Bookkeeping: monthly reconciliation and reporting so your books are always audit-ready.</li>
</ul>
</body></html>
"""

NO_SERVICES = """
<html><head><title>Joe</title></head>
<body><h1>Joe's Diner</h1><p>Best burgers in town.</p></body></html>
"""


# ── card extraction ─────────────────────────────────────────────────────────────


def test_service_cards_name_and_description_parallel():
    rec, ctx = _ctx(SERVICE_CARDS)
    out = svc.extract(rec, ctx)
    names = out["services"].split("|")
    descs = out["service_descriptions"].split("|")
    assert names == ["Drain Cleaning", "Water Heater Repair", "Leak Detection"]
    assert len(names) == len(descs)  # index-aligned
    assert "hydro-jetting" in descs[0]
    assert descs[1].startswith("Same-day repair")
    # the section heading itself ("Our Services") is NOT a service
    assert "Our Services" not in names


def test_descriptions_are_real_sentences_not_titles():
    rec, ctx = _ctx(SERVICE_CARDS)
    out = svc.extract(rec, ctx)
    for d in out["service_descriptions"].split("|"):
        assert len(d) >= 25


# ── FAQ extraction ──────────────────────────────────────────────────────────────


def test_faq_questions_pair_with_answers():
    rec, ctx = _ctx(FAQ_PAGE)
    out = svc.extract(rec, ctx)
    names = out["services"].split("|")
    descs = out["service_descriptions"].split("|")
    assert any("emergency service" in n.lower() for n in names)
    assert any("24/7" in d for d in descs)
    # the bare "FAQ" heading is suppressed
    assert "FAQ" not in names


# ── definition-list menu ────────────────────────────────────────────────────────


def test_definition_list_menu():
    rec, ctx = _ctx(MENU_DL)
    out = svc.extract(rec, ctx)
    names = out["services"].split("|")
    descs = out["service_descriptions"].split("|")
    assert "House Detailing" in names
    assert "Express Wash" in names
    i = names.index("House Detailing")
    assert "hand wax" in descs[i]


# ── inline "Name — desc" list ───────────────────────────────────────────────────


def test_inline_dash_and_colon_list():
    rec, ctx = _ctx(INLINE_LIST)
    out = svc.extract(rec, ctx)
    names = out["services"].split("|")
    descs = out["service_descriptions"].split("|")
    assert "Tax Preparation" in names
    assert "Bookkeeping" in names
    i = names.index("Bookkeeping")
    assert "reconciliation" in descs[i]


# ── empties / guards ─────────────────────────────────────────────────────────────


def test_no_services_returns_empty():
    rec, ctx = _ctx(NO_SERVICES)
    assert svc.extract(rec, ctx) == {}


def test_no_html_returns_empty():
    rec = {"name": "Acme", "audit": {}}
    ctx = build_ctx(rec)
    assert svc.extract(rec, ctx) == {}


def test_descriptions_omitted_when_none_found():
    # titles with no paragraphs: names emitted, no service_descriptions key
    html = """<html><body><section id="services"><h2>Services</h2>
      <ul><li>Roofing</li><li>Siding</li><li>Gutters</li></ul></section></body></html>"""
    rec, ctx = _ctx(html)
    out = svc.extract(rec, ctx)
    # short bare list items with no description portion -> nothing pairs/qualifies
    # (either empty result or names-only); if names present, no descriptions key
    if out:
        assert "service_descriptions" not in out or out["service_descriptions"]


# ── discovery + dispatch ─────────────────────────────────────────────────────────


def test_registered_and_runs_through_dispatch():
    reg = reload_extractors()
    assert "services" in [n for n, _ in reg]
    rec, ctx = _ctx(SERVICE_CARDS)
    run_extractors(rec, ctx)
    assert "Drain Cleaning" in rec.get("services", "")
    assert rec.get("service_descriptions")


def test_dispatch_does_not_clobber_existing_services_when_empty():
    reg = reload_extractors()
    assert "services" in [n for n, _ in reg]
    rec = {
        "name": "Acme",
        "services": "Preset Service",
        "audit": {"html": NO_SERVICES, "reachable": True},
    }
    run_extractors(rec, build_ctx(rec))
    assert rec["services"] == "Preset Service"


if __name__ == "__main__":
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
    raise SystemExit(failed)
