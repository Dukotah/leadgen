"""
The pipeline: collect → dedupe → enrich → suppress → score → export.
Vertical-agnostic; all use-case specifics come from the Vertical object.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed

from . import categories as _categories
from . import contacts, presence
from . import mail_security as mail_security_mod
from .audit import is_weak_url
from .export import write_outputs
from .extractors import build_ctx, run_extractors
from .geo import resolve_market
from .identity import stamp_identity
from .scoring import audit_passthrough
from .sources import (
    arcgis_collect,
    foursquare_collect,
    npi_collect,
    osm_collect,
    overture_collect,
    socrata_collect,
)
from .suppression import norm
from .vertical import Vertical


def load_crm_names(path_or_text: str, *, is_text: bool = False) -> set[str]:
    """Normalized company names from an existing CRM export (CSV) so the pipeline
    never hands back a business the user already has.

    Reads the first column that looks like a company/business/name field; falls
    back to the first column. Accepts a file path or raw CSV text (is_text=True).
    """
    import csv
    import io
    from typing import TextIO

    if not path_or_text:
        return set()
    f: TextIO
    if is_text:
        f = io.StringIO(path_or_text)
    else:
        f = open(path_or_text, newline="", encoding="utf-8-sig", errors="replace")
    try:
        reader = csv.reader(f)
        rows = list(reader)
    finally:
        if not is_text:
            f.close()
    if not rows:
        return set()
    header = [h.strip().lower() for h in rows[0]]
    name_keys = (
        "company name",
        "company",
        "business",
        "business name",
        "brokerage",
        "name",
        "account name",
        "organization",
    )
    col = next((i for i, h in enumerate(header) if h in name_keys), 0)
    out: set[str] = set()
    for row in rows[1:]:
        if col < len(row):
            k = norm(row[col])
            if k:
                out.add(k)
    return out


def _dedupe(leads: list[dict]) -> list[dict]:
    """Collapse same-name duplicates (across sources) within one market."""
    seen: dict[str, dict] = {}
    for r in leads:
        key = norm(r.get("name", ""))
        if not key:
            continue
        if key in seen:
            # prefer the record that already has a website / more fields
            cur = seen[key]
            if not cur.get("website") and r.get("website"):
                cur["website"] = r["website"]
            if not cur.get("phone") and r.get("phone"):
                cur["phone"] = r["phone"]
        else:
            seen[key] = r
    return list(seen.values())


class RunCancelled(Exception):
    """Raised by run_pipeline when its `cancel` event is set."""


def last_outputs() -> tuple[str, str] | None:
    """(csv_path, xlsx_path) written by the most recent run_pipeline() call in
    this process, or None if that run wrote nothing."""
    return getattr(run_pipeline, "last_outputs", None)


def run_pipeline(
    vertical: Vertical,
    market: str,
    *,
    sources=("overture",),
    limit: int | None = None,
    enrich: bool = True,
    enrich_cap: int | None = 150,
    out_stem: str | None = None,
    config_override: dict | None = None,
    exclude_names: set | None = None,
    demo: bool = False,
    qualify: bool = True,
    qualify_strict: bool = False,
    verify_emails: bool = True,
    smtp_probe: bool = False,
    categories: list[str] | str | None = None,
    cancel: threading.Event | None = None,
    deep_contacts: bool = False,
    mail_security: bool = True,
    exclude_fn: Callable[[dict], str | None] | None = None,
    log=print,
) -> list[dict]:
    """Run the full pipeline for one vertical in one market.

    sources: any of the keys accepted by the CLI's --sources.
    enrich:  run the vertical's enrich_fn (fetches each business's site) and then
             the extractor registry over the same page (owner, socials, hours, …).
    enrich_cap: only enrich the top-N by collection order (cost control); None = all.
    out_stem: if set, also writes <stem>_crm.csv (wide, CRM-ready) and <stem>.xlsx.
    config_override: shallow-merged over the vertical's config for THIS run only
                     (e.g. competitor seed URLs typed into the GUI). The shared
                     vertical object is never mutated.
    exclude_names: normalized company names to drop (e.g. the user's existing CRM)
                   — see load_crm_names(). Matches are removed, not just flagged.
    demo: if True, use bundled offline sample data + fixture enrichment (no network).
    qualify: if True (default), drop leads the vertical's qualify_fn rejects after
             scoring and before export, so a CRM never receives a business that is
             not really in need. Verticals without a qualify_fn keep every lead.
    qualify_strict: True = only undeniable (or render-confirmed) problems survive;
             False = suspects are kept but flagged "needs render".
    verify_emails: if True (default), run every collected/extracted email through
             the offline decency rules (blocked TLDs, wrong organization) and a
             key-free MX check. Addresses that would bounce or reach a stranger
             are moved from `email` to `email_rejected`; the verdict lands in
             `email_status` / `email_reason`. Skipped in demo mode.
    smtp_probe: also RCPT-probe custom domains over SMTP (needs outbound port 25
             and LEADGEN_SMTP_HELO / LEADGEN_SMTP_FROM). Off by default.
    categories: business types to look for ("plumber", "hair salon"; a list or a
             comma-separated string). Narrows every source to those types and
             re-checks each record by whole word, so "bar" never matches "barber".
             None / empty = whatever the vertical targets. See leadgen/categories.py.
    cancel: a threading.Event; set it to stop the run at the next safe point
             (between sources and stages). run_pipeline then raises RunCancelled.
    deep_contacts: also fetch up to four contact/about/team pages per business
             that lacks an email or an owner (politely, same host only), and use
             them as evidence for the email gate. Slower; much better contacts.
    mail_security: read the website domain's SPF/DMARC posture from DNS (two TXT
             lookups per domain, nothing sent). On by default; cheap.
    exclude_fn: called with each record after dedupe; return a short reason to
             drop it (the contact ledger uses this: "blocked", "seen") or None.
    Returns the scored, sorted list of lead dicts. Output file paths, when written,
    are available via last_outputs().
    """
    run_pipeline.last_outputs = None  # type: ignore[attr-defined]
    # Per-run config: copy so concurrent runs / the registry stay clean.
    cfg = dict(vertical.config)
    if config_override:
        cfg.update(config_override)

    wanted = _categories.normalize_keywords(categories)
    cat_terms = _categories.expand(wanted)

    def _check_cancel() -> None:
        if cancel is not None and cancel.is_set():
            raise RunCancelled("run cancelled")

    # 1. COLLECT
    leads: list[dict] = []
    if demo:
        from .demo import demo_records

        leads = demo_records()
        log(f"DEMO MODE — using {len(leads)} bundled sample businesses (no network).")
    else:
        if set(sources) <= {"localfile", "url_csv"}:
            # Scoring your own list: there is no area to look up.
            bbox, label = (0.0, 0.0, 0.0, 0.0), "(your list)"
            log("Scoring your own list; no area lookup needed.")
        else:
            bbox, label = resolve_market(market)
            log(f"Market: {label}  bbox={tuple(round(x, 3) for x in bbox)}")
        if wanted:
            log(f"Business type: {', '.join(wanted)}")
        _check_cancel()
        if "overture" in sources:
            try:
                leads += overture_collect(
                    bbox, cat_terms or vertical.overture_categories, limit, log
                )
            except Exception as e:
                log(f"  Overture failed: {e}")
        _check_cancel()
        osm_tags = _categories.osm_filters(cat_terms) if cat_terms else vertical.osm_tags
        if "osm" in sources and osm_tags:
            try:
                leads += osm_collect(bbox, osm_tags, log)
            except Exception as e:
                log(f"  OSM failed: {e}")
        if "socrata" in sources:
            try:
                leads += socrata_collect(
                    label, limit=limit, log=log, datasets=cfg.get("socrata_datasets")
                )
            except Exception as e:
                log(f"  Socrata failed: {e}")
        if "npi" in sources:
            try:
                leads += npi_collect(
                    label,
                    limit=limit,
                    log=log,
                    taxonomies=cfg.get("npi_taxonomies")
                    or _categories.npi_taxonomies(wanted)
                    or None,
                )
            except Exception as e:
                log(f"  NPI failed: {e}")
        if "foursquare" in sources:
            try:
                leads += foursquare_collect(
                    bbox, cat_terms or vertical.overture_categories, limit, log
                )
            except Exception as e:
                log(f"  Foursquare failed: {e}")
        if "arcgis" in sources:
            try:
                leads += arcgis_collect(
                    label, limit=limit, log=log, layers=cfg.get("arcgis_layers")
                )
            except Exception as e:
                log(f"  ArcGIS failed: {e}")
        # Extra no-key sources (lazy import so they're fully optional).
        if {"wikidata", "ckan", "localfile", "url_csv"} & set(sources):
            from .extra_sources import (
                ckan_collect,
                localfile_collect,
                url_csv_collect,
                wikidata_collect,
            )

            if "wikidata" in sources:
                try:
                    leads += wikidata_collect(bbox, limit=limit, log=log)
                except Exception as e:
                    log(f"  Wikidata failed: {e}")
            if "ckan" in sources:
                try:
                    leads += ckan_collect(label, limit=limit, log=log)
                except Exception as e:
                    log(f"  CKAN failed: {e}")
            if "localfile" in sources and cfg.get("localfile_path"):
                try:
                    leads += localfile_collect(cfg["localfile_path"], limit=limit, log=log)
                except Exception as e:
                    log(f"  Local file failed: {e}")
            if "url_csv" in sources and cfg.get("url_csv"):
                try:
                    leads += url_csv_collect(cfg["url_csv"], limit=limit, log=log)
                except Exception as e:
                    log(f"  URL CSV failed: {e}")
    # Drop permanently-closed businesses, then normalize phones (helps dialing +
    # cross-source dedupe identity).
    from .quality import cross_source_dedupe, is_closed, normalize_phone

    before = len(leads)
    leads = [r for r in leads if not is_closed(r)]
    if before - len(leads):
        log(f"  dropped {before - len(leads)} closed businesses")
    for r in leads:
        if r.get("phone"):
            r["phone"] = normalize_phone(r["phone"]) or r["phone"]
    log(f"Collected {len(leads)} raw; deduping across sources…")
    leads = cross_source_dedupe(leads)
    log(f"  {len(leads)} after dedupe")
    # Stable identity for every surviving record (id + fingerprint) so a CRM can
    # dedupe on a key instead of a name — see leadgen/identity.py.
    for r in leads:
        stamp_identity(r)

    # 1-. business-type filter: whole-word re-check of every record against the wanted types
    if cat_terms:
        before = len(leads)
        leads = [r for r in leads if _categories.matches(r, cat_terms)]
        log(f"Business-type filter ({', '.join(wanted)}): kept {len(leads)} of {before}")
    _check_cancel()

    # 1-. the contact ledger (blocked / already seen) and any caller rule
    if exclude_fn is not None:
        tally_x: dict[str, int] = {}
        kept_x: list[dict] = []
        for r in leads:
            why = exclude_fn(r)
            if why:
                tally_x[why] = tally_x.get(why, 0) + 1
            else:
                kept_x.append(r)
        if tally_x:
            log("  excluded " + ", ".join(f"{v} {k}" for k, v in sorted(tally_x.items())))
        leads = kept_x

    # 1a. drop businesses already in the user's CRM (never hand back a dupe)
    if exclude_names:
        before = len(leads)
        leads = [r for r in leads if norm(r.get("name", "")) not in exclude_names]
        log(f"  removed {before - len(leads)} already in your CRM ({len(exclude_names)} names)")

    # 1b. chain handling — verticals that don't keep chains drop branded records
    if not vertical.keep_chains:
        before = len(leads)
        leads = [r for r in leads if not (r.get("brand"))]
        log(f"  dropped {before - len(leads)} chain/branded records")

    # 2. SUPPRESSION (competitor clients) — build once, applied during scoring.
    # Skipped in demo mode: it fetches competitor sites, and demo must stay offline.
    suppressed: dict[str, str] = {}
    if vertical.suppression_fn and not demo:
        log("Building competitor-suppression set…")
        suppressed = vertical.suppression_fn(cfg) or {}

    # 3. ENRICH (per-business website visit) — parallel, capped.
    # Each lead is enriched (the vertical's site audit) and then run through the
    # auto-discovered extractor registry, which mines extra real facts (owner,
    # socials, hours, services, reviews, photos, accessibility) from the SAME
    # already-fetched homepage — no extractor re-fetches. See leadgen/extractors/.
    def _enrich_one(r: dict, ectx: dict) -> dict:
        if cancel is not None and cancel.is_set():
            return r
        had_email = bool((r.get("email") or "").strip())
        vertical.enrich_fn(r, ectx)  # type: ignore[misc]
        try:
            run_extractors(r, build_ctx(r, config=cfg), log=log)
        except Exception as e:  # registry-level safety net
            log(f"    extractors failed for {r.get('name') or '(unnamed)'}: {e}")
        if not had_email and (r.get("email") or "").strip():
            r["email_source_url"] = r.get("website") or ""
        audit_d = r.get("audit") or {}
        site = (r.get("website") or "").strip()
        real_site = bool(site) and not is_weak_url(site)[0]
        if deep_contacts and real_site and audit_d.get("reachable") and not demo:
            if not (r.get("email") or "").strip() or not r.get("owner_name"):
                try:
                    found = contacts.crawl(site, audit_d.get("html") or "")
                    r["_pages"] = found.pages
                    for k, v in found.as_fields().items():
                        if not r.get(k):
                            r[k] = v
                    if not (r.get("email") or "").strip() and found.emails:
                        r["email"] = found.emails[0]
                        r["email_source_url"] = found.email_source
                except Exception as e:
                    log(f"    contact pages failed for {r.get('name') or '(unnamed)'}: {e}")
        if mail_security and real_site and not demo:
            try:
                r.update(mail_security_mod.check_lead(r))
            except Exception as e:
                log(f"    mail security check failed for {r.get('name') or '(unnamed)'}: {e}")
        return r

    if enrich and vertical.enrich_fn and demo:
        # Offline enrichment: feed bundled fixture HTML through the same hooks.
        from .demo import demo_html_for

        ectx = {"config": cfg, "demo_html": demo_html_for}
        log(f"Enriching {len(leads)} sample businesses from bundled pages…")
        for r in leads:
            try:
                _enrich_one(r, ectx)
            except Exception as e:
                r["enrich_error"] = str(e)
    elif enrich and vertical.enrich_fn:
        targets = leads if enrich_cap is None else leads[:enrich_cap]
        log(f"Enriching {len(targets)} businesses (parallel)…")
        ectx = {"config": cfg}
        with ThreadPoolExecutor(max_workers=8) as ex:
            futs = {ex.submit(_enrich_one, r, ectx): r for r in targets}
            done = 0
            for f in as_completed(futs):
                try:
                    f.result()
                except Exception as e:
                    futs[f]["enrich_error"] = str(e)
                done += 1
                if done % 25 == 0:
                    log(f"  enriched {done}/{len(targets)}")
                if cancel is not None and cancel.is_set():
                    ex.shutdown(wait=False, cancel_futures=True)
                    break
    _check_cancel()

    _check_cancel()
    # 3b. VERIFY EMAILS — the last gate before an address reaches a CRM. Offline
    #     decency rules first (never .gov/.edu/.mil; the address must belong to the
    #     business, not a third party), then a key-free MX lookup. Definite bounces
    #     and wrong-organization addresses are moved to `email_rejected` so the
    #     `email` column only ever carries something you could reasonably send to.
    if verify_emails and not demo:
        _verify_emails(leads, smtp_probe=smtp_probe, log=log)
    elif verify_emails:
        for r in leads:
            if (r.get("email") or "").strip():
                r["email_status"] = "unverified"
                r["email_reason"] = "demo mode: no network"
    for r in leads:
        r.pop("_pages", None)  # crawled contact pages served their purpose

    # 4. SCORE (+ apply suppression flag) + opener + flat CRM columns
    from .quality import normalize_category

    for r in leads:
        key = norm(r.get("name", ""))
        if key in suppressed:
            r["suppressed"] = True
            r["suppressed_by"] = suppressed[key]
        s, tier, reasons = vertical.score(r)
        r["score"], r["tier"], r["why"] = s, tier, reasons
        # Lift the site-audit facts onto flat keys the wide CRM export reads.
        for k, v in audit_passthrough(r).items():
            r.setdefault(k, v)
        if not r.get("category_normalized"):
            r["category_normalized"] = normalize_category(
                r.get("category", ""), r.get("source", "")
            )
        if not r.get("phone_e164"):
            r["phone_e164"] = normalize_phone(r.get("phone", "") or "") or ""
        if vertical.opener_fn:
            r["opener"] = vertical.opener_fn(r)
    leads.sort(key=lambda x: -x.get("score", 0))

    n = {"A": 0, "B": 0, "C": 0}
    for r in leads:
        n[r.get("tier", "C")] = n.get(r.get("tier", "C"), 0) + 1
    log(f"Scored {len(leads)} — A={n['A']} B={n['B']} C={n['C']}")

    # 4a. QUALIFY GATE — drop leads that aren't really in need before export. The
    #     verdict + reason are recorded on every lead (kept and dropped) so the
    #     funnel stays auditable; only the rejects are removed.
    if qualify and vertical.qualify_fn:
        kept: list[dict] = []
        drop_reasons: dict[str, int] = {}
        for r in leads:
            keep, reason = vertical.qualify(r, strict=qualify_strict)
            r["qualified"] = "yes" if keep else "no"
            r["qualify_reason"] = reason
            if keep:
                kept.append(r)
            else:
                head_ = re.split(r"\s*\(", reason, maxsplit=1)[0].strip() or "unspecified"
                drop_reasons[head_] = drop_reasons.get(head_, 0) + 1
        dropped = len(leads) - len(kept)
        if dropped:
            tally = ", ".join(
                f"{k}×{v}" for k, v in sorted(drop_reasons.items(), key=lambda kv: -kv[1])
            )
            mode = "strict" if qualify_strict else "balanced"
            log(f"Qualify gate ({mode}): kept {len(kept)}, dropped {dropped} not-in-need ({tally})")
        leads = kept

    # Per-source counts + a one-line health summary so a run is auditable at a glance.
    src_counts: dict[str, int] = {}
    for r in leads:
        for src in r.get("sources") or [r.get("source")]:
            if src:
                src_counts[src] = src_counts.get(src, 0) + 1
    if src_counts:
        log("Per-source counts: " + ", ".join(f"{k}={v}" for k, v in sorted(src_counts.items())))
    enrich_fail = sum(1 for r in leads if r.get("enrich_error"))
    with_site = sum(1 for r in leads if (r.get("website") or "").strip())
    with_email = sum(1 for r in leads if (r.get("email") or "").strip())
    log(
        f"Health: {len(leads)} leads | {with_site} with a website | "
        f"{with_email} with a sendable email | {enrich_fail} enrichment failures"
    )

    # 5. EXPORT
    if out_stem:
        # Slugify only the filename; keep any directory the caller supplied intact.
        import os

        d, base = os.path.split(out_stem)
        stem = os.path.join(d, re.sub(r"[^a-z0-9]+", "_", base.lower()).strip("_"))
        run_pipeline.last_outputs = write_outputs(  # type: ignore[attr-defined]
            leads, vertical.columns, stem, log
        )

    return leads


def _verify_emails(leads: list[dict], *, smtp_probe: bool, log=print) -> None:
    """Apply email_rules + deliverability to every lead that carries an email.

    Mutates records in place: sets email_status / email_reason on every lead that
    had an address; moves rejected addresses to email_rejected and blanks `email`.
    Network-bounded per address; never raises.
    """
    from .deliverability import smtp_probe_configured, verify_email
    from .email_rules import reject_reason

    targets = [r for r in leads if (r.get("email") or "").strip()]
    if not targets:
        return
    if smtp_probe and not smtp_probe_configured():
        log(
            "  SMTP probe requested but LEADGEN_SMTP_HELO / LEADGEN_SMTP_FROM are not set; "
            "falling back to MX-only verification."
        )
        smtp_probe = False
    log(f"Verifying {len(targets)} email addresses (MX{', SMTP' if smtp_probe else ''}; no keys)…")

    def _one(r: dict) -> None:
        email = (r.get("email") or "").strip()
        why = reject_reason(email, r.get("website") or "")
        if why:
            r["email_rejected"], r["email"] = email, ""
            r["email_status"], r["email_reason"] = "rejected", why
            return
        v = verify_email(email, do_smtp=smtp_probe)
        r["email_status"], r["email_reason"] = v.status, v.reason
        # Free evidence from the business's own site (homepage + any contact pages).
        audit_d = r.get("audit") or {}
        pages = dict(r.get("_pages") or {})
        if audit_d.get("html"):
            pages = {
                audit_d.get("final_url") or r.get("website") or "homepage": audit_d["html"],
                **pages,
            }
        evidence, detail = presence.assess(
            email,
            r.get("website") or "",
            pages,
            reachable=audit_d.get("reachable") if audit_d else None,
        )
        r["email_evidence"], r["email_evidence_detail"] = evidence, detail
        if evidence == presence.PUBLISHED and v.status in ("unknown", "risky"):
            r["email_status"] = "deliverable"
            r["email_reason"] = f"published on the business's own site; {v.reason}"
        elif evidence == presence.SITE_DEAD and v.status == "unknown":
            r["email_status"] = "risky"
            r["email_reason"] = f"the business's site is dead; {v.reason}"
        if v.status in ("invalid", "undeliverable"):
            r["email_rejected"], r["email"] = email, ""

    with ThreadPoolExecutor(max_workers=8) as ex:
        list(ex.map(_one, targets))

    tally: dict[str, int] = {}
    for r in targets:
        st = r.get("email_status") or "unknown"
        tally[st] = tally.get(st, 0) + 1
    log("  email verdicts: " + ", ".join(f"{k}={v}" for k, v in sorted(tally.items())))
