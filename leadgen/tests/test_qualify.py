"""
Tests for the qualification gate (leadgen/qualify.py): the confidence model that
decides which leads are *really* in need, plus the Phase-2 render seam.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from leadgen import qualify


def _audit(**kw):
    base = {
        "reachable": True,
        "https": True,
        "mobile_viewport": True,
        "builder": "",
        "load_ms": 800,
        "html": "",
        "audit_notes": [],
    }
    base.update(kw)
    return base


# ── undeniable: qualify outright ──────────────────────────────────────────────


def test_no_website_is_undeniable():
    a = qualify.assess({"website": ""})
    assert a["level"] == qualify.UNDENIABLE and "no_website" in a["codes"]
    assert qualify.qualifies({"website": ""})[0] is True


def test_social_only_is_undeniable():
    a = qualify.assess({"website": "https://facebook.com/biz"})
    assert a["level"] == qualify.UNDENIABLE and "social_only" in a["codes"]


def test_unreachable_is_undeniable():
    rec = {"website": "https://dead.example", "audit": _audit(reachable=False)}
    a = qualify.assess(rec)
    assert a["level"] == qualify.UNDENIABLE and "unreachable" in a["codes"]


def test_broken_ssl_is_undeniable():
    rec = {
        "website": "https://badcert.example",
        "audit": _audit(reachable=False, audit_notes=["SSL / broken cert"]),
    }
    a = qualify.assess(rec)
    assert "ssl_broken" in a["codes"]


def test_no_https_is_undeniable_and_outranks_soft_signals():
    rec = {
        "website": "http://joes.example",
        "audit": _audit(https=False, mobile_viewport=False, builder="Wix"),
    }
    a = qualify.assess(rec)
    # the headline is the undeniable no-HTTPS; soft signals don't muddy it
    assert a["level"] == qualify.UNDENIABLE and a["codes"] == ["no_https"]


# ── provisional: suspect, needs a render before we trust it ───────────────────


def test_wix_https_site_is_provisional_needs_render():
    rec = {"website": "https://cafe.example", "audit": _audit(builder="Wix", mobile_viewport=False)}
    a = qualify.assess(rec)
    assert a["level"] == qualify.PROVISIONAL and a["needs_render"] is True
    assert {"diy_builder", "not_mobile_friendly"} <= set(a["codes"])
    # balanced mode keeps suspects (flagged); strict mode drops them
    assert qualify.qualifies(rec)[0] is True
    assert qualify.qualifies(rec, strict=True)[0] is False


def test_stale_footer_is_provisional():
    html = "<footer>© 2019 Old Co</footer>"
    rec = {"website": "https://old.example", "audit": _audit(html=html)}
    a = qualify.assess(rec)
    assert a["level"] == qualify.PROVISIONAL and "stale_site" in a["codes"]


def test_unaudited_real_site_is_provisional():
    # a real domain we never fetched can't be waved through as fine
    a = qualify.assess({"website": "https://unknown.example"})
    assert a["level"] == qualify.PROVISIONAL and a["needs_render"] is True


# ── none: clean site, gated out ───────────────────────────────────────────────


def test_clean_https_site_is_dropped():
    rec = {"website": "https://good.example", "audit": _audit()}
    a = qualify.assess(rec)
    assert a["level"] == qualify.NONE
    keep, reason = qualify.qualifies(rec)
    assert keep is False and "no obvious issues" in reason


# ── render seam (Phase 2) ─────────────────────────────────────────────────────


def test_render_confirms_promotes_suspect():
    rec = {
        "website": "https://cafe.example",
        "audit": _audit(builder="Wix"),
        "render": {"mobile_ok": False, "load_ms": 1200, "looks_dated": True},
    }
    assert qualify.render_confirms(rec) is True
    assert qualify.qualifies(rec)[0] is True
    assert "render-confirmed" in qualify.qualifies(rec)[1]


def test_render_clears_suspect():
    rec = {
        "website": "https://cafe.example",
        "audit": _audit(builder="Wix", mobile_viewport=False),
        "render": {"mobile_ok": True, "load_ms": 900, "looks_dated": False},
    }
    assert qualify.render_confirms(rec) is False
    keep, reason = qualify.qualifies(rec)
    assert keep is False and "render cleared" in reason


def test_no_render_yet_returns_none():
    rec = {"website": "https://cafe.example", "audit": _audit(builder="Wix")}
    assert qualify.render_confirms(rec) is None
    assert qualify.needs_render(rec) is True


if __name__ == "__main__":
    import pytest

    raise SystemExit(pytest.main([__file__, "-q"]))
