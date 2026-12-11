"""
Lead Engine for AI agents: plain functions with JSON-safe inputs and outputs.

Everything an agent needs to prospect from open data, with no API keys:

    find_leads(market, ...)        search an area for businesses with a real problem
    score_businesses(rows, ...)    audit, check and score a list the agent already has
    audit_website(url)             one site: reachable, HTTPS, builder, owner, socials, hours
    verify_email(email, website)   would this address bounce, or reach the wrong company?
    check_sources()                which data sources are reachable right now
    list_lead_types()              what "kind of lead" means here, with keys to pass
    list_sources()                 the data sources and what each is good for
    list_runs() / get_run(id)      past runs (shared with the desktop app's history)
    sample_run()                   a complete offline run, to test an integration
    output_columns()               the column dictionary of the CRM CSV

These are the functions the MCP server exposes (leadgen.mcp_server). They are
also meant to be called directly from any agent framework: every argument is a
string, number, boolean, list or dict, every return value is a dict that
``json.dumps`` accepts, and bad input raises ValueError with a message that is
fine to show to the model.

Runs are saved to the same "Lead Engine" folder and history the desktop app uses
(``LEADGEN_DATA_DIR`` to change it), so a person can open what an agent found.
"""

from __future__ import annotations

import csv
import io
import threading
from collections.abc import Iterable
from typing import Any

from . import all_verticals, audit, contacts, mail_security
from . import categories as cats
from ._version import __version__
from .deliverability import smtp_probe_configured
from .deliverability import verify_email as _verify
from .diagnostics import check_connectivity
from .email_rules import reject_reason
from .export import ENRICHED_COLUMNS
from .extractors import build_ctx, run_extractors
from .runs import (
    MAX_PREVIEW_ROWS,
    QUALITY_MODES,
    SOURCES,
    RunResult,
    Workspace,
    execute_run,
    jsonable,
    parse_params,
)

DEFAULT_LEAD_TYPE = "web_design"
DEFAULT_MAX_LEADS = 50
MAX_MAX_LEADS = 500
DEFAULT_ENRICH_CAP = 60

SOURCE_NOTES = {
    "overture": "Overture Maps: the broad nationwide business directory (name, address, "
    "phone, website, category). Best default. Needs duckdb (installed by default).",
    "osm": "OpenStreetMap via Overpass: live, worldwide, every named shop/craft/office. "
    "Good second source; public mirrors are sometimes busy.",
    "socrata": "City/county open-data portals: recently licensed businesses (often no "
    "website yet). US only, coverage varies by city.",
    "npi": "US federal provider registry: dentists, doctors, clinics, pharmacies. "
    "No website field, so these are strong 'needs a website' leads. US only.",
    "foursquare": "Foursquare open places mirror: deepest coverage with socials, but a "
    "full scan takes one to two minutes. Use as an opt-in deep pass.",
}

_ws_lock = threading.Lock()
_ws: Workspace | None = None


def _workspace() -> Workspace:
    global _ws
    with _ws_lock:
        if _ws is None:
            _ws = Workspace.open()
        return _ws


def use_data_dir(path: str | None) -> str:
    """Point the toolkit at a data folder (exports + history). Returns the path."""
    global _ws
    with _ws_lock:
        _ws = Workspace.open(path)
        return str(_ws.root)


def _list_arg(value: Iterable[str] | str | None) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [v.strip() for v in value.split(",") if v.strip()]
    return [str(v).strip() for v in value if str(v).strip()]


def _result_dict(r: RunResult, max_leads: int) -> dict[str, Any]:
    return {
        "ok": True,
        "run_id": r.run_id,
        "lead_type": r.lead_type,
        "lead_type_label": r.lead_type_label,
        "market": r.market,
        "business_types": r.categories,
        "sources": r.sources,
        "stats": r.stats,
        "leads": r.rows[:max_leads],
        "leads_returned": min(len(r.rows), max_leads),
        "leads_total": r.stats.get("total", len(r.rows)),
        "files": {k: f"{r.exports_dir}/{v}" for k, v in r.files.items()},
        "columns": [{"key": k, "title": t} for t, k in r.columns],
        "notice": r.notice,
    }


# ───────────────────────────── discovery ─────────────────────────────────────
def list_lead_types() -> dict[str, Any]:
    """The kinds of lead this tool can look for, with the key to pass as `lead_type`."""
    items = []
    for key, v in sorted(
        all_verticals().items(), key=lambda kv: (kv[0] != DEFAULT_LEAD_TYPE, kv[0])
    ):
        items.append(
            {
                "key": key,
                "label": v.label,
                "description": v.description,
                "has_qualify_gate": bool(v.qualify_fn),
                "default": key == DEFAULT_LEAD_TYPE,
            }
        )
    return {"ok": True, "lead_types": items, "default": DEFAULT_LEAD_TYPE}


def list_sources() -> dict[str, Any]:
    """The free data sources, what each is good for, and example business types."""
    return {
        "ok": True,
        "sources": [{"key": k, "about": SOURCE_NOTES[k]} for k in SOURCES],
        "default_sources": ["overture"],
        "business_type_examples": list(cats.SUGGESTIONS),
        "quality_modes": {
            "balanced": "clear problems plus likely ones (default)",
            "strict": "only problems provable from a quick fetch",
            "all": "no filtering; every business found",
        },
    }


def output_columns() -> dict[str, Any]:
    """Every column a run returns and writes to the CRM CSV, with its meaning."""
    meaning = {
        "id": "Stable primary key: source:source_id, or k:<name>:<phone> fallback. Dedupe on this.",
        "fingerprint": "12-hex content hash of name+site+phone+city; stable across re-runs.",
        "email": "Best address that passed every check; blank if none did.",
        "email_status": "deliverable | risky | unknown (MX ok, mailbox not probed) | rejected | unverified",
        "email_reason": "Why email_status is what it is.",
        "email_rejected": "An address that was removed (would bounce or belongs to another company).",
        "email_evidence": "published (exact address on their own site) | domain_published | consumer | not_published | site_dead | no_site",
        "email_source_url": "The page the address was read from, when it came from the business's site.",
        "owner_source_url": "The page the owner/decision-maker was read from.",
        "mail_finding": "Website domain's email security: no_spf | dmarc_missing | dmarc_none | spf_soft | ok",
        "qualified": "yes for every returned row; no only when quality='all'.",
        "qualify_reason": "The problem that qualified the business.",
        "confidence": "undeniable | provisional | none",
        "needs_render": "yes when the problem is a suspicion a browser render should confirm.",
        "tier": "A = call first, B = worth a call, C = lower priority.",
        "score": "Ranking points within a tier.",
        "why": "Human reasons behind the tier.",
        "opener": "A suggested first line for outreach.",
    }
    cols = [{"key": k, "csv_header": h, "meaning": meaning.get(k, "")} for h, k in ENRICHED_COLUMNS]
    return {"ok": True, "columns": cols, "doc": "docs/CRM_HANDOFF.md"}


# ───────────────────────────── the big ones ──────────────────────────────────
def find_leads(
    market: str,
    lead_type: str = DEFAULT_LEAD_TYPE,
    business_types: list[str] | str | None = None,
    sources: list[str] | str | None = None,
    max_leads: int = DEFAULT_MAX_LEADS,
    enrich_cap: int = DEFAULT_ENRICH_CAP,
    quality: str = "balanced",
    verify_emails: bool = True,
    limit: int | None = None,
    exclude_names: list[str] | str | None = None,
    contact: str = "",
    deep_contacts: bool = False,
    exclude_seen: bool = False,
) -> dict[str, Any]:
    """Search an area for businesses that need help and return scored, checked leads.

    market: any city, county or metro ("Austin, Texas"). lead_type: a key from
    list_lead_types(). business_types: "plumber, hair salon" or a list; empty means
    every kind. sources: keys from list_sources(); default overture. max_leads: how
    many rows to return (the full set is saved to files; see `files`). enrich_cap:
    how many websites to visit (each visit takes a second or two; keep it modest).
    quality: balanced | strict | all. exclude_names: business names already in
    your CRM to drop. contact: your email or site, sent in the User-Agent.
    deep_contacts: also read up to four contact/about/team pages per business
    that lacks an email or owner (slower; finds many more people and addresses).
    exclude_seen: drop businesses any earlier run already returned (the ledger).
    Blocked contacts (see block_contacts) are always dropped.

    A typical call with the defaults takes 30 seconds to 2 minutes, mostly waiting
    on public data servers. Everything is saved to the Lead Engine folder.
    """
    max_leads = max(1, min(int(max_leads), MAX_MAX_LEADS))
    if quality not in QUALITY_MODES:
        raise ValueError(f"quality must be one of {', '.join(QUALITY_MODES)}")
    srcs = _list_arg(sources) or ["overture"]
    bad = [s for s in srcs if s not in SOURCES]
    if bad:
        raise ValueError(f"unknown source(s) {bad}; valid: {', '.join(SOURCES)}")
    params = parse_params(
        {
            "vertical": lead_type,
            "market": market,
            "categories": _list_arg(business_types),
            "sources": srcs,
            "enrich": enrich_cap > 0,
            "enrich_cap": enrich_cap,
            "limit": limit or 0,
            "quality": quality,
            "verify_emails": verify_emails,
            "contact": contact,
            "crm_csv": "Company\n" + "\n".join(_list_arg(exclude_names)) if exclude_names else "",
            "deep_contacts": deep_contacts,
            "exclude_seen": exclude_seen,
        }
    )
    log: list[str] = []
    r = execute_run(params, _workspace(), log=log.append)
    out = _result_dict(r, max_leads)
    out["log"] = log[-12:]
    return out


def score_businesses(
    businesses: list[dict[str, Any]],
    lead_type: str = DEFAULT_LEAD_TYPE,
    verify_emails: bool = True,
    enrich: bool = True,
    quality: str = "balanced",
    max_leads: int = 200,
    contact: str = "",
    deep_contacts: bool = False,
) -> dict[str, Any]:
    """Audit, check and score a list of businesses you already have.

    businesses: dicts with any of name, website, phone, email, address, city,
    state, zip, category (name is required). Each website is visited once, each
    email is checked, and the list comes back scored like a search would be.
    Businesses with no real problem are left out unless quality='all'.
    """
    if not isinstance(businesses, list) or not businesses:
        raise ValueError("businesses must be a non-empty list of objects with at least a name")
    if quality not in QUALITY_MODES:
        raise ValueError(f"quality must be one of {', '.join(QUALITY_MODES)}")
    keys = ["name", "website", "phone", "email", "address", "city", "state", "zip", "category"]
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=keys, extrasaction="ignore")
    w.writeheader()
    n = 0
    for b in businesses[:5000]:
        if not isinstance(b, dict) or not str(b.get("name") or "").strip():
            continue
        w.writerow({k: "" if b.get(k) is None else str(b.get(k)) for k in keys})
        n += 1
    if not n:
        raise ValueError("no business had a name")
    params = parse_params(
        {
            "vertical": lead_type,
            "own_list": buf.getvalue(),
            "enrich": enrich,
            "enrich_cap": 5000 if enrich else 0,
            "quality": quality,
            "verify_emails": verify_emails,
            "contact": contact,
            "deep_contacts": deep_contacts,
        }
    )
    log: list[str] = []
    r = execute_run(params, _workspace(), log=log.append)
    out = _result_dict(r, max(1, min(int(max_leads), MAX_MAX_LEADS)))
    out["businesses_in"] = n
    out["log"] = log[-12:]
    return out


# ───────────────────────────── single-item tools ─────────────────────────────
def audit_website(url: str, contact: str = "", deep_contacts: bool = False) -> dict[str, Any]:
    """Fetch one business website (politely, once) and report what it reveals:
    reachable, HTTPS, mobile viewport, load time, site builder, the domain's
    SPF/DMARC email-security posture, plus everything the extractors find (owner,
    socials, hours, services, reviews, founding year, accessibility score).
    deep_contacts=True also reads up to four contact/about/team pages for an owner
    and an email. Only public web addresses are fetched."""
    url = (url or "").strip()
    if not url:
        raise ValueError("url is required")
    audit.set_contact(contact)
    a = audit.audit_website(url)
    rec: dict[str, Any] = {"website": url, "audit": a}
    run_extractors(rec, build_ctx(rec))
    if deep_contacts and a.get("reachable"):
        found = contacts.crawl(url, a.get("html") or "")
        for k, v in found.as_fields().items():
            rec.setdefault(k, v)
        if found.emails and not rec.get("email"):
            rec["email"], rec["email_source_url"] = found.emails[0], found.email_source
        rec["contact_pages_read"] = len(found.pages)
    rec.update(mail_security.check_lead(rec))
    facts = {k: jsonable(v) for k, v in rec.items() if k not in ("audit", "website")}
    return {
        "ok": True,
        "url": url,
        "final_url": a.get("final_url") or "",
        "reachable": bool(a.get("reachable")),
        "https": bool(a.get("https")),
        "mobile_viewport": bool(a.get("mobile_viewport")),
        "load_ms": a.get("load_ms"),
        "builder": a.get("builder") or "",
        "title": a.get("title") or "",
        "notes": list(a.get("audit_notes") or []),
        "facts": facts,
    }


def verify_email(email: str, website: str = "", smtp_probe: bool = False) -> dict[str, Any]:
    """Check one address without any paid service: the offline rules first (never
    .gov/.edu/.mil; the address must belong to the business, not the agency that
    published it), then a DNS MX lookup. smtp_probe=True adds an SMTP mailbox probe
    when LEADGEN_SMTP_HELO / LEADGEN_SMTP_FROM are set and port 25 is open."""
    email = (email or "").strip()
    if not email:
        raise ValueError("email is required")
    why = reject_reason(email, website or "")
    if why:
        return {"ok": True, "email": email, "status": "rejected", "sendable": False, "reason": why}
    v = _verify(email, do_smtp=bool(smtp_probe and smtp_probe_configured()))
    return {
        "ok": True,
        "email": email,
        "status": v.status,
        "sendable": v.status not in ("invalid", "undeliverable"),
        "reason": v.reason,
        "mx": v.mx,
        "catch_all": bool(v.catch_all),
        "checked_by": v.source,
    }


def verify_emails(items: list[dict[str, str] | str], smtp_probe: bool = False) -> dict[str, Any]:
    """Check several addresses. Each item is "a@b.com" or {"email": ..., "website": ...}."""
    if not isinstance(items, list):
        raise ValueError("items must be a list")
    results = []
    for it in items[:500]:
        if isinstance(it, dict):
            results.append(
                verify_email(str(it.get("email") or ""), str(it.get("website") or ""), smtp_probe)
            )
        else:
            results.append(verify_email(str(it), "", smtp_probe))
    return {"ok": True, "results": results, "sendable": sum(1 for r in results if r["sendable"])}


def block_contacts(
    emails: list[str] | str | None = None,
    phones: list[str] | str | None = None,
    names: list[str] | str | None = None,
    reason: str = "blocked",
) -> dict[str, Any]:
    """Never return these again: add emails, phone numbers or business names to the
    do-not-contact ledger (reason: blocked | unsubscribed | bounced | complained |
    do_not_call). Every later search and scoring run drops any business matching
    ANY of them, even under a different name. Permanent until cleared by the person."""
    e, p, n = _list_arg(emails), _list_arg(phones), _list_arg(names)
    if not (e or p or n):
        raise ValueError("give at least one email, phone or name to block")
    added = _workspace().ledger.block(emails=e, phones=p, names=n, reason=reason)
    return {"ok": True, "added": added, "reason": reason, "ledger": _workspace().ledger.stats()}


def ledger_stats() -> dict[str, Any]:
    """How many businesses past runs have returned (seen) and how many contacts are
    blocked, from the ledger in the Lead Engine folder."""
    return {"ok": True, "path": _workspace().ledger.path, **_workspace().ledger.stats()}


def check_sources() -> dict[str, Any]:
    """Probe every data source and say, in plain words, which are reachable now."""
    out = check_connectivity()
    out["ok"] = True
    return out


# ───────────────────────────── history ───────────────────────────────────────
def list_runs(limit: int = 20) -> dict[str, Any]:
    """Past runs (the desktop app's history and the agent's, together)."""
    rows = []
    for row in _workspace().store.list_summaries(max(1, min(int(limit), 200))):
        m = row["meta"]
        rows.append(
            {
                "run_id": row["id"],
                "when": row["when"],
                "lead_type": m.get("vertical"),
                "lead_type_label": m.get("vertical_label", ""),
                "market": m.get("market", ""),
                "business_types": m.get("categories", []),
                "stats": m.get("stats", {}),
                "files": m.get("files", {}),
            }
        )
    return {"ok": True, "runs": rows, "exports_dir": str(_workspace().exports)}


def get_run(run_id: int, max_leads: int = 100) -> dict[str, Any]:
    """The leads of a past run by id (see list_runs)."""
    run = _workspace().store.get_run(int(run_id))
    if not run:
        raise ValueError(f"no run with id {run_id}")
    m = run["meta"]
    max_leads = max(1, min(int(max_leads), MAX_PREVIEW_ROWS))
    return {
        "ok": True,
        "run_id": int(run_id),
        "market": m.get("market", ""),
        "lead_type": m.get("vertical"),
        "business_types": m.get("categories", []),
        "stats": m.get("stats", {}),
        "leads": run["leads"][:max_leads],
        "files": {k: f"{_workspace().exports}/{v}" for k, v in (m.get("files") or {}).items()},
    }


def sample_run(max_leads: int = 10) -> dict[str, Any]:
    """A complete run on five bundled sample businesses, fully offline. Use it to
    confirm the tool works before spending real time on a search."""
    params = parse_params({"vertical": DEFAULT_LEAD_TYPE, "demo": True})
    r = execute_run(params, _workspace())
    out = _result_dict(r, max(1, min(int(max_leads), MAX_MAX_LEADS)))
    out["note"] = "Offline sample data; emails are marked unverified because no network was used."
    return out


def about() -> dict[str, Any]:
    """Version and a one-paragraph description for an agent's own context."""
    return {
        "ok": True,
        "name": "Lead Engine (leadgen)",
        "version": __version__,
        "summary": "Finds local businesses with a real web problem from open data, visits "
        "each site once, checks each email and returns CRM-ready leads. No API keys, "
        "no accounts; runs on this machine and saves to the Lead Engine folder.",
        "data_dir": str(_workspace().root),
        "docs": "https://github.com/Dukotah/leadgen",
    }


TOOLS = (
    find_leads,
    score_businesses,
    audit_website,
    verify_email,
    verify_emails,
    block_contacts,
    ledger_stats,
    check_sources,
    list_lead_types,
    list_sources,
    output_columns,
    list_runs,
    get_run,
    sample_run,
    about,
)
