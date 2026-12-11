"""
Lead Engine's local web app: a Flask server the desktop window (or your browser)
talks to. Everything runs on this machine; nothing is sent anywhere except the
public data sources you ask it to read.

``create_app(data_dir)`` builds the app; ``leadgen.gui.launch`` serves it. The run
itself is ``leadgen.runs.execute_run``, shared with the command line and the agent
toolkit; this module only adds HTTP, polling and the guard rails around it.

Because this server controls a tool that makes network requests and writes files,
it is deliberately strict about who may talk to it (see ``_guard``): a web page you
happen to have open must not be able to start a run, and a hostile DNS name that
points at 127.0.0.1 must not be able to read your results.
"""

from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import urlsplit

from flask import Flask, Response, jsonify, render_template_string, request, send_file

from .. import all_verticals, appdata
from .. import categories as cats
from .._version import __version__
from ..diagnostics import check_connectivity, friendly_error
from ..geo import MARKETS
from ..pipeline import RunCancelled
from ..runs import (
    KEEP_RUNS,
    MAX_PREVIEW_ROWS,
    Workspace,
    execute_run,
    parse_params,
    public_competitor_urls,
)
from .jobs import Busy, Job, JobManager

DOWNLOAD_KINDS = ("csv", "xlsx", "json", "vcf")

_INDEX_HTML: str | None = None


def _index_html() -> str:
    global _INDEX_HTML
    if _INDEX_HTML is None:
        _INDEX_HTML = Path(__file__).with_name("index.html").read_text(encoding="utf-8")
    return _INDEX_HTML


# ───────────────────────────── the app ───────────────────────────────────────
class _State:
    def __init__(self, ws: Workspace, jobs: JobManager) -> None:
        self.ws = ws
        self.exports = ws.exports
        self.uploads = ws.uploads
        self.store = ws.store
        self.jobs = jobs


def create_app(data_dir: str | Path | None = None) -> Flask:
    ws = Workspace.open(data_dir)
    state = _State(ws, JobManager())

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
        state.ws.delete_files(run["meta"].get("files") or {})
        state.store.delete_run(rid)
        return jsonify({"ok": True})

    # ── files ────────────────────────────────────────────────────────────────
    @app.get("/download/<kind>/<int:rid>")
    def download(kind: str, rid: int):
        if kind not in DOWNLOAD_KINDS:
            return "No such file", 404
        run = state.store.get_run(rid)
        name = ((run or {}).get("meta", {}).get("files") or {}).get(kind)
        path = state.ws.safe_export_path(name)
        if not path or not path.exists():
            return "That file is no longer on disk.", 404
        return send_file(path, as_attachment=True, download_name=path.name)

    @app.post("/open-folder")
    def open_folder():
        opened = appdata.open_folder(state.exports)
        return jsonify({"opened": opened, "path": str(state.exports)})

    return app


# ───────────────────────────── the worker ───────────────────────────────────
def _public_competitor_urls(urls: list[str], job: Job) -> list[str]:
    return public_competitor_urls(urls, job.log)


def _run_job(job: Job, state: _State, params: dict) -> None:
    """Runs on a worker thread. Never raises: failures become job.error."""
    try:
        r = execute_run(params, state.ws, log=job.log, cancel=job.cancel_event)
        job.files, job.stats, job.columns = r.files, r.stats, r.columns
        job.default_visible, job.notice, job.run_id = r.default_visible, r.notice, r.run_id
        job.leads = r.rows[:MAX_PREVIEW_ROWS]
    except RunCancelled:
        job.cancelled = True
        job.notice = "Cancelled. Nothing was saved."
        job.log(job.notice)
    except Exception as e:
        raw = f"{type(e).__name__}: {e}"
        job.error = friendly_error(str(e)) or raw
        job.log(f"ERROR: {job.error}")
