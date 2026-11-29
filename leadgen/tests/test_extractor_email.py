"""
Offline tests for the email extractor (P14).

Feeds fixture HTML through the auto-discovered extractor and asserts a contact
email is mined from the already-fetched homepage (no network). Confirms the
best-first preference (info@ over a personal address), junk filtering, the
agency-domain guard, and that an existing email is never clobbered.

Run:  python -m pytest -q leadgen/tests/test_extractor_email.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from leadgen.extractors import build_ctx, reload_extractors, run_extractors
from leadgen.extractors.email import NAME, extract

PREFER_SITE = """
<html><head><title>Acme Plumbing</title></head>
<body>
<footer>
  <a href="mailto:joe@acmeplumbing.com">Joe</a>
  <a href="mailto:info@acmeplumbing.com">Email us</a>
  <a href="mailto:noreply@acmeplumbing.com">no reply</a>
</footer>
</body></html>
"""

JUNK_ONLY_SITE = """
<html><body>
<img src="logo@2x.png">
<a href="mailto:noreply@example.com">x</a>
<script>Sentry.init({dsn:'https://abc@sentry.io/123'})</script>
</body></html>
"""

AGENCY_SITE = """
<html><body>
<footer>Site by our team — <a href="mailto:hello@webflow.com">builder</a></footer>
</body></html>
"""

NO_EMAIL_SITE = "<html><body><h1>Quiet Co</h1><p>Call us.</p></body></html>"


def _rec(html):
    return {"name": "Acme Plumbing", "audit": {"html": html, "reachable": True}}


def test_prefers_role_address_over_personal():
    out = extract(_rec(PREFER_SITE), build_ctx(_rec(PREFER_SITE)))
    assert out["email"] == "info@acmeplumbing.com"


def test_returns_empty_when_only_junk():
    assert extract(_rec(JUNK_ONLY_SITE), build_ctx(_rec(JUNK_ONLY_SITE))) == {}


def test_skips_agency_domain():
    assert extract(_rec(AGENCY_SITE), build_ctx(_rec(AGENCY_SITE))) == {}


def test_returns_empty_when_no_email():
    assert extract(_rec(NO_EMAIL_SITE), build_ctx(_rec(NO_EMAIL_SITE))) == {}


def test_returns_empty_when_html_missing():
    rec = {"name": "No Site", "audit": {}}
    assert extract(rec, build_ctx(rec)) == {}


def test_does_not_clobber_existing_email():
    rec = _rec(PREFER_SITE)
    rec["email"] = "preset@source.com"
    assert extract(rec, build_ctx(rec)) == {}


def test_registry_discovers_email_and_dispatch_persists():
    reg = reload_extractors()
    assert NAME in [n for n, _ in reg]
    rec = _rec(PREFER_SITE)
    run_extractors(rec, build_ctx(rec))
    assert rec["email"] == "info@acmeplumbing.com"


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
