"""The email gate inside the pipeline (pipeline._verify_emails) — offline."""

from leadgen import deliverability as d
from leadgen import pipeline


def _fake_verify(statuses):
    def verify_email(email, *, do_smtp=False, timeout=6.0):
        st = statuses.get(email, "unknown")
        return d.Verdict(email, st, f"fake:{st}", source="mx-only")

    return verify_email


def test_gate_moves_rejected_and_bouncing_addresses(monkeypatch):
    monkeypatch.setattr(
        d,
        "verify_email",
        _fake_verify(
            {
                "info@acme.com": "deliverable",
                "dead@acme.com": "undeliverable",
                "maybe@shop.com": "unknown",
            }
        ),
    )
    leads = [
        {"name": "Acme", "website": "https://acme.com", "email": "info@acme.com"},
        {"name": "Acme2", "website": "https://acme.com", "email": "dead@acme.com"},
        {"name": "Shop", "website": "", "email": "maybe@shop.com"},
        {"name": "Agency-fed", "website": "https://acme.com", "email": "hello@agency.com"},
        {"name": "Town", "website": "", "email": "clerk@town.gov"},
        {"name": "No email", "website": "https://x.com", "email": ""},
    ]
    pipeline._verify_emails(leads, smtp_probe=False, log=lambda *_: None)
    by = {r["name"]: r for r in leads}
    assert by["Acme"]["email"] == "info@acme.com" and by["Acme"]["email_status"] == "deliverable"
    assert by["Acme2"]["email"] == "" and by["Acme2"]["email_rejected"] == "dead@acme.com"
    assert by["Shop"]["email"] == "maybe@shop.com" and by["Shop"]["email_status"] == "unknown"
    assert (
        by["Agency-fed"]["email"] == "" and "wrong organization" in by["Agency-fed"]["email_reason"]
    )
    assert by["Town"]["email"] == "" and "blocked TLD" in by["Town"]["email_reason"]
    assert "email_status" not in by["No email"]


def test_smtp_probe_falls_back_when_unconfigured(monkeypatch):
    seen = {}

    def verify_email(email, *, do_smtp=False, timeout=6.0):
        seen["do_smtp"] = do_smtp
        return d.Verdict(email, "unknown", "x")

    monkeypatch.setattr(d, "verify_email", verify_email)
    monkeypatch.setattr(d, "smtp_probe_configured", lambda: False)
    msgs = []
    pipeline._verify_emails([{"email": "a@b.com", "website": ""}], smtp_probe=True, log=msgs.append)
    assert seen["do_smtp"] is False and any("falling back" in m for m in msgs)


def test_demo_run_marks_emails_unverified_without_network():
    from leadgen import get_vertical, run_pipeline

    leads = run_pipeline(
        get_vertical("web_design"), market="(demo)", demo=True, log=lambda *_: None
    )
    with_email = [r for r in leads if r.get("email")]
    assert all(r["email_status"] == "unverified" for r in with_email)
    assert all(r.get("id") and r.get("fingerprint") for r in leads)
