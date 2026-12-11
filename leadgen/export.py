"""
Export — write scored leads to a CRM-ready CSV and a color-tiered XLSX.
Columns are defined by the vertical (vertical.columns), so the same exporter
serves every use case. Generalized from data-kit/enrich_leads.py::write_outputs.
"""

from __future__ import annotations

import csv

# Shared columns appended to EVERY vertical's wide CRM CSV (<stem>_crm.csv), so
# a CRM import gets identity, verification and the enrichment facts without any
# vertical editing its own COLUMNS. Each tuple is (CSV header, record key); a
# field absent on a lead writes "". The XLSX keeps the vertical's lean column set.
# The full dictionary lives in docs/CRM_HANDOFF.md — keep the two in sync.
ENRICHED_COLUMNS: list[tuple[str, str]] = [
    # --- identity (dedupe on these, never on the name) ---
    ("id", "id"),
    ("fingerprint", "fingerprint"),
    ("source_id", "source_id"),
    # --- contact + verification ---
    ("Email", "email"),
    ("email_status", "email_status"),
    ("email_reason", "email_reason"),
    ("email_rejected", "email_rejected"),
    ("email_evidence", "email_evidence"),
    ("email_evidence_detail", "email_evidence_detail"),
    ("email_source_url", "email_source_url"),
    ("Phone (E.164)", "phone_e164"),
    ("State", "state"),
    ("Zip", "zip"),
    ("Latitude", "lat"),
    ("Longitude", "lon"),
    # --- qualification ---
    ("qualified", "qualified"),
    ("qualify_reason", "qualify_reason"),
    ("Confidence", "confidence"),
    ("Needs render", "needs_render"),
    # --- people ---
    ("owner_name", "owner_name"),
    ("Owner Title", "owner_title"),
    ("owner_source_url", "owner_source_url"),
    # --- socials ---
    ("facebook", "facebook"),
    ("instagram", "instagram"),
    ("linkedin", "linkedin"),
    ("twitter", "twitter"),
    ("youtube", "youtube"),
    # --- depth from the homepage ---
    ("Hours", "hours"),
    ("Services", "services"),
    ("Service Descriptions", "service_descriptions"),
    ("Reviews Rating", "reviews_rating"),
    ("Reviews Count", "reviews_count"),
    ("Reviews Quotes", "reviews_quotes"),
    ("Photo URLs", "photo_urls"),
    ("Founded Year", "founded_year"),
    ("Team Size", "team_size"),
    ("Category (normalized)", "category_normalized"),
    # --- site audit passthrough ---
    ("site_reachable", "site_reachable"),
    ("has_https", "has_https"),
    ("mobile_friendly", "mobile_friendly"),
    ("site_platform", "site_platform"),
    ("load_ms", "load_ms"),
    # --- email authentication posture of the website domain (DNS) ---
    ("mail_finding", "mail_finding"),
    ("mail_detail", "mail_detail"),
    ("spf", "spf"),
    ("dmarc", "dmarc"),
    # --- accessibility signal ---
    ("a11y_score", "a11y_score"),
    ("a11y_violations", "a11y_violations"),
    ("a11y_severity", "a11y_severity"),
    ("a11y_top_issues", "a11y_top_issues"),
    # --- provenance ---
    ("Suppressed by", "suppressed_by"),
    ("Enrich error", "enrich_error"),
]


def enriched_columns(base_columns: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Append ENRICHED_COLUMNS to a vertical's base columns for the wide CRM CSV.

    De-duplicated by record key (a vertical that already exports, say, "email"
    keeps its own column and is not given a duplicate), order-preserving: base
    columns first, then any enrichment column whose key isn't already present.
    """
    out = list(base_columns or [])
    have = {k for _, k in out}
    for header, key in ENRICHED_COLUMNS:
        if key in have:
            continue
        have.add(key)
        out.append((header, key))
    return out


def write_csv(leads: list[dict], columns: list[tuple[str, str]], path: str) -> str:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow([h for h, _ in columns])
        for r in leads:
            w.writerow([r.get(k, "") for _, k in columns])
    return path


def write_xlsx(
    leads: list[dict], columns: list[tuple[str, str]], path: str, title: str = "Leads"
) -> str:
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = openpyxl.Workbook()
    s = wb.active
    s.title = title[:31]
    HEAD_F = Font(name="Arial", bold=True, color="FFFFFF", size=11)
    HEAD_FILL = PatternFill("solid", start_color="1F4E78")
    BODY = Font(name="Arial", size=10)
    WRAP = Alignment(wrap_text=True, vertical="top")
    TIER_FILL = {
        "A": PatternFill("solid", start_color="C6EFCE"),
        "B": PatternFill("solid", start_color="FFEB9C"),
        "C": PatternFill("solid", start_color="FFC7CE"),
    }
    for i, (h, _) in enumerate(columns, 1):
        c = s.cell(row=1, column=i, value=h)
        c.font = HEAD_F
        c.fill = HEAD_FILL
        c.alignment = Alignment(horizontal="center", vertical="center")
        s.column_dimensions[get_column_letter(i)].width = max(10, min(48, len(h) + 8))
    tier_col = next((i for i, (_, k) in enumerate(columns, 1) if k == "tier"), None)
    for ri, r in enumerate(leads, 2):
        for i, (_, k) in enumerate(columns, 1):
            c = s.cell(row=ri, column=i, value=r.get(k))
            c.font = BODY
            c.alignment = WRAP
        if tier_col and r.get("tier") in TIER_FILL:
            s.cell(row=ri, column=tier_col).fill = TIER_FILL[r["tier"]]
    s.freeze_panes = "A2"
    if leads:
        s.auto_filter.ref = f"A1:{get_column_letter(len(columns))}{len(leads) + 1}"
    wb.save(path)
    return path


def write_outputs(leads, columns, stem: str, log=print) -> tuple[str, str]:
    # The CRM CSV is the WIDE file: the vertical's own columns plus the shared
    # identity / verification / enrichment columns a CRM import consumes. The
    # XLSX keeps the vertical's lean, human-readable column set for review.
    csv_path = write_csv(leads, enriched_columns(columns), f"{stem}_crm.csv")
    log(f"  -> {csv_path}")
    xlsx_path = write_xlsx(leads, columns, f"{stem}.xlsx")
    log(f"  -> {xlsx_path}")
    return csv_path, xlsx_path
