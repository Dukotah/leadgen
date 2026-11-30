"""
Tests for leadgen/deliverability.py — the bounce gate. All DNS/SMTP is monkeypatched
so these run fully offline and deterministically.
"""

import csv

import pytest

from leadgen import deliverability as d


@pytest.fixture(autouse=True)
def _clear_caches(monkeypatch):
    d._mx_cache.clear()
    d._catchall_cache.clear()
    # The SMTP-path tests below opt in with do_smtp=True; give the probe the
    # HELO / MAIL FROM identity it requires (never a real network call here).
    monkeypatch.setattr(d, "_PROBE_FROM", "verify@test.invalid")
    monkeypatch.setattr(d, "_PROBE_HELO", "test.invalid")
    yield
    d._mx_cache.clear()
    d._catchall_cache.clear()


def test_invalid_syntax_is_invalid():
    for bad in ["", "nope", "a@b", "no domain@x", "@example.com", "x@y."]:
        assert d.verify_email(bad, do_smtp=False).status == "invalid"


def test_phone_artifact_local_is_invalid():
    # Page text "call 800-6054 michael@x.com" collapses into one token when
    # scraped; the domain may be real but the mailbox is not (this shape has
    # hard-bounced in practice). No DNS needed — rejected before the MX lookup.
    for artifact in [
        "800-6054michael@example-insurance.com",
        "707.5551234info@example.com",
        "415)5551212bob@example.com",
    ]:
        assert d.verify_email(artifact, do_smtp=False).status == "invalid"


def test_trailing_or_plain_digit_locals_are_not_artifacts(monkeypatch):
    # Normal digit-bearing locals must NOT be caught by the artifact rule.
    monkeypatch.setattr(d, "mx_hosts", lambda dom, timeout=5.0: ["mx.example.com"])
    for ok in ["john1975@example.com", "76services@example.com", "team365@example.com"]:
        v = d.verify_email(ok, do_smtp=False)
        assert v.status != "invalid", ok


def test_no_mx_is_undeliverable(monkeypatch):
    monkeypatch.setattr(d, "mx_hosts", lambda dom, timeout=5.0: [])
    v = d.verify_email("owner@deadbiz.com", do_smtp=True)
    assert v.status == "undeliverable"


def test_mx_lookup_failure_is_unknown(monkeypatch):
    monkeypatch.setattr(d, "mx_hosts", lambda dom, timeout=5.0: None)
    v = d.verify_email("owner@maybe.com", do_smtp=True)
    assert v.status == "unknown"


def test_custom_domain_on_provider_mx_is_still_probed(monkeypatch):
    # A custom domain hosted on Google Workspace rejects unknown users — the MX
    # being Google's proves nothing about THIS mailbox. The old shortcut called
    # these "deliverable" unprobed; 372 shipped that way on 2026-08-31 and four
    # hard-bounced. The probe must run.
    monkeypatch.setattr(d, "mx_hosts", lambda dom, timeout=5.0: ["aspmx.l.google.com"])

    def fake_rcpt(mx, addr, to):
        return (
            (550, "user unknown")
            if addr.startswith("no-such-mailbox") or addr.startswith("info@")
            else (250, "ok")
        )

    monkeypatch.setattr(d, "_smtp_rcpt", fake_rcpt)
    assert d.verify_email("info@localshop.com", do_smtp=True).status == "undeliverable"
    assert d.verify_email("owner@localshop.com", do_smtp=True).status == "deliverable"


def test_consumer_domain_skips_probe(monkeypatch):
    monkeypatch.setattr(d, "mx_hosts", lambda dom, timeout=5.0: ["gmail-smtp-in.l.google.com"])
    monkeypatch.setattr(
        d, "_smtp_rcpt", lambda *a, **k: pytest.fail("should not probe a consumer domain")
    )
    v = d.verify_email("somebody@gmail.com", do_smtp=True)
    assert v.status == "deliverable"
    assert "consumer" in v.reason


def test_legacy_freemail_is_risky_without_network():
    # aol/att.net boxes bounced in prod 2026-08-31; no free check can tell a
    # live legacy-freemail box from a dead one. No DNS should even be attempted.
    for e in ["somebody@aol.com", "shop@att.net", "biz@sbcglobal.net"]:
        v = d.verify_email(e, do_smtp=False)
        assert v.status == "risky"
        assert "freemail" in v.reason


def test_catch_all_domain_is_risky(monkeypatch):
    monkeypatch.setattr(d, "mx_hosts", lambda dom, timeout=5.0: ["mail.custom.com"])
    monkeypatch.setattr(d, "_smtp_rcpt", lambda mx, addr, to: (250, "ok"))  # accepts all
    v = d.verify_email("real@custom.com", do_smtp=True)
    assert v.status == "risky"
    assert v.catch_all is True


def test_rcpt_accept_non_catchall_is_deliverable(monkeypatch):
    monkeypatch.setattr(d, "mx_hosts", lambda dom, timeout=5.0: ["mail.custom.com"])

    def fake_rcpt(mx, addr, to):
        return (550, "user unknown") if addr.startswith("no-such-mailbox") else (250, "ok")

    monkeypatch.setattr(d, "_smtp_rcpt", fake_rcpt)
    v = d.verify_email("real@custom.com", do_smtp=True)
    assert v.status == "deliverable"


def test_rcpt_reject_non_catchall_is_undeliverable(monkeypatch):
    monkeypatch.setattr(d, "mx_hosts", lambda dom, timeout=5.0: ["mail.custom.com"])
    monkeypatch.setattr(d, "_smtp_rcpt", lambda mx, addr, to: (550, "user unknown"))  # rejects all
    v = d.verify_email("ghost@custom.com", do_smtp=True)
    assert v.status == "undeliverable"


def test_probe_blocked_is_unknown(monkeypatch):
    monkeypatch.setattr(d, "mx_hosts", lambda dom, timeout=5.0: ["mail.custom.com"])
    monkeypatch.setattr(d, "_smtp_rcpt", lambda mx, addr, to: None)  # blocked
    v = d.verify_email("real@custom.com", do_smtp=True)
    assert v.status == "unknown"


def test_keep_policy_default_vs_strict():
    keep_d = d.Verdict("a@b.com", "deliverable")
    keep_r = d.Verdict("a@b.com", "risky")
    keep_u = d.Verdict("a@b.com", "unknown")
    drop_x = d.Verdict("a@b.com", "undeliverable")
    drop_i = d.Verdict("a@b.com", "invalid")
    assert keep_d.keep() and keep_r.keep() and keep_u.keep()
    assert not drop_x.keep() and not drop_i.keep()
    # strict drops unknown too
    assert keep_d.keep(strict=True) and keep_r.keep(strict=True)
    assert not keep_u.keep(strict=True)


def test_csv_filter_drops_bounces(monkeypatch, tmp_path):
    monkeypatch.setattr(
        d,
        "verify_email",
        lambda email, **k: d.Verdict(email, "undeliverable" if "bad" in email else "deliverable"),
    )
    src = tmp_path / "in.csv"
    with src.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["name", "email"])
        w.writeheader()
        w.writerow({"name": "Good", "email": "good@x.com"})
        w.writerow({"name": "Bad", "email": "bad@y.com"})
    out = tmp_path / "out.csv"
    d._run_csv(str(src), str(out), email_col="email", strict=False, do_smtp=False)
    with out.open(newline="") as f:
        kept = list(csv.DictReader(f))
    assert [r["name"] for r in kept] == ["Good"]
    assert kept[0]["deliverability"] == "deliverable"


# A 5xx that rejects the PROBE (residential-IP blocklist, auth required, relay
# denied) says nothing about the recipient. Scoring it "undeliverable" would
# quietly discard live leads, so it must degrade to "unknown".
def test_blocklisted_probe_is_unknown_not_undeliverable(monkeypatch):
    monkeypatch.setattr(d, "mx_hosts", lambda dom, timeout=5.0: ["mail.custom.com"])
    blocked = (530, "5.3.0 recipient declines mail see http://www.spamhaus.org/query/ip/1.2.3.4")
    monkeypatch.setattr(d, "_smtp_rcpt", lambda mx, addr, to: blocked)
    v = d.verify_email("real@custom.com", do_smtp=True)
    assert v.status == "unknown"
    assert v.keep() is True


def test_relay_denied_is_unknown(monkeypatch):
    monkeypatch.setattr(d, "mx_hosts", lambda dom, timeout=5.0: ["mail.custom.com"])
    monkeypatch.setattr(d, "_smtp_rcpt", lambda mx, addr, to: (554, "5.7.1 relay access denied"))
    assert d.verify_email("real@custom.com", do_smtp=True).status == "unknown"


def test_real_mailbox_reject_still_undeliverable(monkeypatch):
    monkeypatch.setattr(d, "mx_hosts", lambda dom, timeout=5.0: ["mail.custom.com"])

    def fake_rcpt(mx, addr, to):
        # Catch-all control is rejected too, so RCPT verdicts are meaningful.
        return (550, "5.1.1 recipient address rejected: user unknown")

    monkeypatch.setattr(d, "_smtp_rcpt", fake_rcpt)
    assert d.verify_email("ghost@custom.com", do_smtp=True).status == "undeliverable"


def test_mx_lookup_retries_public_resolvers(monkeypatch):
    """A system-resolver timeout must not become a false 'unknown'."""
    d._mx_cache.clear()
    calls = []

    class FakeAnswer:
        preference = 10
        exchange = "aspmx.l.google.com."

    class FakeResolver:
        def __init__(self):
            self.nameservers = ["75.75.75.75"]
            self.lifetime = self.timeout = 5.0

        def resolve(self, domain, rtype):
            calls.append(list(self.nameservers))
            if len(calls) == 1:
                raise d._dnsexc.Timeout()
            return [FakeAnswer()]

    monkeypatch.setattr(d._dnsresolver, "Resolver", FakeResolver)
    assert d.mx_hosts("flaky.com") == ["aspmx.l.google.com"]
    assert len(calls) == 2 and calls[1] == ["8.8.8.8", "8.8.4.4"]
    d._mx_cache.clear()
