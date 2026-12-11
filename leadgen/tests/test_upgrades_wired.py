"""The donated upgrades, wired: pipeline, run executor, CLI, agent, GUI."""

import json

import pytest

import leadgen.deliverability as deliverability
import leadgen.pipeline as pipeline
from leadgen import agent, contacts, get_vertical, mail_security, run_pipeline
from leadgen.runs import Workspace, execute_run, parse_params

SITE = "https://acme.example"
_FAKE = [
    {"name": "Acme Plumbing", "category": "plumber", "website": SITE, "phone": "707-555-0100", "email": "",
     "city": "Austin", "state": "TX", "zip": "78705", "brand": "", "lat": 30.2, "lon": -97.7,
     "source": "overture", "source_id": "ov-1", "source_url": ""},
    {"name": "Dead Site Diner", "category": "restaurant", "website": "https://dead.example", "phone": "707-555-0101",
     "email": "owner@dead.example", "city": "Austin", "state": "TX", "zip": "78705", "brand": "", "lat": 30.2,
     "lon": -97.7, "source": "overture", "source_id": "ov-2", "source_url": ""},
    {"name": "Blocked Bakery", "category": "bakery", "website": "", "phone": "707-555-0199", "email": "",
     "city": "Austin", "state": "TX", "zip": "", "brand": "", "lat": 30.2, "lon": -97.7,
     "source": "overture", "source_id": "ov-3", "source_url": ""},
]  # fmt: skip
ACME_HOME = "<html><head><title>Acme</title></head><body><p>Call us. Email: office@acme.example</p></body></html>"


def _fake_enrich(rec, ctx):
    site = rec.get("website") or ""
    if site == SITE:
        rec["audit"] = {"reachable": True, "https": False, "mobile_viewport": True, "builder": "",
                        "load_ms": 500, "html": ACME_HOME, "final_url": SITE + "/"}  # fmt: skip
    elif site:
        rec["audit"] = {"reachable": False, "https": True, "mobile_viewport": False, "builder": "", "load_ms": None,
                        "html": "", "final_url": "", "audit_notes": ["Timeout"]}  # fmt: skip
    return rec


@pytest.fixture(autouse=True)
def _offline(monkeypatch, tmp_path):
    monkeypatch.setattr(pipeline, "overture_collect", lambda *a, **k: [dict(r) for r in _FAKE])
    monkeypatch.setattr(get_vertical("web_design"), "enrich_fn", _fake_enrich)
    monkeypatch.setattr(get_vertical("email_security"), "enrich_fn", _fake_enrich)
    monkeypatch.setattr(deliverability, "mx_hosts", lambda dom, timeout=5.0: ["mx.test"])
    monkeypatch.setattr(
        mail_security,
        "_txt",
        lambda name, timeout=5.0: ["v=spf1 -all"] if name == "acme.example" else [],
    )
    mail_security.clear_cache()
    agent.use_data_dir(tmp_path / "data")


def _by_name(leads):
    return {r["name"]: r for r in leads}


# ── pipeline ──────────────────────────────────────────────────────────────────
def test_homepage_email_is_published_evidence_and_upgrades_the_verdict():
    leads = _by_name(run_pipeline(get_vertical("web_design"), "austin_tx", log=lambda *_: None))
    acme = leads["Acme Plumbing"]
    assert acme["email"] == "office@acme.example" and acme["email_source_url"] == SITE
    assert acme["email_evidence"] == "published" and acme["email_status"] == "deliverable"
    assert "published on the business's own site" in acme["email_reason"]
    dead = leads["Dead Site Diner"]
    assert dead["email_evidence"] == "site_dead" and dead["email_status"] == "risky"
    assert "_pages" not in acme and "_pages" not in dead


def test_mail_security_is_read_for_every_real_site():
    leads = _by_name(run_pipeline(get_vertical("web_design"), "austin_tx", log=lambda *_: None))
    assert (
        leads["Acme Plumbing"]["mail_finding"] == "dmarc_missing"
        and leads["Acme Plumbing"]["spf"] == "v=spf1 -all"
    )
    assert leads["Dead Site Diner"]["mail_finding"] == "no_spf"
    assert "mail_finding" not in leads["Blocked Bakery"]
    off = _by_name(
        run_pipeline(
            get_vertical("web_design"), "austin_tx", mail_security=False, log=lambda *_: None
        )
    )
    assert "mail_finding" not in off["Acme Plumbing"]


def test_deep_contacts_reads_more_pages_only_when_something_is_missing(monkeypatch):
    crawled = []

    def fake_crawl(site, home_html, **kw):
        crawled.append(site)
        res = contacts.ContactResult(pages={site + "/about": "<p>Jane Ruiz, Owner</p>"})
        res.owner_name, res.owner_title, res.owner_source = "Jane Ruiz", "Owner", site + "/about"
        return res

    monkeypatch.setattr(contacts, "crawl", fake_crawl)
    leads = _by_name(
        run_pipeline(
            get_vertical("web_design"), "austin_tx", deep_contacts=True, log=lambda *_: None
        )
    )
    assert crawled == [SITE]  # only the reachable real site; the dead one is skipped
    assert leads["Acme Plumbing"]["owner_name"] == "Jane Ruiz" and leads["Acme Plumbing"][
        "owner_source_url"
    ].endswith("/about")
    crawled.clear()
    run_pipeline(get_vertical("web_design"), "austin_tx", log=lambda *_: None)
    assert crawled == []  # off by default


def test_exclude_fn_drops_with_a_tally(capsys):
    msgs = []
    leads = run_pipeline(
        get_vertical("web_design"), "austin_tx",
        exclude_fn=lambda r: "blocked (do not contact)" if r["name"] == "Blocked Bakery" else None, log=msgs.append,
    )  # fmt: skip
    assert "Blocked Bakery" not in _by_name(leads)
    assert any("excluded 1 blocked (do not contact)" in m for m in msgs)


def test_email_security_vertical_keeps_spoofable_domains():
    v = get_vertical("email_security")
    leads = _by_name(run_pipeline(v, "austin_tx", log=lambda *_: None))
    assert set(leads) == {"Acme Plumbing", "Dead Site Diner"}  # the bakery has no domain
    assert leads["Dead Site Diner"]["tier"] == "A" and "NO SPF" in leads["Dead Site Diner"]["why"]
    assert (
        leads["Acme Plumbing"]["tier"] == "A"
        and leads["Acme Plumbing"]["confidence"] == "undeniable"
    )
    assert v.qualify({"mail_finding": "ok"}) == (False, "SPF and DMARC in place")
    assert v.qualify({"mail_finding": "spf_soft"}, strict=True)[0] is False
    assert v.qualify({"mail_finding": "spf_soft"})[0] is True


# ── run executor + ledger ─────────────────────────────────────────────────────
def test_runs_record_seen_and_can_exclude_them_and_honour_blocks(tmp_path):
    ws = Workspace.open(tmp_path / "ws")
    first = execute_run(
        parse_params({"vertical": "web_design", "market": "austin_tx", "sources": ["overture"]}), ws
    )
    assert first.stats["total"] == 3 and ws.ledger.stats()["seen"] > 0
    again = execute_run(
        parse_params(
            {
                "vertical": "web_design",
                "market": "austin_tx",
                "sources": ["overture"],
                "exclude_seen": True,
            }
        ),
        ws,
    )
    assert again.stats["total"] == 0 and again.notice  # everything was seen
    ws.ledger.clear("seen")
    dnc = "Email,Phone\n,707-555-0199\n"
    third = execute_run(
        parse_params(
            {
                "vertical": "web_design",
                "market": "austin_tx",
                "sources": ["overture"],
                "dnc_csv": dnc,
            }
        ),
        ws,
    )
    assert "Blocked Bakery" not in {r["name"] for r in third.rows} and third.stats["total"] == 2
    fourth = execute_run(
        parse_params({"vertical": "web_design", "market": "austin_tx", "sources": ["overture"]}), ws
    )
    assert "Blocked Bakery" not in {r["name"] for r in fourth.rows}  # blocks are permanent


def test_demo_runs_never_touch_the_ledger(tmp_path):
    ws = Workspace.open(tmp_path / "ws")
    execute_run(parse_params({"vertical": "web_design", "demo": True}), ws)
    assert ws.ledger.stats()["seen"] == 0


# ── CLI ───────────────────────────────────────────────────────────────────────
def test_cli_dnc_subcommand_and_exclude_seen(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("LEADGEN_DATA_DIR", str(tmp_path / "home"))
    from leadgen.__main__ import main

    assert main(["dnc", "add", "--emails", "owner@dead.example", "--reason", "unsubscribed"]) == 0
    assert "Added 1" in capsys.readouterr().out
    assert main(["dnc", "stats"]) == 0
    assert json.loads(capsys.readouterr().out)["blocked"] == 1
    out = tmp_path / "o"
    assert (
        main(
            [
                "--vertical",
                "web_design",
                "--market",
                "austin_tx",
                "--exclude-seen",
                "--quiet",
                "--print-json",
                "--out",
                str(out),
            ]
        )
        == 0
    )
    names = {r["name"] for r in json.loads(capsys.readouterr().out)}
    assert names == {"Acme Plumbing", "Blocked Bakery"}  # the unsubscribed diner is gone
    assert (
        main(
            [
                "--vertical",
                "web_design",
                "--market",
                "austin_tx",
                "--exclude-seen",
                "--quiet",
                "--print-json",
                "--out",
                str(out),
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out) == []  # second run: everything already seen
    assert main(["dnc", "clear", "--reason", "seen"]) == 0


# ── agent ─────────────────────────────────────────────────────────────────────
def test_agent_block_contacts_and_exclude_seen():
    r = agent.find_leads("austin_tx", max_leads=10)
    assert r["stats"]["total"] == 3
    assert agent.ledger_stats()["seen"] > 0
    blocked = agent.block_contacts(phones="707-555-0199", reason="do_not_call")
    assert blocked["added"] == 1
    again = agent.find_leads("austin_tx", max_leads=10, exclude_seen=True)
    assert again["stats"]["total"] == 0
    agent._workspace().ledger.clear("seen")
    fresh = agent.find_leads("austin_tx", max_leads=10)
    assert {x["name"] for x in fresh["leads"]} == {"Acme Plumbing", "Dead Site Diner"}
    with pytest.raises(ValueError):
        agent.block_contacts()
    with pytest.raises(ValueError):
        agent.block_contacts(emails="a@b.example", reason="nope")


def test_agent_audit_website_includes_mail_posture_and_deep_contacts(monkeypatch):
    from leadgen import audit, net

    class R:
        status_code, is_redirect, url, headers = 200, False, SITE + "/", {}
        text = ACME_HOME

    monkeypatch.setattr(net, "_resolve", lambda h: ["93.184.216.34"])
    monkeypatch.setattr(audit.requests, "get", lambda *a, **k: R())
    monkeypatch.setattr(contacts, "crawl", lambda site, html, **kw: contacts.ContactResult(
        pages={SITE + "/about": "x"}, emails=["office@acme.example"], email_source=SITE + "/about"))  # fmt: skip
    out = agent.audit_website(SITE, deep_contacts=True)
    assert (
        out["facts"]["mail_finding"] == "dmarc_missing" and out["facts"]["contact_pages_read"] == 1
    )
    assert out["facts"]["email"] == "office@acme.example"
    json.dumps(out, allow_nan=False)


def test_output_columns_document_the_new_fields():
    keys = {c["key"]: c["meaning"] for c in agent.output_columns()["columns"]}
    for k in (
        "email_evidence",
        "email_source_url",
        "owner_source_url",
        "mail_finding",
        "spf",
        "dmarc",
    ):
        assert k in keys, k
    assert "published" in keys["email_evidence"]


# ── GUI ───────────────────────────────────────────────────────────────────────
def test_gui_passes_the_new_switches_through(tmp_path):
    pytest.importorskip("flask")
    from leadgen.gui.app import create_app

    page = create_app(tmp_path / "g").test_client().get("/").get_data(as_text=True)
    for needle in (
        'id="deep_contacts"',
        'id="exclude_seen"',
        "deep_contacts:document",
        "exclude_seen:document",
        "email_evidence:{",
    ):
        assert needle in page, needle
    p = parse_params(
        {
            "vertical": "web_design",
            "market": "x",
            "sources": ["overture"],
            "deep_contacts": True,
            "exclude_seen": "1",
        }
    )
    assert p["deep_contacts"] is True and p["exclude_seen"] is True and p["mail_security"] is True
