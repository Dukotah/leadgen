# CRM handoff — the `<stem>_crm.csv` contract

`python -m leadgen … --out <stem>` writes two files. **`<stem>.xlsx`** is the
vertical's lean review sheet. **`<stem>_crm.csv`** is the wide, import-ready file
this page documents: the vertical's own columns first, then the shared columns
below (`leadgen/export.py::ENRICHED_COLUMNS`). A column is present on every row and
blank when the fact is unknown. UTF-8, comma-delimited, header row.

## The three rules

1. **Dedupe on `id`, fall back to `fingerprint`. Never on the name.** Names
   collide and drift between sources; `id` and `fingerprint` do not.
2. **Only send to `email`.** Anything in `email_rejected` failed a rule and would
   bounce or reach a stranger. `email_status` says how much was proven.
3. **Filter on `qualified == yes` and sort by `Score`.** Leads that are not really
   in need were already dropped unless the run used `--no-qualify`.

## Identity

| Column | Meaning |
|---|---|
| `id` | Primary key. `overture:<GERS id>`, `osm:node/123`, `npi:1234567890`, `foursquare:<place id>`, `wikidata:Q…`, or `k:<normalized name>:<phone digits>` when the source has no durable id. |
| `fingerprint` | 12-hex hash of normalized name + site host + phone digits + city. Stable across re-runs and sources. |
| `source_id` | The raw id inside the source dataset, un-namespaced. |
| `Source`, `Source URL` | Which dataset produced the row and a link back to it (vertical columns). |

## Contact and verification

| Column | Meaning |
|---|---|
| `Email` / `email` | The best address that passed every gate. Blank if none did. |
| `email_status` | `deliverable` (consumer mailbox provider, or SMTP accepted on a non-catch-all domain) · `risky` (catch-all domain, legacy freemail) · `unknown` (MX present, mailbox not probed — the normal MX-only verdict) · `rejected` (offline rule) · `unverified` (demo / gate skipped). `invalid` and `undeliverable` never appear here because those addresses are moved out. |
| `email_reason` | Human explanation of the status. |
| `email_rejected` | The address that was removed, so nothing is silently lost. |
| `email_evidence` | `published` (the exact address is on the business's own live site) · `domain_published` (the site shows a different same-domain mailbox) · `consumer` (personal mailbox provider) · `not_published` · `site_dead` · `no_site`. Published + MX-valid is reported as `deliverable`. |
| `email_evidence_detail` | Which page, or why not. |
| `email_source_url` | The page the address was read from, when it came from the business's own site (blank when it came from the dataset). |
| `Phone`, `Phone (E.164)` | As collected, and the validated `+1…` form for dialing. |
| `State`, `Zip`, `Latitude`, `Longitude` | Location fields not every vertical shows in its sheet. |

## Qualification

| Column | Meaning |
|---|---|
| `Tier`, `Score`, `Why a lead`, `Pitch` | The vertical's outreach ranking, reasons and suggested opener. |
| `qualified` | `yes` for every exported row (dropped rows are not written). `no` only with `--no-qualify`. |
| `qualify_reason` | Why it was kept: the undeniable defect, or `provisional (needs render): …`. |
| `Confidence` | `undeniable` · `provisional` · `none`. |
| `Needs render` | `yes` when the problem is a suspicion a browser render should confirm before you lean on it. |

## Enrichment (from the one homepage fetch)

| Column | Meaning |
|---|---|
| `owner_name`, `Owner Title` | Decision-maker found on the homepage or, with deep contacts on, a contact/about/team page. |
| `owner_source_url` | The page the person was read from. |
| `facebook`, `instagram`, `linkedin`, `twitter`, `youtube` | Social profile URLs linked from the site. |
| `Hours` | Opening hours (JSON-LD or visible text). |
| `Services`, `Service Descriptions` | Pipe-separated offerings and their one-line descriptions. |
| `Reviews Rating`, `Reviews Count`, `Reviews Quotes` | Ratings and testimonials published on the site itself. |
| `Photo URLs` | Up to five real content images (logos, icons and pixels excluded). |
| `Founded Year`, `Team Size` | From "since 1998" / "est. 2004" phrasing and team pages. |
| `Category (normalized)` | One clean bucket (`plumbing`, `cafe`, `dentist`, …) beside the raw `Category`. |

## Email security (the website domain, from DNS)

| Column | Meaning |
|---|---|
| `mail_finding` | `no_spf` · `dmarc_missing` · `dmarc_none` · `spf_soft` · `ok`. Blank when the business has no domain of its own. |
| `mail_detail` | The finding in one plain sentence, safe to quote to the owner. |
| `spf`, `dmarc` | The records as published (truncated). |

## Site audit

| Column | Meaning |
|---|---|
| `site_reachable`, `has_https`, `mobile_friendly` | `yes` / `no`, blank if the site was never fetched. |
| `site_platform` | Wix, Squarespace, WordPress, Shopify, … when detected. |
| `load_ms` | Homepage fetch time. |
| `a11y_score`, `a11y_violations`, `a11y_severity`, `a11y_top_issues` | A heuristic accessibility scan of the HTML (missing alt text, labels, language, …). Blank when not scanned. |

## Provenance

| Column | Meaning |
|---|---|
| `Suppressed by` | The competitor whose published client list already names this business. |
| `Enrich error` | Set when the homepage fetch or an extractor failed; the row is still exported. |

## Suggested import mapping

```
dedup_key      <- id            (fallback: fingerprint)
name           <- Business
email          <- Email          (status: email_status)
phone          <- Phone (E.164)
website        <- Website
owner          <- owner_name
city/state/zip <- City / State / Zip
score, tier    <- Score, Tier
why            <- Why a lead
tags           <- Confidence, Category (normalized), site_platform, email_status
raw            <- keep the whole row for audit
```

Need HubSpot / Pipedrive / Mailchimp header names? `leadgen/exporters.py` has
`write_crm_csv(leads, path, preset)`. Need a different shape entirely? Everything above is a plain
key on the lead dict returned by `run_pipeline()`.
