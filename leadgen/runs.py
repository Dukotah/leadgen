"""
One run, end to end, the same way for every front end.

The desktop app, the command line's JSON mode, the agent toolkit and the MCP
server all execute a run through ``execute_run``: validate what was asked, run the
pipeline, write the export files, shape the rows for display (never the raw
homepage HTML), and record the run in the history database. Anything that is
only true of one front end (HTTP, job polling, console output) stays out of here.
"""

from __future__ import annotations

import math
import re
import secrets
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from . import appdata, audit, exporters
from . import categories as cats
from .diagnostics import explain_empty_result
from .export import enriched_columns
from .ledger import BLOCK_REASONS, Ledger
from .net import is_public_url
from .pipeline import last_outputs, load_crm_names, run_pipeline
from .store import RunStore
from .vertical import Vertical, get_vertical

SOURCES = ("overture", "osm", "socrata", "npi", "foursquare")
QUALITY_MODES = ("balanced", "strict", "all")
MAX_PREVIEW_ROWS = 1000
MAX_STORED_ROWS = 5000
KEEP_RUNS = 50
MAX_UPLOAD_CHARS = 5_000_000

# Columns shown first (when the vertical has them); every column stays reachable.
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

# Friendlier headings for on-screen tables. The CSV keeps the stable, machine-readable
# headers a CRM import maps against (see docs/CRM_HANDOFF.md).
DISPLAY_TITLES = {
    "id": "ID",
    "fingerprint": "Fingerprint",
    "source_id": "Source ID",
    "email_status": "Email check",
    "email_reason": "Email check detail",
    "email_rejected": "Removed email",
    "email_evidence": "Email evidence",
    "email_evidence_detail": "Email evidence detail",
    "email_source_url": "Email found on",
    "owner_source_url": "Owner found on",
    "mail_finding": "Email security",
    "mail_detail": "Email security detail",
    "spf": "SPF",
    "dmarc": "DMARC",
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


# ───────────────────────────── shaping results ───────────────────────────────
def display_columns(columns: list[tuple[str, str]]) -> list[tuple[str, str]]:
    return [(DISPLAY_TITLES.get(key, header), key) for header, key in columns]


def default_visible(columns: list[tuple[str, str]]) -> list[str]:
    keys = [k for _, k in columns]
    chosen = [k for k in DEFAULT_VISIBLE if k in keys]
    return chosen if len(chosen) >= 5 else keys[:9]


def jsonable(v: object) -> object:
    if v is None or isinstance(v, (str, int, bool)):
        return v
    if isinstance(v, float):
        return None if math.isnan(v) or math.isinf(v) else v
    if isinstance(v, (list, tuple, set)):
        return "; ".join(str(x) for x in v)
    return str(v)


def project(leads: list[dict], columns: list[tuple[str, str]]) -> list[dict]:
    """Only the export columns, JSON-safe. A lead record also carries the whole
    homepage HTML it was audited from; that must never leave the process."""
    keys = [k for _, k in columns]
    return [{k: jsonable(r.get(k)) for k in keys} for r in leads]


def tier_counts(leads: list[dict]) -> dict:
    n = {"A": 0, "B": 0, "C": 0}
    for r in leads:
        t = r.get("tier", "C")
        n[t] = n.get(t, 0) + 1
    emails = sum(1 for r in leads if str(r.get("email") or "").strip())
    return {"total": len(leads), "emails": emails, **n}


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (s or "").lower()).strip("_")[:40]


def clamp_int(value: object, default: int, lo: int, hi: int) -> int:
    try:
        n = int(float(str(value)))
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, n))


# ───────────────────────────── the request ───────────────────────────────────
def parse_params(raw: object) -> dict:
    """Validate and normalise a run request from any front end. Raises ValueError
    with a message that is safe and useful to show to the person (or agent)."""
    if not isinstance(raw, dict):
        raise ValueError("That request was not understood.")
    vertical = str(raw.get("vertical") or "")
    try:
        get_vertical(vertical)
    except KeyError:
        raise ValueError(
            f"Unknown lead type {vertical!r}. Use list_lead_types() / `leadgen --list`."
        ) from None
    demo = bool(raw.get("demo"))
    market = str(raw.get("market") or "").strip()[:200]
    own_list = str(raw.get("own_list") or "")[:MAX_UPLOAD_CHARS]
    if not demo and not market and not own_list.strip():
        raise ValueError("Type an area to search, or click “Try a sample”.")

    sources = [s for s in (raw.get("sources") or []) if s in SOURCES]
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
        "enrich_cap": clamp_int(raw.get("enrich_cap"), 150, 0, 5000),
        "limit": clamp_int(raw.get("limit"), 0, 0, 50000) or None,
        "quality": quality,
        "verify_emails": bool(raw.get("verify_emails", True)),
        "deep_contacts": bool(raw.get("deep_contacts", False)),
        "mail_security": bool(raw.get("mail_security", True)),
        "exclude_seen": bool(raw.get("exclude_seen", False)),
        "dnc_csv": str(raw.get("dnc_csv") or "")[:MAX_UPLOAD_CHARS],
        "contact": str(raw.get("contact") or "")[:120],
        "competitor_urls": urls,
        "crm_csv": str(raw.get("crm_csv") or "")[:MAX_UPLOAD_CHARS],
        "own_list": own_list,
    }


# ───────────────────────────── the data folder ───────────────────────────────
@dataclass
class Workspace:
    """Where a front end keeps its runs: the exports folder and the history DB."""

    root: Path
    exports: Path
    uploads: Path
    store: RunStore
    ledger: Ledger

    @classmethod
    def open(cls, data_dir: str | Path | None = None) -> Workspace:
        root = appdata.ensure_dirs(Path(data_dir) if data_dir else None)
        uploads = root / "uploads"
        uploads.mkdir(parents=True, exist_ok=True)
        return cls(
            root=root,
            exports=appdata.exports_dir(root),
            uploads=uploads,
            store=RunStore(appdata.history_path(root)),
            ledger=Ledger(root / "ledger.sqlite"),
        )

    def safe_export_path(self, name: object) -> Path | None:
        """A file inside the exports folder, or None. Names come from our own
        database, but are checked anyway: nothing outside exports/ is ever served."""
        if not isinstance(name, str) or not name:
            return None
        base = self.exports.resolve()
        path = (base / Path(name).name).resolve()
        return path if base in path.parents else None

    def delete_files(self, files: dict) -> None:
        for name in (files or {}).values():
            path = self.safe_export_path(name)
            if path and path.exists():
                try:
                    path.unlink()
                except OSError:
                    pass


# ───────────────────────────── the run ───────────────────────────────────────
@dataclass
class RunResult:
    stats: dict
    files: dict[str, str]
    columns: list[tuple[str, str]]
    default_visible: list[str]
    rows: list[dict]
    run_id: int | None = None
    notice: str | None = None
    market: str = ""
    lead_type: str = ""
    lead_type_label: str = ""
    categories: list[str] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)
    exports_dir: str = ""


def public_competitor_urls(urls: list[str], log: Callable[[str], None]) -> list[str]:
    keep = []
    for u in urls:
        if is_public_url(u):
            keep.append(u)
        else:
            log(f"Skipped competitor page (not a public web address): {u[:80]}")
    return keep


def execute_run(
    params: dict,
    ws: Workspace,
    *,
    log: Callable[[str], None] = lambda _: None,
    cancel: threading.Event | None = None,
) -> RunResult:
    """Run the pipeline for validated `params` (see parse_params), write the export
    files into the workspace, record the run in history and return shaped rows.

    Raises pipeline.RunCancelled when `cancel` is set, and whatever the pipeline
    raises on a hard failure (front ends turn that into a friendly message).
    """
    own_list_path: Path | None = None
    try:
        vertical: Vertical = get_vertical(params["vertical"])
        demo = params["demo"]
        audit.set_contact(params.get("contact", ""))
        sources = tuple(params["sources"])
        override: dict = {}

        comp = vertical.competitor_input
        if comp and params.get("competitor_urls"):
            urls = public_competitor_urls(params["competitor_urls"], log)
            if urls:
                override[comp["config_key"]] = urls
                log(f"Using {len(urls)} competitor page(s) for suppression.")

        market = params["market"] or ("(demo)" if demo else "")
        if params.get("own_list", "").strip() and not demo:
            own_list_path = ws.uploads / f"own_list_{secrets.token_hex(6)}.csv"
            own_list_path.write_text(params["own_list"], encoding="utf-8")
            override["localfile_path"] = str(own_list_path)
            sources = ("localfile",)
            market = market or "(your list)"
            log("Scoring your own list instead of searching an area.")

        if params.get("dnc_csv", "").strip():
            n = ws.ledger.block_csv(params["dnc_csv"], is_text=True, reason="do_not_call")
            log(f"Added {n} do-not-contact entries to the ledger.")
        exclude_seen = bool(params.get("exclude_seen"))

        def exclude_fn(rec: dict) -> str | None:
            reasons = ws.ledger.reasons_for(rec)
            if set(reasons) & BLOCK_REASONS:
                return "blocked (do not contact)"
            if exclude_seen and "seen" in reasons:
                return "seen in a past run"
            return None

        exclude = None
        if params.get("crm_csv"):
            exclude = load_crm_names(params["crm_csv"], is_text=True)
            if exclude:
                log(f"Loaded {len(exclude)} company names from your CRM; will skip those.")

        wanted = params["categories"]
        stamp = datetime.now()
        stem_bits = [params["vertical"], slug(market) or "run"] + (
            [slug(wanted[0])] if wanted else []
        )
        stem = ws.exports / ("_".join(b for b in stem_bits if b) + f"_{stamp:%Y%m%d_%H%M%S}")

        log(f"Vertical: {vertical.label}" + ("  (DEMO MODE)" if demo else ""))
        leads = run_pipeline(
            vertical,
            market,
            sources=sources,
            limit=params.get("limit"),
            enrich=params.get("enrich", True),
            enrich_cap=params.get("enrich_cap", 150),
            out_stem=str(stem),
            config_override=override or None,
            exclude_names=exclude,
            demo=demo,
            categories=wanted or None,
            qualify=params.get("quality", "balanced") != "all",
            qualify_strict=params.get("quality") == "strict",
            verify_emails=params.get("verify_emails", True),
            deep_contacts=params.get("deep_contacts", False),
            mail_security=params.get("mail_security", True),
            exclude_fn=None if demo else exclude_fn,
            cancel=cancel,
            log=log,
        )

        columns = enriched_columns(vertical.columns)
        outputs = last_outputs()
        files: dict[str, str] = {}
        if outputs:
            csv_path = Path(outputs[0])
            base = csv_path.name.removesuffix("_crm.csv")
            files = {"csv": csv_path.name, "xlsx": Path(outputs[1]).name}
            exporters.write_json(leads, columns, str(ws.exports / f"{base}.json"))
            exporters.write_vcard(leads, str(ws.exports / f"{base}.vcf"))
            files["json"], files["vcf"] = f"{base}.json", f"{base}.vcf"

        stats = tier_counts(leads)
        rows = project(leads[:MAX_STORED_ROWS], columns)
        result = RunResult(
            stats=stats,
            files=files,
            columns=display_columns(columns),
            default_visible=default_visible(columns),
            rows=rows,
            market=market or "(sample)",
            lead_type=params["vertical"],
            lead_type_label=vertical.label,
            categories=list(wanted),
            sources=list(sources),
            exports_dir=str(ws.exports),
        )
        if not leads:
            result.notice = explain_empty_result(market, sources, vertical.label)
            log(result.notice)
            return result
        meta = {
            "vertical": params["vertical"],
            "vertical_label": vertical.label,
            "market": result.market,
            "categories": list(wanted),
            "sources": list(sources),
            "stats": stats,
            "files": files,
            "columns": result.columns,
            "default_visible": result.default_visible,
            "when": stamp.isoformat(timespec="seconds"),
            "total": len(leads),
            "demo": demo,
        }
        result.run_id = ws.store.save_run(meta, rows)
        if not demo:
            ws.ledger.record_seen(rows, note=f"run {result.run_id}")
        for old in ws.store.prune(KEEP_RUNS):
            ws.delete_files(old.get("files") or {})
        log(f"Done. {len(leads)} leads. Saved to {ws.exports}")
        return result
    finally:
        if own_list_path is not None:
            try:
                own_list_path.unlink()
            except OSError:
                pass
