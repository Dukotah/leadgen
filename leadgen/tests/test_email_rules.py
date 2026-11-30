"""Offline email decency rules (leadgen.email_rules)."""

from leadgen.email_rules import (
    belongs_to_business,
    is_blocked_tld,
    reg_domain,
    reject_reason,
    site_domain,
)


def test_blocked_tlds():
    assert is_blocked_tld("clerk@example-city.gov")
    assert is_blocked_tld("prof@example-university.edu")
    assert not is_blocked_tld("owner@acme.com")


def test_domains():
    assert reg_domain("www.shop.acme.co.uk") == "co.uk"  # conservative: errs toward reject
    assert reg_domain("mail.acme.com") == "acme.com"
    assert site_domain("https://www.acme.com/contact") == "acme.com"
    assert site_domain("") == ""


def test_wrong_organization_rule():
    assert belongs_to_business("info@acme.com", "https://www.acme.com")
    assert belongs_to_business("bob@gmail.com", "https://www.acme.com")  # freemail exempt
    assert not belongs_to_business("hello@webdesignagency.com", "https://www.acme.com")
    assert belongs_to_business("info@anything.com", "")  # no site to compare against
    assert not belongs_to_business("", "https://acme.com")


def test_reject_reason_strings():
    assert reject_reason("info@acme.com", "https://acme.com") == ""
    assert "blocked TLD" in reject_reason("x@town.gov", "")
    assert "wrong organization" in reject_reason("x@agency.com", "https://acme.com")
    assert reject_reason("", "") == "no email"
