"""robots.txt courtesy (leadgen.robots) — offline via a patched requests.get."""

import pytest

from leadgen import audit, robots


class _Resp:
    def __init__(self, status, text=""):
        self.status_code, self.text = status, text


@pytest.fixture(autouse=True)
def _real_robots(monkeypatch):
    # conftest stubs robots.allowed for speed; these tests want the real thing.
    monkeypatch.setattr(
        robots,
        "allowed",
        robots.allowed.__wrapped__ if hasattr(robots.allowed, "__wrapped__") else _REAL_ALLOWED,
    )
    monkeypatch.delenv("LEADGEN_IGNORE_ROBOTS", raising=False)
    robots.clear_cache()
    yield
    robots.clear_cache()


_REAL_ALLOWED = robots.allowed


def test_missing_robots_allows(monkeypatch):
    monkeypatch.setattr(robots.requests, "get", lambda *a, **k: _Resp(404))
    assert robots.allowed("https://example.com/") is True


def test_unreachable_robots_allows(monkeypatch):
    def boom(*a, **k):
        raise OSError("dns")

    monkeypatch.setattr(robots.requests, "get", boom)
    assert robots.allowed("http://example.com") is True


def test_explicit_disallow_is_honoured(monkeypatch):
    txt = "User-agent: *\nDisallow: /\n"
    monkeypatch.setattr(robots.requests, "get", lambda *a, **k: _Resp(200, txt))
    assert robots.allowed("https://example.com/") is False
    # cached per host: a second call must not refetch
    monkeypatch.setattr(
        robots.requests, "get", lambda *a, **k: (_ for _ in ()).throw(AssertionError("refetched"))
    )
    assert robots.allowed("https://example.com/about") is False


def test_our_agent_specific_rule(monkeypatch):
    txt = "User-agent: LeadGen\nDisallow: /private\nAllow: /\n"
    monkeypatch.setattr(robots.requests, "get", lambda *a, **k: _Resp(200, txt))
    assert robots.allowed("https://example.com/") is True
    assert robots.allowed("https://example.com/private/x") is False


def test_env_override(monkeypatch):
    monkeypatch.setenv("LEADGEN_IGNORE_ROBOTS", "1")
    monkeypatch.setattr(
        robots.requests, "get", lambda *a, **k: _Resp(200, "User-agent: *\nDisallow: /\n")
    )
    assert robots.allowed("https://example.com/") is True


def test_audit_website_skips_disallowed(monkeypatch):
    # `requests` is one shared module, so a disallow is simulated at robots.allowed
    # and the audit's own GET is asserted never to run.
    monkeypatch.setattr(robots, "allowed", lambda url, ua=None: False)
    monkeypatch.setattr(
        audit.requests, "get", lambda *a, **k: (_ for _ in ()).throw(AssertionError("fetched"))
    )
    out = audit.audit_website("https://example.com")
    assert out["reachable"] is False and any("robots" in n for n in out["audit_notes"])
