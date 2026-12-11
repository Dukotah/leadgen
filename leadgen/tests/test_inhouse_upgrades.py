"""The four donated upgrades: contact-page crawl, email presence, SPF/DMARC, ledger."""

import pytest

from leadgen import contacts, ledger, mail_security, presence


class R:
    def __init__(self, text, status=200, url="", redirect_to=None):
        self.text, self.status_code, self.url = text, status, url
        self.is_redirect = bool(redirect_to)
        self.headers = {"Location": redirect_to} if redirect_to else {}


# ── contacts ──────────────────────────────────────────────────────────────────
HOME = (
    '<html><body><a href="/reach-us">Get in touch</a><a href="/services">Services</a>'
    '<a href="https://facebook.com/acme">fb</a></body></html>'
)


def test_candidate_urls_prefer_links_the_site_advertises_and_stay_on_host():
    urls = contacts.candidate_urls("https://acme.example", HOME)
    assert urls[0] == "https://acme.example/reach-us"
    assert "https://acme.example/contact" in urls and len(urls) <= contacts.MAX_PAGES
    assert not any("facebook" in u or "/services" in u for u in urls)


def test_crawl_finds_own_domain_email_and_a_titled_person():
    pages = {
        "https://acme.example/reach-us": R('<p>Email: <a href="mailto:office@acme.example">office@acme.example</a> '
                                           'or hello@webdesignagency.example</p>' + "<!-- -->" * 20, url="https://acme.example/reach-us"),
        "https://acme.example/about": R("<div>Our team</div><p>Jane Ruiz, Office Manager</p>" + "x" * 300,
                                        url="https://acme.example/about"),
    }  # fmt: skip
    res = contacts.crawl("https://acme.example", HOME, fetcher=lambda u: pages.get(u))
    assert res.emails == ["office@acme.example"]  # the agency's address is never attributed
    assert res.email_source == "https://acme.example/reach-us"
    assert (res.owner_name, res.owner_title) == ("Jane Ruiz", "Office Manager")
    assert res.owner_source == "https://acme.example/about"
    f = res.as_fields()
    assert f["owner_name"] == "Jane Ruiz" and f["email_source_url"].endswith("/reach-us")


def test_crawl_skips_parked_tiny_and_off_site_pages():
    pages = {
        "https://acme.example/contact": R(
            "This domain may be for sale " + "x" * 400, url="https://acme.example/contact"
        ),
        "https://acme.example/about": R("tiny"),
        "https://acme.example/team": R(
            "<p>Bob Smith, Owner</p>" + "x" * 300, url="https://parked.example/x"
        ),
    }
    res = contacts.crawl("https://acme.example", "", fetcher=lambda u: pages.get(u))
    assert res.pages == {} and res.owner_name == "" and res.emails == []
    assert contacts.crawl("", "").pages == {}


# ── presence ──────────────────────────────────────────────────────────────────
def test_presence_evidence_levels():
    pages = {"https://acme.example/": "<p>Write to info [at] acme [dot] example</p>"}
    assert (
        presence.assess("info@acme.example", "https://acme.example", pages, reachable=True)[0]
        == "published"
    )
    assert (
        presence.assess("INFO@acme.example", "https://acme.example", pages, reachable=True)[0]
        == "published"
    )
    pages2 = {"https://acme.example/": "<p>contact sales@acme.example</p>"}
    ev, why = presence.assess("jane@acme.example", "https://acme.example", pages2, reachable=True)
    assert ev == "domain_published" and "sales@acme.example" in why
    assert (
        presence.assess(
            "jane@acme.example", "https://acme.example", {"u": "<p>nothing</p>"}, reachable=True
        )[0]
        == "not_published"
    )
    assert (
        presence.assess("jane@acme.example", "https://acme.example", {}, reachable=False)[0]
        == "site_dead"
    )
    assert (
        presence.assess(
            "jane@acme.example",
            "https://acme.example",
            {"u": "This domain may be for sale"},
            reachable=True,
        )[0]
        == "site_dead"
    )
    assert (
        presence.assess("bob@gmail.com", "https://acme.example", {}, reachable=True)[0]
        == "consumer"
    )
    assert presence.assess("jane@acme.example", "", {}, reachable=None)[0] == "no_site"
    assert presence.assess("", "https://acme.example", {}, reachable=True) == ("", "")


def test_address_on_pages_handles_html_entities():
    assert presence.address_on_pages("a@b.example", {"p": "a&#64;b.example"}) == "p"
    assert presence.address_on_pages("a@b.example", {"p": "a@c.example"}) == ""


# ── mail security ─────────────────────────────────────────────────────────────
@pytest.mark.parametrize(
    "spf,dmarc,expected",
    [
        ("", "", "no_spf"),
        ("v=spf1 include:_spf.example -all", "", "dmarc_missing"),
        ("v=spf1 -all", "v=DMARC1; p=none; rua=mailto:x@example", "dmarc_none"),
        ("v=spf1 ~all", "v=DMARC1; p=quarantine", "spf_soft"),
        ("v=spf1 -all", "v=DMARC1; p=reject", "ok"),
    ],
)
def test_classify(spf, dmarc, expected):
    assert mail_security.classify(spf, dmarc) == expected


def test_check_domain_reads_txt_records_and_caches(monkeypatch):
    calls = []

    def fake_txt(name, timeout=5.0):
        calls.append(name)
        return {
            "acme.example": ["v=spf1 include:x -all", "google-site-verification=abc"],
            "_dmarc.acme.example": ["v=DMARC1; p=reject"],
        }.get(name, [])

    monkeypatch.setattr(mail_security, "_txt", fake_txt)
    mail_security.clear_cache()
    out = mail_security.check_domain("Acme.Example.")
    assert (
        out["mail_finding"] == "ok"
        and out["spf"].startswith("v=spf1")
        and out["dmarc"].startswith("v=DMARC1")
    )
    mail_security.check_domain("acme.example")
    assert calls == ["acme.example", "_dmarc.acme.example"]  # cached
    assert mail_security.check_domain("")["mail_finding"] == ""
    assert mail_security.check_domain("nowhere.example")["mail_finding"] == "no_spf"


def test_domain_for_lead_uses_the_website_not_a_gmail():
    assert (
        mail_security.domain_for_lead(
            {"website": "https://www.acme.example/x", "email": "a@gmail.com"}
        )
        == "acme.example"
    )
    assert mail_security.domain_for_lead({"website": "", "email": "a@gmail.com"}) == ""
    assert (
        mail_security.domain_for_lead({"website": "", "email": "a@acme.example"}) == "acme.example"
    )


# ── ledger ────────────────────────────────────────────────────────────────────
def test_identities_cover_every_key():
    ids = ledger.identities({"id": "overture:abc", "fingerprint": "0123456789ab", "name": "Acme Plumbing LLC",
                             "email": "Info@Acme.example", "phone": "(707) 555-0100", "owner_email": "jane@acme.example"})  # fmt: skip
    assert ("id", "overture:abc") in ids and ("fingerprint", "0123456789ab") in ids
    assert ("name", "acmeplumbing") in ids and ("email", "info@acme.example") in ids
    assert ("email", "jane@acme.example") in ids and ("phone", "17075550100") in ids
    assert ("id", "k:acme:1") not in ledger.identities(
        {"id": "k:acme:1"}
    )  # fallback ids are not durable


def test_ledger_seen_and_blocked_match_on_any_identity(tmp_path):
    lg = ledger.Ledger(tmp_path / "ledger.sqlite")
    assert lg.stats()["seen"] == 0
    lg.record_seen(
        [
            {
                "id": "overture:1",
                "name": "Acme Plumbing",
                "email": "info@acme.example",
                "phone": "707-555-0100",
            }
        ]
    )
    assert lg.seen({"name": "ACME Plumbing Inc"})  # name only
    assert lg.seen({"phone": "+1 707 555 0100"})  # phone only
    assert not lg.seen({"name": "Other Co"})
    assert not lg.blocked({"name": "Acme Plumbing"})  # seen is not blocked
    lg.block(emails=["Jane@Acme.example", "not-an-email"], reason="unsubscribed")
    assert lg.blocked({"name": "Different Name", "email": "jane@acme.example"})
    assert lg.reasons_for({"email": "jane@acme.example"}) == ["unsubscribed"]
    with pytest.raises(ValueError):
        lg.block(emails=["x@y.example"], reason="whatever")
    n = lg.block_csv(
        "Business,Email,Phone\nTown Bakery,hi@bakery.example,(707) 555-0199\n",
        is_text=True,
        reason="do_not_call",
    )
    assert n == 3 and lg.blocked({"phone": "7075550199"}) and lg.blocked({"name": "Town Bakery"})
    s = lg.stats()
    assert s["blocked"] >= 4 and s["seen"] == 4
    assert (
        lg.clear("seen") == 4
        and not lg.seen({"name": "Acme Plumbing"})
        and lg.blocked({"name": "Town Bakery"})
    )
    assert '"kind": "email"' in lg.export_json()
