"""Stable ids + fingerprints (leadgen.identity) — pure, offline."""

from leadgen.identity import business_id, fingerprint, stamp_identity


def test_durable_source_id_is_namespaced():
    assert business_id({"source": "overture", "source_id": "08f2a"}) == "overture:08f2a"
    assert business_id({"source": "osm", "source_id": "node/42"}) == "osm:node/42"
    assert business_id({"source": "npi", "source_id": "1234567890"}) == "npi:1234567890"


def test_fallback_key_uses_normalized_name_and_phone_digits():
    a = business_id({"source": "socrata", "name": "Acme Plumbing LLC", "phone": "(707) 555-0100"})
    b = business_id({"source": "localfile", "name": "acme plumbing", "phone": "+1 707 555 0100"})
    assert a == b == "k:acmeplumbing:17075550100"


def test_fingerprint_is_stable_and_ignores_formatting():
    a = fingerprint(
        {
            "name": "Acme Plumbing",
            "website": "https://www.acme.com/",
            "phone": "707-555-0100",
            "city": "Santa Rosa",
        }
    )
    b = fingerprint(
        {
            "name": "ACME Plumbing Inc",
            "website": "http://acme.com",
            "phone": "(707) 555 0100",
            "city": " santa rosa ",
        }
    )
    assert a == b and len(a) == 12


def test_fingerprint_differs_for_different_businesses():
    a = fingerprint({"name": "Acme Plumbing", "city": "Santa Rosa"})
    b = fingerprint({"name": "Acme Roofing", "city": "Santa Rosa"})
    assert a != b


def test_stamp_identity_writes_both_keys():
    rec = {"name": "Acme", "source": "osm", "source_id": "way/7", "phone": ""}
    stamp_identity(rec)
    assert rec["id"] == "osm:way/7" and len(rec["fingerprint"]) == 12
    assert stamp_identity(None) is None
