"""
Pure (offline) tests for the Phase-A enrichment contract:

  * the auto-discovering extractor registry + run_extractors dispatch
    (a dropped-in module is found; one failing extractor never breaks the
    lead or the others; the shared ExtractCtx carries the already-fetched
    homepage so extractors don't re-fetch)
  * quality.normalize_category source-vocab mapping
  * scoring.audit_passthrough
  * the new shared enrichment columns appearing in the wide CRM export

All offline: extractor modules are written into the package dir at runtime and
removed afterwards; no network is touched.
Run:  python leadgen/tests/test_extractors.py
"""

import csv
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

import leadgen.extractors as extractors
from leadgen.export import ENRICHED_COLUMNS, enriched_columns, write_csv, write_outputs
from leadgen.extractors import ExtractCtx, build_ctx, reload_extractors, run_extractors
from leadgen.quality import normalize_category
from leadgen.scoring import audit_passthrough

_PKG_DIR = os.path.dirname(extractors.__file__)


def _write_extractor(filename: str, body: str) -> str:
    path = os.path.join(_PKG_DIR, filename)
    with open(path, "w", encoding="utf-8") as f:
        f.write(body)
    return path


def _cleanup(*paths):
    for p in paths:
        try:
            os.remove(p)
        except OSError:
            pass
    # drop any pyc so a re-run rediscovers cleanly
    reload_extractors()


# ── registry discovery + dispatch ─────────────────────────────────────────────


def test_registry_discovers_dropped_module():
    path = _write_extractor(
        "zztestowner.py",
        ('NAME = "zztestowner"\ndef extract(rec, ctx):\n    return {"owner_name": "Jane Doe"}\n'),
    )
    try:
        reg = reload_extractors()
        names = [n for n, _ in reg]
        assert "zztestowner" in names, names
    finally:
        _cleanup(path)


def test_run_extractors_merges_onto_rec_and_uses_ctx_html():
    # An extractor that reads ctx.html proves the homepage is shared, not refetched.
    path = _write_extractor(
        "zzfacts.py",
        (
            'NAME = "zzfacts"\n'
            "def extract(rec, ctx):\n"
            "    out = {}\n"
            '    if ctx.html and "Calendly" in ctx.html:\n'
            '        out["has_booking_marker"] = "yes"\n'
            '    out["founded_year"] = "1998"\n'
            "    return out\n"
        ),
    )
    try:
        reload_extractors()
        rec = {
            "name": "Acme",
            "audit": {"html": "<a href=calendly.com>Calendly</a>", "reachable": True},
        }
        run_extractors(rec, build_ctx(rec))
        assert rec["founded_year"] == "1998"
        assert rec["has_booking_marker"] == "yes"
    finally:
        _cleanup(path)


def test_failing_extractor_does_not_break_others_or_lead():
    bad = _write_extractor(
        "zzbad.py", ('NAME = "zzbad"\ndef extract(rec, ctx):\n    raise RuntimeError("boom")\n')
    )
    good = _write_extractor(
        "zzgood.py", ('NAME = "zzgood"\ndef extract(rec, ctx):\n    return {"team_size": 4}\n')
    )
    try:
        reload_extractors()
        rec = {"name": "Acme"}
        logs = []
        out = run_extractors(rec, log=logs.append)
        # the good extractor still ran
        assert out["team_size"] == 4
        # the failure was logged and named the business
        assert any("zzbad" in m and "Acme" in m for m in logs), logs
    finally:
        _cleanup(bad, good)


def test_run_extractors_does_not_clobber_existing_with_empty():
    path = _write_extractor(
        "zzempty.py",
        (
            'NAME = "zzempty"\n'
            "def extract(rec, ctx):\n"
            '    return {"owner_name": "", "facebook": "acme"}\n'
        ),
    )
    try:
        reload_extractors()
        rec = {"name": "Acme", "owner_name": "Existing Owner"}
        run_extractors(rec)
        assert rec["owner_name"] == "Existing Owner"  # empty did not clobber
        assert rec["facebook"] == "acme"
    finally:
        _cleanup(path)


def test_build_ctx_reads_audit_html_no_refetch():
    rec = {
        "name": "Acme",
        "website": "http://acme.example",
        "audit": {
            "html": "<title>Acme</title>",
            "final_url": "https://acme.example",
            "reachable": True,
            "https": True,
        },
    }
    ctx = build_ctx(rec)
    assert isinstance(ctx, ExtractCtx)
    assert ctx.html == "<title>Acme</title>"
    assert ctx.url == "https://acme.example"
    assert ctx.audit.get("reachable") is True


# ── normalize_category (P9) ───────────────────────────────────────────────────


def test_normalize_category_osm_tags():
    assert normalize_category("shop=bakery", "osm") == "cafe"
    assert normalize_category("amenity=car_repair", "osm") == "auto-repair"
    assert normalize_category("craft=plumber", "osm") == "plumbing"
    assert normalize_category("amenity=pub", "osm") == "bar"


def test_normalize_category_overture_and_npi():
    assert normalize_category("eat_and_drink.restaurant", "overture") == "restaurant"
    assert normalize_category("Family Medicine", "npi") == "doctor"
    assert normalize_category("Dentist", "npi") == "dentist"


def test_normalize_category_whole_token_not_substring():
    # "bar" inside "barber" must not become a pub; barber is a salon bucket
    assert normalize_category("barber", "osm") == "salon"


def test_normalize_category_unknown_and_empty():
    assert normalize_category("", "osm") == ""
    assert normalize_category("quizzical widget", "osm") == ""
    assert normalize_category(None, "osm") == ""


# ── audit passthrough + wide export ───────────────────────────────────


def test_audit_passthrough_flattens_facts():
    rec = {
        "audit": {
            "reachable": True,
            "https": False,
            "mobile_viewport": True,
            "builder": "Wix",
            "load_ms": 1200,
        }
    }
    out = audit_passthrough(rec)
    assert out["site_reachable"] == "yes"
    assert out["has_https"] == "no"
    assert out["mobile_friendly"] == "yes"
    assert out["site_platform"] == "Wix"
    assert out["load_ms"] == 1200


def test_audit_passthrough_blank_when_no_audit():
    assert audit_passthrough({"name": "Acme"}) == {}


def test_enriched_columns_appends_without_duplicate_keys():
    base = [("Tier", "tier"), ("Phone", "phone")]
    cols = enriched_columns(base)
    keys = [k for _, k in cols]
    # base preserved up front
    assert keys[:2] == ["tier", "phone"]
    # enrichment keys present
    for k in (
        "id",
        "fingerprint",
        "email_status",
        "owner_name",
        "facebook",
        "category_normalized",
        "site_reachable",
        "phone_e164",
    ):
        assert k in keys, k
    # no duplicate keys
    assert len(keys) == len(set(keys))


def test_bridge_header_aliases_present():
    headers = {h for h, _ in ENRICHED_COLUMNS}
    # headers common CRM importers recognise verbatim
    assert "facebook" in headers and "instagram" in headers
    assert "owner_name" in headers
    assert "Phone (E.164)" in headers


def test_new_columns_appear_in_wide_csv_export():
    base = [("Tier", "tier"), ("Business", "name")]
    leads = [
        {
            "tier": "A",
            "name": "Acme Cafe",
            "owner_name": "Jane Doe",
            "facebook": "acmecafe",
            "category_normalized": "cafe",
            "site_reachable": "yes",
            "has_https": "yes",
            "phone_e164": "+15125550100",
            "id": "overture:abc",
            "fingerprint": "0123456789ab",
            "email_status": "unknown",
        }
    ]
    with tempfile.TemporaryDirectory() as d:
        p = write_csv(leads, enriched_columns(base), os.path.join(d, "out.csv"))
        rows = list(csv.reader(open(p, encoding="utf-8")))
    header, row = rows[0], rows[1]
    for col in (
        "owner_name",
        "facebook",
        "Category (normalized)",
        "site_reachable",
        "Phone (E.164)",
        "id",
        "fingerprint",
        "email_status",
    ):
        assert col in header, col
    idx = header.index("Phone (E.164)")
    assert row[idx] == "+15125550100"
    idx = header.index("Category (normalized)")
    assert row[idx] == "cafe"


def test_write_outputs_crm_csv_is_wide():
    from leadgen import get_vertical

    v = get_vertical("web_design")
    leads = [
        {
            "name": "Acme",
            "tier": "A",
            "score": 60,
            "owner_name": "Jane",
            "category_normalized": "plumbing",
        }
    ]
    with tempfile.TemporaryDirectory() as d:
        stem = os.path.join(d, "run")
        csv_path, _ = write_outputs(leads, v.columns, stem, log=lambda *_: None)
        header = next(csv.reader(open(csv_path, encoding="utf-8")))
    # vertical's own columns AND the enrichment columns both present
    assert "Business" in header and "owner_name" in header
    assert "Category (normalized)" in header and "qualify_reason" in header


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
