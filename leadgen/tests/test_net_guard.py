"""The public-address guard and the polite fetcher built on it (offline)."""

import pytest
import requests

from leadgen import audit, net, robots


class FakeResp:
    def __init__(self, status=200, location=None, text="<html></html>", url=""):
        self.status_code = status
        self.headers = {"Location": location} if location else {}
        self.is_redirect = bool(location)
        self.text, self.url = text, url


@pytest.mark.parametrize(
    "host",
    ["127.0.0.1", "10.1.2.3", "172.16.0.9", "192.168.0.1", "169.254.169.254", "0.0.0.0",
     "100.64.0.1", "::1", "fe80::1", "::ffff:127.0.0.1", "localhost", "app.localhost",
     "printer.local", "db.internal", "router.lan", "intranet", "", "  "],
)  # fmt: skip
def test_private_and_internal_hosts_are_not_public(host):
    assert net.is_public_host(host) is False


@pytest.mark.parametrize("host", ["8.8.8.8", "93.184.216.34", "[2001:4860:4860::8888]"])
def test_public_ips_are_public(host):
    assert net.is_public_host(host) is True


def test_hostnames_are_judged_by_where_they_resolve(monkeypatch):
    table = {
        "good.example": ["93.184.216.34"],
        "evil.example": ["10.0.0.5"],
        "mixed.example": ["93.184.216.34", "192.168.1.1"],
        "gone.example": [],
    }
    monkeypatch.setattr(net, "_resolve", lambda h: table[h])
    net.clear_host_cache()
    assert net.is_public_host("good.example") is True
    assert net.is_public_host("evil.example") is False
    assert net.is_public_host("mixed.example") is False  # one private answer is enough
    assert net.is_public_host("gone.example") is True  # unresolvable: the fetch just fails


def test_resolution_is_cached(monkeypatch):
    calls = []
    monkeypatch.setattr(net, "_resolve", lambda h: calls.append(h) or ["93.184.216.34"])
    net.clear_host_cache()
    assert net.is_public_host("cached.example") and net.is_public_host("cached.example")
    assert calls == ["cached.example"]


@pytest.mark.parametrize(
    "url",
    ["ftp://example.com/x", "javascript:alert(1)", "file:///etc/passwd", "http://127.0.0.1:5000/",
     "http://user:pw@10.0.0.1/", "http://[::1]/", "http://169.254.169.254/latest/meta-data/"],
)  # fmt: skip
def test_non_public_or_non_http_urls_are_rejected(url):
    assert net.is_public_url(url) is False


def test_plain_domains_and_https_urls_pass(monkeypatch):
    monkeypatch.setattr(net, "_resolve", lambda h: ["93.184.216.34"])
    net.clear_host_cache()
    assert net.is_public_url("example.com") and net.is_public_url("https://example.com/a?b=1")


def test_polite_get_refuses_a_private_start_url(monkeypatch):
    monkeypatch.setattr(audit.requests, "get", lambda *a, **k: pytest.fail("fetched"))
    with pytest.raises(net.BlockedURL):
        audit.polite_get("http://192.168.0.1/admin")


def test_polite_get_checks_every_redirect_hop(monkeypatch):
    seen = []

    def fake_get(url, **kw):
        seen.append(url)
        assert kw["allow_redirects"] is False
        return FakeResp(302, location="http://169.254.169.254/latest/meta-data/")

    monkeypatch.setattr(audit.requests, "get", fake_get)
    with pytest.raises(net.BlockedURL):
        audit.polite_get("http://good.example/")
    assert seen == ["http://good.example/"]  # the metadata address was never requested


def test_polite_get_follows_safe_redirects_and_reports_the_final_url(monkeypatch):
    hops = {
        "http://a.example/": FakeResp(
            301, location="https://b.example/home", url="http://a.example/"
        ),
        "https://b.example/home": FakeResp(200, url="https://b.example/home", text="hi"),
    }
    monkeypatch.setattr(audit.requests, "get", lambda url, **kw: hops[url])
    r = audit.polite_get("http://a.example/")
    assert r.status_code == 200 and r.url == "https://b.example/home"


def test_redirect_loops_are_cut_off(monkeypatch):
    monkeypatch.setattr(audit.requests, "get", lambda url, **kw: FakeResp(302, location=url))
    with pytest.raises(requests.TooManyRedirects):
        audit.polite_get("http://loop.example/")


def test_robots_disallow_stops_the_fetch(monkeypatch):
    monkeypatch.setattr(robots, "allowed", lambda url, ua=None: False)
    monkeypatch.setattr(audit.requests, "get", lambda *a, **k: pytest.fail("fetched"))
    assert audit.polite_get("http://closed.example/") is None


def test_audit_website_reports_blocked_addresses_as_skipped():
    out = audit.audit_website("http://127.0.0.1:8080/")
    assert out["reachable"] is False
    assert any("not a public web address" in n for n in out["audit_notes"])


def test_user_agent_takes_a_contact_and_cleans_it(monkeypatch):
    monkeypatch.setattr(audit, "_UA_ENV", "")
    monkeypatch.setattr(audit, "_contact", "")
    assert "lead-gen research tool" in audit.user_agent()
    audit.set_contact("  me@example.com;(sneaky)\r\nX-Evil: 1 é ")
    ua = audit.user_agent()
    assert ua.startswith("LeadGen/") and "me@example.comsneakyX-Evil: 1" in ua
    assert ";" not in ua.split("(+", 1)[1].split(";", 1)[1] and "\n" not in ua and "é" not in ua
    audit.set_contact("x" * 500)
    assert len(audit._contact) == 120
    audit.set_contact(None)
    assert "lead-gen research tool" in audit.user_agent()


def test_environment_user_agent_wins(monkeypatch):
    monkeypatch.setattr(audit, "_UA_ENV", "Custom/9 (+https://me.example)")
    audit.set_contact("ignored@example.com")
    assert audit.user_agent() == "Custom/9 (+https://me.example)"
    audit.set_contact(None)


def test_requests_carry_the_current_contact(monkeypatch):
    monkeypatch.setattr(audit, "_UA_ENV", "")
    captured = {}

    def fake_get(url, headers=None, **kw):
        captured.update(headers)
        return FakeResp(200, url=url)

    monkeypatch.setattr(audit.requests, "get", fake_get)
    audit.set_contact("owner@example.com")
    try:
        audit.polite_get("http://a.example/")
    finally:
        audit.set_contact(None)
    assert "owner@example.com" in captured["User-Agent"]
