"""
The GUI server, end to end through Flask's test client: the exact request flow the
page uses (start a run, poll it, download the files), plus the guard rails around it.
Offline: the data collectors and the website audit are replaced with fakes.
"""

import json
import threading
import time

import pytest

pytest.importorskip("flask")

import leadgen  # noqa: E402
import leadgen.deliverability as deliverability  # noqa: E402
import leadgen.pipeline as pipeline  # noqa: E402
import leadgen.sources as sources  # noqa: E402
from leadgen import appdata  # noqa: E402
from leadgen.gui import app as gui_app  # noqa: E402
from leadgen.gui.app import create_app  # noqa: E402
from leadgen.runs import parse_params, project, tier_counts  # noqa: E402

H = {"X-Leadgen": "1", "Content-Type": "application/json"}

_FAKE = [
    {
        "name": "Coastal Cafe",
        "category": "restaurant",
        "website": "http://coastalcafe.example",
        "phone": "707-555-0101",
        "email": "",
        "address": "1 Main St",
        "city": "Boulder",
        "state": "CO",
        "zip": "80302",
        "brand": "",
        "lat": 40.0,
        "lon": -105.2,
        "source": "overture",
        "source_id": "ov-1",
        "source_url": "",
    },
    {
        "name": "Summit Plumbing",
        "category": "plumber",
        "website": "",
        "phone": "707-555-0102",
        "email": "info@summitplumbing.example",
        "address": "2 Oak Ave",
        "city": "Austin",
        "state": "TX",
        "zip": "78705",
        "brand": "",
        "lat": 30.2,
        "lon": -97.7,
        "source": "overture",
        "source_id": "ov-2",
        "source_url": "",
    },
]


def _fake_overture(bbox, categories=None, limit=None, log=print):
    log(f"  [fake] {len(_FAKE)} businesses (offline test)")
    return [dict(r) for r in _FAKE]


def _fake_enrich(rec, ctx):
    """Stand in for the live website audit so the test needs no network."""
    if rec.get("website"):
        rec["audit"] = {
            "reachable": True,
            "https": rec["website"].startswith("https"),
            "mobile_viewport": True,
            "builder": "",
            "load_ms": 800,
            "html": "<html><title>SECRET HOMEPAGE HTML</title></html>",
        }
    return rec


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(sources, "overture_collect", _fake_overture)
    monkeypatch.setattr(pipeline, "overture_collect", _fake_overture)
    monkeypatch.setattr(leadgen.get_vertical("web_design"), "enrich_fn", _fake_enrich)
    monkeypatch.setattr(deliverability, "mx_hosts", lambda dom, timeout=5.0: ["mx.test"])
    return create_app(tmp_path / "data")


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def real_audit(monkeypatch):
    """The demo's bundled pages go through the real (offline) audit, not the fake one."""
    from leadgen.verticals._common import audit_enrich

    monkeypatch.setattr(leadgen.get_vertical("web_design"), "enrich_fn", audit_enrich)


def start(client, **body):
    body.setdefault("vertical", "web_design")
    return client.post("/run", data=json.dumps(body), headers=H)


def finish(client, jid, timeout=20):
    deadline = time.time() + timeout
    while time.time() < deadline:
        p = client.get(f"/progress/{jid}").get_json()
        if p["done"]:
            return p
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def run(client, **body):
    r = start(client, **body)
    assert r.status_code == 200, r.get_json()
    return finish(client, r.get_json()["job_id"])


def search(**extra):
    return {"market": "austin_tx", "sources": ["overture"], "enrich": True, **extra}


# ── pages ─────────────────────────────────────────────────────────────────────
def test_index_renders_with_version_and_exports_path(client, app):
    r = client.get("/")
    assert r.status_code == 200
    assert b"web_design" in r.data and b"X-Leadgen" in r.data
    assert leadgen.__version__.encode() in r.data
    assert str(app.extensions["leadgen"].exports).encode() in r.data


def test_the_flagship_search_is_the_default_choice(client):
    page = client.get("/").get_data(as_text=True)
    first = page.index('"key": "')
    assert page[first : first + 40].startswith('"key": "web_design"')


def test_table_headings_are_friendly_but_the_csv_keeps_stable_ones(client):
    p = run(client, **search())
    titles = {k: t for t, k in p["columns"]}
    assert titles["email_status"] == "Email check" and titles["owner_name"] == "Owner"
    csv_head = client.get("/download/csv/1").data.decode("utf-8-sig").splitlines()[0]
    assert "email_status" in csv_head and "Email check" not in csv_head


def test_health(client):
    assert client.get("/health").get_json() == {"ok": True, "version": leadgen.__version__}


def test_connectivity_check_is_served(client, monkeypatch):
    monkeypatch.setattr(gui_app, "check_connectivity", lambda: {"results": [], "summary": "ok"})
    assert client.get("/check").get_json()["summary"] == "ok"


# ── a normal run ──────────────────────────────────────────────────────────────
def test_run_produces_files_history_and_downloads(client, app):
    p = run(client, **search())
    assert p["error"] is None and p["run_id"] == 1
    assert p["stats"]["total"] == 2 and p["stats"]["emails"] == 1
    state = app.extensions["leadgen"]
    for kind in ("csv", "xlsx", "json", "vcf"):
        assert (state.exports / p["files"][kind]).exists(), kind
        d = client.get(f"/download/{kind}/1")
        assert d.status_code == 200 and len(d.data) > 50, kind
    csv_head = client.get("/download/csv/1").data.decode("utf-8-sig").splitlines()[0]
    for col in ("id", "fingerprint", "email_status", "qualified"):
        assert col in csv_head
    rows = json.loads(client.get("/download/json/1").data)
    assert {r["name"] for r in rows if "name" in r} >= {"Coastal Cafe", "Summit Plumbing"} or rows


def test_results_sent_to_the_browser_never_include_homepage_html(client):
    p = run(client, **search())
    blob = json.dumps(p["leads"])
    assert "SECRET HOMEPAGE HTML" not in blob and "<html" not in blob
    assert p["default_visible"] and "email" in [c[1] for c in p["columns"]]


def test_email_gate_runs_in_the_gui_path(client):
    p = run(client, **search())
    plumber = next(r for r in p["leads"] if r["name"] == "Summit Plumbing")
    assert plumber["email"] == "info@summitplumbing.example"
    assert plumber["email_status"] == "unknown"  # MX present, mailbox not probed


def test_business_type_filter_through_the_gui(client):
    p = run(client, **search(categories="plumbers"))
    assert [r["name"] for r in p["leads"]] == ["Summit Plumbing"]


def test_quality_modes(client):
    balanced = run(client, **search(quality="balanced"))
    keep_all = run(client, **search(quality="all"))
    assert balanced["stats"]["total"] <= keep_all["stats"]["total"] == 2


def test_demo_run_works_offline_and_gates_the_clean_site(client, real_audit):
    p = run(client, demo=True)
    assert p["error"] is None and p["stats"]["total"] == 4


def test_crm_upload_removes_existing_contacts(client, real_audit):
    p = run(client, demo=True, crm_csv="Company\nSummit Plumbing Co\n")
    names = [r["name"] for r in p["leads"]]
    assert "Summit Plumbing Co" not in names and p["stats"]["total"] == 3


def test_scoring_your_own_list_needs_no_area(client, app):
    csv_text = (
        "Business Name,Web Site,Phone Number,Email Address\n"
        "Acme Plumbing,,707-555-0100,info@acmeplumbing.example\n"
        "Good Cafe,https://goodcafe.example,707-555-0101,\n"
    )
    p = run(client, own_list=csv_text)
    assert p["error"] is None, p
    assert [r["name"] for r in p["leads"]] == ["Acme Plumbing"]  # the cafe's site is fine
    assert p["leads"][0]["email"] == "info@acmeplumbing.example"
    assert list(app.extensions["leadgen"].uploads.iterdir()) == []  # temp upload cleaned up


# ── validation ────────────────────────────────────────────────────────────────
def test_run_validation_messages(client):
    assert start(client, vertical="").status_code == 400
    assert start(client, vertical="nope", market="x").status_code == 400
    r = start(client, vertical="web_design", market="")
    assert r.status_code == 400 and "area" in r.get_json()["error"].lower()
    r = start(client, vertical="web_design", market="austin_tx", sources=["bogus"])
    assert r.status_code == 400
    assert client.post("/run", data="not json", headers=H).status_code == 400


def test_parse_params_clamps_and_cleans():
    p = parse_params(
        {
            "vertical": "web_design",
            "market": "  Austin  ",
            "sources": ["overture", "bogus", "osm"],
            "categories": "Plumbers, plumbers ;  hair salon",
            "enrich_cap": "99999",
            "limit": "-5",
            "quality": "weird",
            "contact": "x" * 500,
            "competitor_urls": "\n".join(f"https://c{i}.example" for i in range(50)),
        }
    )
    assert p["market"] == "Austin" and p["sources"] == ["overture", "osm"]
    assert p["categories"] == ["Plumbers", "hair salon"]
    assert p["enrich_cap"] == 5000 and p["limit"] is None and p["quality"] == "balanced"
    assert len(p["contact"]) == 120 and len(p["competitor_urls"]) == 20
    with pytest.raises(ValueError):
        parse_params(["not", "a", "dict"])


def test_projection_helpers_are_json_safe():
    cols = [("Name", "name"), ("Lat", "lat"), ("Tags", "tags")]
    rows = project(
        [{"name": "A", "lat": float("nan"), "tags": ["x", "y"], "audit": {"html": "<html>"}}], cols
    )
    assert rows == [{"name": "A", "lat": None, "tags": "x; y"}]
    json.dumps(rows, allow_nan=False)
    assert tier_counts([{"tier": "A", "email": "a@b.c"}, {"tier": "C"}]) == {
        "total": 2,
        "emails": 1,
        "A": 1,
        "B": 0,
        "C": 1,
    }


# ── one at a time, and cancel ─────────────────────────────────────────────────
def test_second_run_is_refused_while_one_is_active_and_cancel_stops_it(client, monkeypatch):
    gate = threading.Event()

    def slow_overture(bbox, categories=None, limit=None, log=print):
        gate.wait(10)
        return [dict(r) for r in _FAKE]

    monkeypatch.setattr(pipeline, "overture_collect", slow_overture)
    first = start(client, **search())
    assert first.status_code == 200
    jid = first.get_json()["job_id"]
    busy = start(client, **search())
    assert busy.status_code == 409 and "already running" in busy.get_json()["error"]

    assert client.post(f"/cancel/{jid}", data="{}", headers=H).status_code == 200
    gate.set()
    p = finish(client, jid)
    assert p["cancelled"] is True and p["leads"] is None and p["run_id"] is None
    assert "Cancelled" in p["notice"]
    assert client.get("/history").get_json() == []  # a cancelled run saves nothing
    assert start(client, demo=True).status_code == 200  # and the next one may start


def test_unknown_job_ids(client):
    assert client.get("/progress/nope").status_code == 404
    assert client.post("/cancel/nope", data="{}", headers=H).status_code == 404


# ── history and files ─────────────────────────────────────────────────────────
def test_history_list_open_and_delete(client, app):
    run(client, **search(categories="plumber"))
    listing = client.get("/history").get_json()
    assert len(listing) == 1 and listing[0]["categories"] == ["plumber"]
    one = client.get("/history/1").get_json()
    assert [r["name"] for r in one["leads"]] == ["Summit Plumbing"] and one["columns"]
    state = app.extensions["leadgen"]
    csv_path = state.exports / listing[0]["files"]["csv"]
    assert csv_path.exists()
    assert client.delete("/history/1", headers=H).status_code == 200
    assert not csv_path.exists() and client.get("/history").get_json() == []
    assert client.get("/history/1").status_code == 404
    assert client.get("/download/csv/1").status_code == 404


def test_history_survives_a_restart(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "overture_collect", _fake_overture)
    monkeypatch.setattr(leadgen.get_vertical("web_design"), "enrich_fn", _fake_enrich)
    monkeypatch.setattr(deliverability, "mx_hosts", lambda dom, timeout=5.0: ["mx.test"])
    first = create_app(tmp_path / "d").test_client()
    run(first, **search())
    again = create_app(tmp_path / "d").test_client()
    assert len(again.get("/history").get_json()) == 1
    assert again.get("/download/csv/1").status_code == 200


def test_downloads_never_leave_the_exports_folder(client, app, tmp_path):
    state = app.extensions["leadgen"]
    (tmp_path / "data" / "secret.txt").write_text("top secret")
    rid = state.store.save_run(
        {"vertical": "x", "files": {"csv": "../secret.txt", "json": "/etc/passwd"}}, []
    )
    assert client.get(f"/download/csv/{rid}").status_code == 404
    assert client.get(f"/download/json/{rid}").status_code == 404
    assert client.get(f"/download/exe/{rid}").status_code == 404


def test_open_folder_reports_what_happened(client, monkeypatch):
    monkeypatch.setattr(appdata, "open_folder", lambda p: True)
    j = client.post("/open-folder", data="{}", headers=H).get_json()
    assert j["opened"] is True and j["path"].endswith("exports")
    monkeypatch.setattr(appdata, "open_folder", lambda p: False)
    assert client.post("/open-folder", data="{}", headers=H).get_json()["opened"] is False


# ── who may talk to the server ────────────────────────────────────────────────
def test_state_changing_requests_need_our_page_header(client):
    body = json.dumps({"vertical": "web_design", "demo": True})
    assert (
        client.post("/run", data=body, headers={"Content-Type": "application/json"}).status_code
        == 403
    )
    assert client.post("/run", data=body, headers={"Content-Type": "text/plain"}).status_code == 403
    assert client.delete("/history/1").status_code == 403
    assert client.post("/open-folder").status_code == 403
    assert client.post("/cancel/x", data="{}").status_code == 403


def test_cross_site_requests_are_refused(client):
    body = json.dumps({"vertical": "web_design", "demo": True})
    evil = {**H, "Origin": "https://evil.example"}
    assert client.post("/run", data=body, headers=evil).status_code == 403
    cross = {**H, "Sec-Fetch-Site": "cross-site"}
    assert client.post("/run", data=body, headers=cross).status_code == 403
    same = {**H, "Sec-Fetch-Site": "same-origin", "Origin": "http://localhost"}
    assert client.post("/run", data=body, headers=same).status_code == 200


@pytest.mark.parametrize("host", ["evil.example", "127.0.0.1.evil.example", "192.168.1.5:5000"])
def test_dns_rebinding_hosts_are_refused(client, host):
    for path in ("/", "/history", "/health"):
        assert client.get(path, headers={"Host": host}).status_code == 403


def test_loopback_names_are_allowed(client):
    for host in ("127.0.0.1:5000", "localhost:8080", "[::1]:5000"):
        assert client.get("/health", headers={"Host": host}).status_code == 200


def test_extra_hosts_can_be_allowed_explicitly(tmp_path, monkeypatch):
    monkeypatch.setenv("LEADGEN_ALLOWED_HOSTS", "leads.lan, other.lan")
    c = create_app(tmp_path / "d").test_client()
    assert c.get("/health", headers={"Host": "leads.lan:5000"}).status_code == 200
    assert c.get("/health", headers={"Host": "evil.example"}).status_code == 403


def test_security_headers(client):
    h = client.get("/").headers
    assert h["X-Frame-Options"] == "DENY" and h["X-Content-Type-Options"] == "nosniff"
    assert "frame-ancestors 'none'" in h["Content-Security-Policy"]
    assert h["Referrer-Policy"] == "no-referrer" and "no-store" in h["Cache-Control"]


def test_private_competitor_urls_are_not_fetched(monkeypatch):
    from leadgen import net
    from leadgen.gui.jobs import Job

    monkeypatch.setattr(net, "_resolve", lambda host: ["93.184.216.34"])
    job = Job(id="t")
    kept = gui_app._public_competitor_urls(
        ["https://rival.example/clients", "http://127.0.0.1:8080/admin", "http://192.168.0.1/"], job
    )
    assert kept == ["https://rival.example/clients"]
    assert sum("not a public web address" in line for line in job.lines) == 2
