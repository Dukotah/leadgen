"""
Lead Engine's local web app: a Flask server the desktop window (or your browser)
talks to. Everything runs on this machine; nothing is sent anywhere except the
public data sources you ask it to read.

``create_app(data_dir)`` builds the app; ``leadgen.gui.launch`` serves it.

Because this server controls a tool that makes network requests and writes files,
it is deliberately strict about who may talk to it (see ``_guard``): a web page you
happen to have open must not be able to start a run, and a hostile DNS name that
points at 127.0.0.1 must not be able to read your results.
"""

from __future__ import annotations

import math
import os
import re
import secrets
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

from flask import Flask, Response, jsonify, render_template_string, request, send_file

from .. import (
    all_verticals,
    appdata,
    audit,
    exporters,
    get_vertical,
    run_pipeline,
)
from .. import categories as cats
from .._version import __version__
from ..diagnostics import check_connectivity, explain_empty_result, friendly_error
from ..export import enriched_columns
from ..geo import MARKETS
from ..net import is_public_url
from ..pipeline import RunCancelled, last_outputs, load_crm_names
from ..store import RunStore
from .jobs import Busy, Job, JobManager

GUI_SOURCES = ("overture", "osm", "socrata", "npi", "foursquare")
QUALITY_MODES = ("balanced", "strict", "all")
MAX_PREVIEW_ROWS = 1000
MAX_STORED_ROWS = 5000
KEEP_RUNS = 50
MAX_UPLOAD_CHARS = 5_000_000
DOWNLOAD_KINDS = ("csv", "xlsx", "json", "vcf")

# Columns shown in the results table by default (when the vertical has them); the
# column picker still reaches every column.
DEFAULT_VISIBLE = (
    "tier",
    "score",
    "name",
    "city",
    "phone",
    "email",
    "email_status",
    "website",
    "why",
)

# Friendlier headings for the on-screen table. The downloaded CSV keeps the stable,
# machine-readable headers a CRM import maps against (see docs/CRM_HANDOFF.md).
DISPLAY_TITLES = {
    "id": "ID",
    "fingerprint": "Fingerprint",
    "source_id": "Source ID",
    "email_status": "Email check",
    "email_reason": "Email check detail",
    "email_rejected": "Removed email",
    "qualified": "Qualified",
    "qualify_reason": "Why it qualified",
    "owner_name": "Owner",
    "owner_title": "Owner title",
    "facebook": "Facebook",
    "instagram": "Instagram",
    "linkedin": "LinkedIn",
    "twitter": "Twitter / X",
    "youtube": "YouTube",
    "site_reachable": "Site reachable",
    "has_https": "HTTPS",
    "mobile_friendly": "Mobile-friendly",
    "site_platform": "Site platform",
    "load_ms": "Load (ms)",
    "a11y_score": "Accessibility score",
    "a11y_violations": "Accessibility issues",
    "a11y_severity": "Accessibility severity",
    "a11y_top_issues": "Top accessibility issues",
}


def display_columns(columns: list[tuple[str, str]]) -> list[tuple[str, str]]:
    return [(DISPLAY_TITLES.get(key, header), key) for header, key in columns]


_INDEX_HTML: str | None = None


def _index_html() -> str:
    global _INDEX_HTML
    if _INDEX_HTML is None:
        _INDEX_HTML = Path(__file__).with_name("index.html").read_text(encoding="utf-8")
    return _INDEX_HTML


# ───────────────────────────── request validation ─────────────────────────────
def _clamp_int(value: object, default: int, lo: int, hi: int) -> int:
    try:
        n = int(float(str(value)))
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, n))


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (s or "").lower()).strip("_")[:40]


def parse_params(raw: object) -> dict:
    """Validate and normalise a run request. Raises ValueError with a message that
    is safe and useful to show to the person."""
    if not isinstance(raw, dict):
        raise ValueError("That request was not understood.")
    vertical = str(raw.get("vertical") or "")
    try:
        get_vertical(vertical)
    except KeyError:
        raise ValueError("Pick what kind of leads to find.") from None
    demo = bool(raw.get("demo"))
    market = str(raw.get("market") or "").strip()[:200]
    own_list = str(raw.get("own_list") or "")[:MAX_UPLOAD_CHARS]
    if not demo and not market and not own_list.strip():
        raise ValueError("Type an area to search, or click “Try a sample”.")

    sources = [s for s in (raw.get("sources") or []) if s in GUI_SOURCES]
    if not demo and not own_list.strip() and not sources:
        raise ValueError("Leave at least one data source ticked.")
    quality = str(raw.get("quality") or "balanced")
    if quality not in QUALITY_MODES:
        quality = "balanced"
    urls: list[str] = []
    for line in str(raw.get("competitor_urls") or "").splitlines():
        line = line.strip()
        if line and len(urls) < 20:
            urls.append(line[:500])
    return {
        "vertical": vertical,
        "demo": demo,
        "market": market,
        "sources": sources or ["overture"],
        "categories": cats.normalize_keywords(raw.get("categories")),
        "enrich": bool(raw.get("enrich", True)),
        "enrich_cap": _clamp_int(raw.get("enrich_cap"), 150, 0, 5000),
        "limit": _clamp_int(raw.get("limit"), 0, 0, 50000) or None,
        "quality": quality,
        "verify_emails": bool(raw.get("verify_emails", True)),
        "contact": str(raw.get("contact") or "")[:120],
        "competitor_urls": urls,
        "crm_csv": str(raw.get("crm_csv") or "")[:MAX_UPLOAD_CHARS],
        "own_list": own_list,
    }


def _jsonable(v: object) -> object:
    if v is None or isinstance(v, (str, int, bool)):
        return v
    if isinstance(v, float):
        return None if math.isnan(v) or math.isinf(v) else v
    if isinstance(v, (list, tuple, set)):
        return "; ".join(str(x) for x in v)
    return str(v)


def project(leads: list[dict], columns: list[tuple[str, str]]) -> list[dict]:
    """Only the displayed columns, JSON-safe. A lead record also carries the whole
    homepage HTML it was audited from; that must never travel to the browser."""
    keys = [k for _, k in columns]
    return [{k: _jsonable(r.get(k)) for k in keys} for r in leads]


def tier_counts(leads: list[dict]) -> dict:
    n = {"A": 0, "B": 0, "C": 0}
    for r in leads:
        t = r.get("tier", "C")
        n[t] = n.get(t, 0) + 1
    emails = sum(1 for r in leads if str(r.get("email") or "").strip())
    return {"total": len(leads), "emails": emails, **n}


def default_visible(columns: list[tuple[str, str]]) -> list[str]:
    keys = [k for _, k in columns]
    chosen = [k for k in DEFAULT_VISIBLE if k in keys]
    return chosen if len(chosen) >= 5 else keys[:9]


# ───────────────────────────── the app ───────────────────────────────────────
def create_app(data_dir: str | Path | None = None) -> Flask:
    root = appdata.ensure_dirs(Path(data_dir) if data_dir else None)
    state = SimpleNamespace(
        root=root,
        exports=appdata.exports_dir(root),
        uploads=root / "uploads",
        store=RunStore(appdata.history_path(root)),
        jobs=JobManager(),
    )
    state.uploads.mkdir(parents=True, exist_ok=True)

    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 12 * 1024 * 1024
    app.extensions["leadgen"] = state

    allowed_hosts = {"127.0.0.1", "localhost", "::1"}
    allowed_hosts |= {
        h.strip().lower()
        for h in os.environ.get("LEADGEN_ALLOWED_HOSTS", "").split(",")
        if h.strip()
    }

    # ── who may talk to us ───────────────────────────────────────────────────
    @app.before_request
    def _guard():
        host = (urlsplit("//" + request.host).hostname or "").lower()
        if host not in allowed_hosts:
            # DNS rebinding: a hostile name that resolves to this machine.
            return Response("Blocked: unexpected Host header.", status=403)
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return None
        # State-changing requests must come from our own page. The custom header
        # cannot be sent cross-site without a CORS preflight we never grant, and
        # the browser tells us when a request is cross-site.
        if request.headers.get("X-Leadgen") != "1":
            return jsonify({"error": "Blocked: not from the Lead Engine page."}), 403
        origin = request.headers.get("Origin")
        if origin and urlsplit(origin).netloc.lower() != request.host.lower():
            return jsonify({"error": "Blocked: cross-site request."}), 403
        site = request.headers.get("Sec-Fetch-Site")
        if site and site not in ("same-origin", "none"):
            return jsonify({"error": "Blocked: cross-site request."}), 403
        return None

    @app.after_request
    def _headers(resp: Response) -> Response:
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "no-referrer"
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self' 'unsafe-inline'; "
            "style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; "
            "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        )
        return resp

    # ── pages and small endpoints ────────────────────────────────────────────
    @app.get("/")
    def index():
        verts = [
            {
                "key": k,
                "label": v.label,
                "description": v.description,
                "competitor_input": v.competitor_input,
                "default_sources": ["osm"]
                if not v.overture_categories and v.osm_tags
                else ["overture"],
            }
            # The flagship search first, the rest alphabetically by what people read.
            for k, v in sorted(
                all_verticals().items(), key=lambda kv: (kv[0] != "web_design", kv[1].label.lower())
            )
        ]
        return render_template_string(
            _index_html(),
            verticals=verts,
            markets=sorted(MARKETS.keys()),
            suggestions=list(cats.SUGGESTIONS),
            version=__version__,
            exports_path=str(state.exports),
        )

    @app.get("/health")
    def health():
        return jsonify({"ok": True, "version": __version__})

    @app.get("/check")
    def check():
        """Connectivity self-check: probe every data source, plain-English status."""
        return jsonify(check_connectivity())

    # ── runs ─────────────────────────────────────────────────────────────────
    @app.post("/run")
    def start_run():
        try:
            params = parse_params(request.get_json(silent=True))
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
        try:
            job = state.jobs.start(_run_job, state, params)
        except Busy:
            return jsonify({"error": "A search is already running. Wait for it or cancel it."}), 409
        return jsonify({"job_id": job.id})

    @app.post("/cancel/<jid>")
    def cancel(jid: str):
        job = state.jobs.get(jid)
        if not job:
            return jsonify({"error": "unknown job"}), 404
        job.request_cancel()
        return jsonify({"ok": True})

    @app.get("/progress/<jid>")
    def progress(jid: str):
        job = state.jobs.get(jid)
        if not job:
            return jsonify({"error": "unknown job"}), 404
        ok = job.done and not job.error and not job.cancelled
        return jsonify(
            {
                "log": job.lines,
                "done": job.done,
                "error": job.error,
                "notice": job.notice,
                "cancelled": job.cancelled,
                "stats": job.stats,
                "files": job.files,
                "run_id": job.run_id,
                "leads": job.leads if ok else None,
                "columns": job.columns,
                "default_visible": job.default_visible,
            }
        )

    # ── history ──────────────────────────────────────────────────────────────
    @app.get("/history")
    def history():
        out = []
        for row in state.store.list_summaries(KEEP_RUNS):
            m = row["meta"]
            out.append(
                {
                    "id": row["id"],
                    "when": row["when"],
                    "label": m.get("vertical_label", ""),
                    "market": m.get("market", ""),
                    "categories": m.get("categories", []),
                    "stats": m.get("stats", {}),
                    "files": m.get("files", {}),
                }
            )
        return jsonify(out)

    @app.get("/history/<int:rid>")
    def history_one(rid: int):
        run = state.store.get_run(rid)
        if not run:
            return jsonify({"error": "That run is no longer available."}), 404
        m = run["meta"]
        return jsonify(
            {
                "meta": {
                    k: m.get(k)
                    for k in ("vertical_label", "market", "categories", "stats", "files", "when")
                },
                "leads": run["leads"][:MAX_PREVIEW_ROWS],
                "columns": m.get("columns", []),
                "default_visible": m.get("default_visible"),
                "run_id": rid,
            }
        )

    @app.delete("/history/<int:rid>")
    def history_delete(rid: int):
        run = state.store.get_run(rid)
        if not run:
            return jsonify({"error": "unknown run"}), 404
        _delete_files(state, run["meta"].get("files") or {})
        state.store.delete_run(rid)
        return jsonify({"ok": True})

    # ── files ────────────────────────────────────────────────────────────────
    @app.get("/download/<kind>/<int:rid>")
    def download(kind: str, rid: int):
        if kind not in DOWNLOAD_KINDS:
            return "No such file", 404
        run = state.store.get_run(rid)
        name = ((run or {}).get("meta", {}).get("files") or {}).get(kind)
        path = _safe_export_path(state, name)
        if not path or not path.exists():
            return "That file is no longer on disk.", 404
        return send_file(path, as_attachment=True, download_name=path.name)

    @app.post("/open-folder")
    def open_folder():
        opened = appdata.open_folder(state.exports)
        return jsonify({"opened": opened, "path": str(state.exports)})

    return app


# ───────────────────────────── helpers ───────────────────────────────────────
def _safe_export_path(state: SimpleNamespace, name: object) -> Path | None:
    """A file inside the exports folder, or None. The name comes from our own
    database, but it is checked anyway: nothing outside exports/ is ever served."""
    if not isinstance(name, str) or not name:
        return None
    base = state.exports.resolve()
    path = (base / os.path.basename(name)).resolve()
    return path if base in path.parents else None


def _delete_files(state: SimpleNamespace, files: dict) -> None:
    for name in files.values():
        path = _safe_export_path(state, name)
        if path and path.exists():
            try:
                path.unlink()
            except OSError:
                pass


def _public_competitor_urls(urls: list[str], job: Job) -> list[str]:
    keep = []
    for u in urls:
        if is_public_url(u):
            keep.append(u)
        else:
            job.log(f"Skipped competitor page (not a public web address): {u[:80]}")
    return keep


def _run_job(job: Job, state: SimpleNamespace, params: dict) -> None:
    """Runs on a worker thread. Never raises: failures become job.error."""
    own_list_path: Path | None = None
    try:
        vertical = get_vertical(params["vertical"])
        demo = params["demo"]
        audit.set_contact(params["contact"])
        sources = tuple(params["sources"])
        override: dict = {}

        comp = vertical.competitor_input
        if comp and params["competitor_urls"]:
            urls = _public_competitor_urls(params["competitor_urls"], job)
            if urls:
                override[comp["config_key"]] = urls
                job.log(f"Using {len(urls)} competitor page(s) for suppression.")

        market = params["market"] or ("(demo)" if demo else "")
        if params["own_list"].strip() and not demo:
            own_list_path = state.uploads / f"own_list_{secrets.token_hex(6)}.csv"
            own_list_path.write_text(params["own_list"], encoding="utf-8")
            override["localfile_path"] = str(own_list_path)
            sources = ("localfile",)
            market = market or "(your list)"
            job.log("Scoring your own list instead of searching an area.")

        exclude = load_crm_names(params["crm_csv"], is_text=True) if params["crm_csv"] else None
        if exclude:
            job.log(f"Loaded {len(exclude)} company names from your CRM; will skip those.")

        wanted = params["categories"]
        stamp = datetime.now()
        stem_bits = [params["vertical"], _slug(market) or "run"] + (
            [_slug(wanted[0])] if wanted else []
        )
        stem = state.exports / ("_".join(b for b in stem_bits if b) + f"_{stamp:%Y%m%d_%H%M%S}")

        job.log(f"Vertical: {vertical.label}" + ("  (DEMO MODE)" if demo else ""))
        leads = run_pipeline(
            vertical,
            market,
            sources=sources,
            limit=params["limit"],
            enrich=params["enrich"],
            enrich_cap=params["enrich_cap"],
            out_stem=str(stem),
            config_override=override or None,
            exclude_names=exclude,
            demo=demo,
            categories=wanted or None,
            qualify=params["quality"] != "all",
            qualify_strict=params["quality"] == "strict",
            verify_emails=params["verify_emails"],
            cancel=job.cancel_event,
            log=job.log,
        )

        columns = enriched_columns(vertical.columns)
        outputs = last_outputs()
        files: dict[str, str] = {}
        if outputs:
            csv_path = Path(outputs[0])
            base = csv_path.name.removesuffix("_crm.csv")
            files = {"csv": csv_path.name, "xlsx": Path(outputs[1]).name}
            exporters.write_json(leads, columns, str(state.exports / f"{base}.json"))
            exporters.write_vcard(leads, str(state.exports / f"{base}.vcf"))
            files["json"], files["vcf"] = f"{base}.json", f"{base}.vcf"

        stats = tier_counts(leads)
        rows = project(leads[:MAX_STORED_ROWS], columns)
        visible = default_visible(columns)
        shown = display_columns(columns)
        job.files, job.stats, job.columns, job.default_visible = files, stats, shown, visible
        job.leads = rows[:MAX_PREVIEW_ROWS]

        if not leads:
            job.notice = explain_empty_result(market, sources, vertical.label)
            job.log(job.notice)
            return
        meta = {
            "vertical": params["vertical"],
            "vertical_label": vertical.label,
            "market": market or "(sample)",
            "categories": wanted,
            "sources": list(sources),
            "stats": stats,
            "files": files,
            "columns": shown,
            "default_visible": visible,
            "when": stamp.isoformat(timespec="seconds"),
            "total": len(leads),
            "demo": demo,
        }
        job.run_id = state.store.save_run(meta, rows)
        for old in state.store.prune(KEEP_RUNS):
            _delete_files(state, old.get("files") or {})
        job.log(f"Done. {len(leads)} leads. Saved to {state.exports}")
    except RunCancelled:
        job.cancelled = True
        job.notice = "Cancelled. Nothing was saved."
        job.log(job.notice)
    except Exception as e:
        raw = f"{type(e).__name__}: {e}"
        job.error = friendly_error(str(e)) or raw
        job.log(f"ERROR: {job.error}")
    finally:
        if own_list_path is not None:
            try:
                own_list_path.unlink()
            except OSError:
                pass
