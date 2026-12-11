"""The agent toolkit (leadgen.agent): plain functions, JSON-safe, offline here."""

import json

import pytest

import leadgen
import leadgen.deliverability as deliverability
import leadgen.pipeline as pipeline
from leadgen import agent, audit, net

_FAKE = [
    {"name": "Coastal Cafe", "category": "restaurant", "website": "http://coastalcafe.example",
     "phone": "707-555-0101", "email": "", "city": "Boulder", "state": "CO", "zip": "80302",
     "brand": "", "lat": 40.0, "lon": -105.2, "source": "overture", "source_id": "ov-1", "source_url": ""},
    {"name": "Summit Plumbing", "category": "plumber", "website": "", "phone": "707-555-0102",
     "email": "info@summitplumbing.example", "city": "Austin", "state": "TX", "zip": "78705",
     "brand": "", "lat": 30.2, "lon": -97.7, "source": "overture", "source_id": "ov-2", "source_url": ""},
]  # fmt: skip


def _fake_enrich(rec, ctx):
    if rec.get("website"):
        rec["audit"] = {"reachable": True, "https": rec["website"].startswith("https"), "mobile_viewport": True, "builder": "",
                        "load_ms": 800, "html": "<html><title>SECRET</title></html>"}  # fmt: skip
    return rec


@pytest.fixture(autouse=True)
def _offline(tmp_path, monkeypatch):
    agent.use_data_dir(tmp_path / "data")
    monkeypatch.setattr(pipeline, "overture_collect", lambda *a, **k: [dict(r) for r in _FAKE])
    monkeypatch.setattr(leadgen.get_vertical("web_design"), "enrich_fn", _fake_enrich)
    monkeypatch.setattr(deliverability, "mx_hosts", lambda dom, timeout=5.0: ["mx.test"])
    yield


def _json_safe(d):
    json.dumps(d, allow_nan=False)
    return d


def test_discovery_tools():
    lt = _json_safe(agent.list_lead_types())
    assert lt["lead_types"][0]["key"] == "web_design" and lt["lead_types"][0]["default"]
    assert all(set(x) >= {"key", "label", "description"} for x in lt["lead_types"])
    src = _json_safe(agent.list_sources())
    assert [s["key"] for s in src["sources"]] == list(agent.SOURCES)
    assert "plumber" in src["business_type_examples"]
    cols = _json_safe(agent.output_columns())
    keys = {c["key"] for c in cols["columns"]}
    assert {"id", "fingerprint", "email_status", "qualified"} <= keys
    assert agent.about()["version"] == leadgen.__version__


def test_find_leads_returns_shaped_rows_files_and_history():
    out = _json_safe(agent.find_leads("austin_tx", business_types="plumber, cafe", max_leads=10))
    assert out["ok"] and out["run_id"] == 1
    assert out["stats"]["total"] == 2 and out["leads_returned"] == 2
    names = {r["name"] for r in out["leads"]}
    assert names == {"Coastal Cafe", "Summit Plumbing"}
    assert "SECRET" not in json.dumps(out)  # never the homepage HTML
    assert set(out["files"]) == {"csv", "xlsx", "json", "vcf"}
    assert out["files"]["csv"].endswith("_crm.csv")
    plumber = next(r for r in out["leads"] if r["name"] == "Summit Plumbing")
    assert (
        plumber["email"] == "info@summitplumbing.example" and plumber["email_status"] == "unknown"
    )
    assert plumber["id"] == "overture:ov-2"
    runs = agent.list_runs()
    assert runs["runs"][0]["run_id"] == 1 and runs["runs"][0]["business_types"] == [
        "plumber",
        "cafe",
    ]
    again = agent.get_run(1, max_leads=1)
    assert len(again["leads"]) == 1 and again["stats"]["total"] == 2


def test_find_leads_caps_rows_but_saves_everything():
    out = agent.find_leads("austin_tx", max_leads=1)
    assert out["leads_returned"] == 1 and out["leads_total"] == 2
    assert agent.get_run(out["run_id"])["stats"]["total"] == 2


def test_find_leads_validates_input():
    with pytest.raises(ValueError, match="unknown source"):
        agent.find_leads("austin_tx", sources=["bogus"])
    with pytest.raises(ValueError, match="quality"):
        agent.find_leads("austin_tx", quality="loose")
    with pytest.raises(ValueError, match="Unknown lead type"):
        agent.find_leads("austin_tx", lead_type="nope")
    with pytest.raises(ValueError):
        agent.find_leads("")
    with pytest.raises(ValueError):
        agent.get_run(999)


def test_exclude_names_drops_known_customers():
    out = agent.find_leads("austin_tx", exclude_names=["Summit Plumbing"])
    assert [r["name"] for r in out["leads"]] == ["Coastal Cafe"]


def test_score_businesses_takes_plain_dicts(monkeypatch):
    monkeypatch.setattr(
        pipeline, "resolve_market", lambda m: pytest.fail("no area lookup expected")
    )
    out = _json_safe(agent.score_businesses([
        {"name": "Acme Plumbing", "phone": "707-555-0100", "email": "info@acmeplumbing.example"},
        {"name": "Good Cafe", "website": "https://goodcafe.example", "extra": "ignored"},
        {"nope": "no name"},
    ]))  # fmt: skip
    assert out["businesses_in"] == 2 and out["ok"]
    assert [r["name"] for r in out["leads"]] == ["Acme Plumbing"]  # the cafe's site is fine
    assert out["leads"][0]["email"] == "info@acmeplumbing.example"
    with pytest.raises(ValueError):
        agent.score_businesses([])
    with pytest.raises(ValueError):
        agent.score_businesses([{"name": ""}])


def test_audit_website_reports_signals_and_extractor_facts(monkeypatch):
    class R:
        status_code, is_redirect, url = 200, False, "https://acme.example/"
        headers = {}
        text = ('<html><head><title>Acme Plumbing</title><meta name="viewport" content="x">'
                '<script type="application/ld+json">{"@type":"Plumber","openingHours":["Mo-Fr 08:00-17:00"]}</script>'
                '</head><body><p>Jane Doe, Owner</p><a href="https://www.facebook.com/acme">fb</a></body></html>')  # fmt: skip

    monkeypatch.setattr(net, "_resolve", lambda h: ["93.184.216.34"])
    monkeypatch.setattr(audit.requests, "get", lambda *a, **k: R())
    out = _json_safe(agent.audit_website("acme.example"))
    assert (
        out["reachable"]
        and out["https"]
        and out["mobile_viewport"]
        and out["title"] == "Acme Plumbing"
    )
    assert out["facts"]["owner_name"] == "Jane Doe" and out["facts"]["facebook"]
    assert out["facts"]["hours"].startswith("Mon-Fri")
    assert "SECRET" not in json.dumps(out) and "html" not in out["facts"]


def test_audit_website_refuses_private_addresses():
    out = agent.audit_website("http://192.168.1.1/")
    assert out["reachable"] is False and any("public" in n for n in out["notes"])
    with pytest.raises(ValueError):
        agent.audit_website("")


def test_verify_email_rules_then_mx():
    assert agent.verify_email("clerk@example-city.gov")["status"] == "rejected"
    wrong = agent.verify_email("hi@agency.example", website="https://acme.example")
    assert wrong["status"] == "rejected" and "wrong organization" in wrong["reason"]
    ok = agent.verify_email("info@acme.example", website="https://acme.example")
    assert ok["status"] == "unknown" and ok["sendable"] and ok["checked_by"] == "mx-only"
    many = agent.verify_emails(
        [
            "a@b.example",
            {"email": "x@town.gov"},
            {"email": "c@d.example", "website": "https://d.example"},
        ]
    )
    assert many["sendable"] == 2 and len(many["results"]) == 3
    with pytest.raises(ValueError):
        agent.verify_email("")


def test_sample_run_is_offline_and_marks_emails_unverified(monkeypatch):
    monkeypatch.setattr(pipeline, "overture_collect", lambda *a, **k: pytest.fail("network"))
    from leadgen.verticals._common import audit_enrich

    monkeypatch.setattr(leadgen.get_vertical("web_design"), "enrich_fn", audit_enrich)
    out = _json_safe(agent.sample_run(max_leads=3))
    assert out["leads_total"] == 4 and out["leads_returned"] == 3
    assert all(r["email_status"] in ("unverified", "", None) for r in out["leads"])


def test_check_sources_shape(monkeypatch):
    monkeypatch.setattr(agent, "check_connectivity", lambda: {"results": [], "summary": "fine"})
    assert agent.check_sources() == {"results": [], "summary": "fine", "ok": True}


def test_agent_runs_show_up_in_the_desktop_app_history(tmp_path):
    pytest.importorskip("flask")
    from leadgen.gui.app import create_app

    agent.find_leads("austin_tx")
    client = create_app(tmp_path / "data").test_client()
    hist = client.get("/history").get_json()
    assert len(hist) == 1 and hist[0]["market"] == "austin_tx"
    assert client.get("/download/csv/1").status_code == 200
