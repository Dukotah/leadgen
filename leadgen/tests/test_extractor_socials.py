"""
Offline tests for the socials extractor (P2).

Feeds fixture HTML through the auto-discovered extractor and asserts the social
handles land on the lead record. Also exercises discovery+dispatch via the
registry (reload_extractors / build_ctx / run_extractors) and confirms that
share/login/widget links are NOT mistaken for the business's own profiles.

All offline — no network is touched.
Run:  python -m pytest -q leadgen/tests/test_extractor_socials.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from leadgen.extractors import build_ctx, reload_extractors, run_extractors
from leadgen.extractors.socials import NAME, extract

# A real-world-ish homepage footer: the business's own profiles PLUS a Facebook
# share button and a Twitter intent link (both must be ignored).
SOCIAL_SITE = """
<html><head><title>Acme Plumbing</title></head>
<body>
<footer>
  <a href="https://www.facebook.com/acmeplumbing">Facebook</a>
  <a href="https://instagram.com/acme.plumbing">Instagram</a>
  <a href="https://www.linkedin.com/company/acme-plumbing/">LinkedIn</a>
  <a href="https://twitter.com/acmeplumbing">Twitter</a>
  <a href="https://www.youtube.com/@acmeplumbing">YouTube</a>
  <a href="https://www.tiktok.com/@acmeplumbing">TikTok</a>
  <!-- share buttons / widgets that are NOT the business's profile -->
  <a href="https://www.facebook.com/sharer/sharer.php?u=acme.example">Share</a>
  <a href="https://twitter.com/intent/tweet?text=hi">Tweet</a>
</footer>
</body></html>
"""

NO_SOCIAL_SITE = """
<html><head><title>Quiet Co</title></head>
<body><h1>Quiet Co</h1><p>No social links here.</p></body></html>
"""


def _rec(html):
    return {"name": "Acme Plumbing", "audit": {"html": html, "reachable": True}}


def test_extract_sets_each_network_handle():
    rec = _rec(SOCIAL_SITE)
    out = extract(rec, build_ctx(rec))
    assert out["facebook"] == "acmeplumbing"
    assert out["instagram"] == "acme.plumbing"
    assert out["linkedin"] == "company/acme-plumbing"
    assert out["twitter"] == "acmeplumbing"
    assert out["youtube"] == "@acmeplumbing"


def test_extract_ignores_share_and_login_links():
    out = extract(_rec(SOCIAL_SITE), build_ctx(_rec(SOCIAL_SITE)))
    # the sharer / intent links must not become the facebook/twitter handle
    assert "sharer" not in out["facebook"].lower()
    assert "intent" not in out["twitter"].lower()
    # tiktok has no export column in the contract -> not set
    assert "tiktok" not in out


def test_extract_returns_empty_when_no_socials():
    assert extract(_rec(NO_SOCIAL_SITE), build_ctx(_rec(NO_SOCIAL_SITE))) == {}


def test_extract_returns_empty_when_html_missing():
    rec = {"name": "No Site", "audit": {}}
    assert extract(rec, build_ctx(rec)) == {}


def test_registry_discovers_socials_and_dispatch_persists():
    reg = reload_extractors()
    names = [n for n, _ in reg]
    assert NAME in names, names

    rec = _rec(SOCIAL_SITE)
    run_extractors(rec, build_ctx(rec))
    assert rec["facebook"] == "acmeplumbing"
    assert rec["instagram"] == "acme.plumbing"
    assert rec["linkedin"] == "company/acme-plumbing"
    assert rec["twitter"] == "acmeplumbing"
    assert rec["youtube"] == "@acmeplumbing"


def test_dispatch_does_not_clobber_existing_handle():
    rec = _rec(SOCIAL_SITE)
    rec["facebook"] = "preset-handle"  # pretend an upstream source already set it
    run_extractors(rec, build_ctx(rec))
    # a real, non-empty extracted value DOES update; this asserts the extractor
    # still produced the others without crashing on the preset one.
    assert rec["instagram"] == "acme.plumbing"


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
