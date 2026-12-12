# Changelog

All notable changes to this project are documented here. Format follows
[Keep a Changelog](https://keepachangelog.com/); this project aims for
[Semantic Versioning](https://semver.org/).

## [1.4.1] - 2026-12-12

Distribution only; no behaviour changes. Everything an agent, a directory or a
search engine needs to find and start Lead Engine without a human in the loop.

### Added
- **Container image** `ghcr.io/dukotah/leadgen` (amd64 + arm64), built, attested and
  pushed on every release. Runs the app (`-p 5000:5000`) or the MCP server
  (`docker run --rm -i … leadgen-mcp`).
- **MCP Registry entry** `io.github.Dukotah/leadgen`, published from `server.json`
  on every release via GitHub OIDC. `glama.json` for the Glama directory.
- **Zero-install agent setup** with `uvx --from "leadgen[mcp] @ git+…" leadgen-mcp`,
  and a project-level `.mcp.json` so cloning the repo gives Claude Code the server.
- **Docs site** at https://dukotah.github.io/leadgen/ (Material for MkDocs) with
  `/llms.txt`, `/llms-full.txt`, `/server.json`, `robots.txt` and a sitemap.
- `CITATION.cff`, richer PyPI classifiers and project URLs, an optional PyPI
  trusted-publishing job (off until the `PYPI_PUBLISH` variable is set).

### Changed
- The Docker image now includes the MCP extra and carries the OCI labels the
  registry checks.

## [1.4.0] - 2026-12-11

The "in-house" release: four upgrades that ran in a private fork for months,
rewritten for the public tool. Still free, still no API keys.

### Added
- **Email evidence from the business's own site.** The email gate now checks
  whether the exact address is published on pages the pipeline already fetched
  (plain or lightly obfuscated: "name [at] domain"). An address that is both
  MX-valid and published becomes `deliverable`; an own-domain address on a dead
  or parked site becomes `risky`. New columns `email_evidence` (published |
  domain_published | consumer | not_published | site_dead | no_site),
  `email_evidence_detail` and `email_source_url`. (`leadgen/presence.py`)
- **Look harder for a person and an email.** `--deep-contacts` (app checkbox,
  agent `deep_contacts`) reads up to four contact / about / team pages per
  business that lacks an email or an owner, politely (same host only, robots,
  pacing, public addresses), and runs the same extractors over them. New column
  `owner_source_url`. (`leadgen/contacts.py`)
- **Email-security posture.** Every real website domain's SPF and DMARC records
  are read from DNS (two TXT lookups, nothing sent): `mail_finding` (no_spf |
  dmarc_missing | dmarc_none | spf_soft | ok), `mail_detail`, `spf`, `dmarc`.
  `--no-mail-security` turns it off. (`leadgen/mail_security.py`)
- **New kind of lead: `email_security`.** Businesses anyone could send mail as:
  an honest, checkable opener for IT and security services. 20 verticals now.
- **The contact ledger.** A SQLite file in your Lead Engine folder remembers
  every business a run exported (`seen`) and every email, phone or name you
  block (`unsubscribed`, `bounced`, `complained`, `do_not_call`, `blocked`). A
  lead matches on ANY identity, so an unsubscribed address is caught even under
  a different business name. Blocked contacts are always dropped; `--exclude-seen`
  (app checkbox, agent `exclude_seen`) also drops past results. `--dnc FILE.csv`
  blocks everything in a CSV; `leadgen dnc add|stats|clear|export` manages it;
  agents get `block_contacts` and `ledger_stats`. (`leadgen/ledger.py`)
- `audit_website` (agent/MCP) now reports the mail posture and takes `deep_contacts`.

### Not brought over, on purpose
Paid email-verifier integrations, the SMTP mailbox probe of consumer providers,
the Microsoft login probe, sending/canary plumbing and anything tied to one
company's CRM. They need API keys, send traffic to providers who did not ask for
it, or are not a prospecting tool's business.

## [1.3.0] - 2026-12-11

The "agents" release: the engine is now a tool an AI assistant can call.

### Added
- **MCP server** (`leadgen-mcp`, `leadgen mcp`, `python -m leadgen.mcp_server`;
  `pip install "leadgen[mcp]"`). Thirteen tools over stdio: `find_leads`,
  `score_businesses`, `audit_website`, `verify_email`, `verify_emails`,
  `check_sources`, `list_lead_types`, `list_sources`, `output_columns`,
  `list_runs`, `get_run`, `sample_run`, `about`. Structured JSON results, readable
  error messages for bad input, server instructions that tell the model how to
  use it well. Works in Claude Code, Claude Desktop, Cursor, Windsurf and Codex
  (`docs/MCP.md`).
- **Agent toolkit** (`leadgen/agent.py`): the same functions as plain Python with
  JSON-safe arguments and results, for any framework. Runs save to the same
  `Lead Engine` folder and history as the desktop app, so a person can open what an
  agent found.
- `--print-json`: the command line prints leads as a JSON array on stdout and
  sends its log to stderr, for shell-tool agents and scripts.
- `AGENTS.md`, `llms.txt` and a Claude Code skill (`.claude/skills/leadgen`).
- Release notes are generated from this changelog.

### Changed
- One run, one code path: `leadgen/runs.py::execute_run` is now shared by the
  desktop app, the command line and the agent toolkit (the GUI module shrank by
  half). `parse_params`, `project` and `tier_counts` moved there.

## [1.2.0] - 2026-12-07

The "personal tool" release: the desktop app is now a complete, safe, installable
workflow, not just a front end for the engine.

### Added
- **Business type.** Say what kind of business you want ("plumber, hair salon") in
  the app (chips or free text), with `--category` on the command line, or
  `categories = [...]` in `leadgen.toml`. Each source gets the right query (Overture
  and Foursquare category filters, OpenStreetMap tag filters, NPI taxonomies) and
  every record is re-checked by whole word, so "bar" never matches "barber".
  Plurals and ~35 groups of synonyms are understood; unknown words are used as typed.
- **Score your own list.** Upload a CSV of businesses in the app (or use
  `--sources localfile`) and it audits each site, checks each email and scores the
  list, with no area search. Column headings are now matched the way a person reads
  them ("Business Name", "E-mail", "Web Site"), and email and category columns are
  recognised (they were ignored before).
- **`leadgen-gui` and `leadgen gui`**, plus `python -m leadgen.gui`. The interface
  now lives in the installable package (`leadgen/gui/`), so
  `pipx install "leadgen[gui] @ git+https://github.com/Dukotah/leadgen"` includes it.
  Options: `--browser`, `--serve` (headless), `--port`, `--host`, `--data-dir`.
- **Stop button.** `run_pipeline(..., cancel=event)` stops cleanly between sources and
  stages (`RunCancelled`); the app shows it as Stop.
- **Past runs.** Every run is saved (the 50 newest) and can be reopened, downloaded
  or deleted from the app, and survives a restart.
- **More downloads and a visible folder.** JSON and contact-card (.vcf) beside Excel
  and CSV; a **Open folder** button; the path is always shown.
- **A better results table.** Email, a colored email-check pill, clickable websites
  and socials, friendlier headings, sensible default columns, an "emails found" tile.
- **How picky / check emails** controls, and a **contact** setting that really is
  added to the User-Agent (the field existed but did nothing).
- **Packaged-app smoke test** (`scripts/smoke_frozen.py`) run in CI on every pull
  request and on every release build: it starts the binary, runs the demo through its
  real API and verifies the page, extractors, dnspython and data folder were bundled.
- **Screenshots** in the README and docs, `docs/GUI.md`, and
  `scripts/capture_screenshots.js` to regenerate them from the offline sample.
- The demo cafe page now carries an owner, socials, opening hours and a founding
  year, so the demo shows the extractors working.

### Fixed
- **Downloads did nothing in the native window.** The window toolkit blocks downloads
  unless asked; they are now enabled.
- **The packaged app wrote your files into a temp folder** that is deleted when the
  app closes. Files and history now live in `Documents/Lead Engine` (override with
  `LEADGEN_DATA_DIR` or `--data-dir`). Earlier runs are not migrated.
- **Settings, the intro tour and "contacted" marks were forgotten on every launch** in
  the native window (it ran in private mode). Its storage is now persisted.
- **Results sent to the page included every business's full homepage HTML**, which
  made large runs sluggish. Only the displayed columns are sent now.
- The form defaulted to an arbitrary search ("Auto-service shops") because choices
  were alphabetical; the flagship web-design search is first. Step numbers no longer
  skip when the competitor box is hidden.

### Security
- The local server now refuses DNS-rebinding hosts and cross-site requests, sends
  CSP / frame / referrer headers, serves downloads only from the exports folder, and
  uses unguessable job ids. Details in `SECURITY.md`.
- Only **public web addresses** are fetched (including every redirect hop) for site
  audits and competitor pages; private, loopback, link-local and internal names are
  refused. Website values come from third-party datasets, so this closes a way to
  aim the tool at your own network.
- Uploads are size-limited, numbers are clamped and sources are whitelisted.

### Changed
- One run at a time (a second request gets a clear message instead of starting a
  duplicate). The GUI server tests moved into the main `pytest` suite;
  `python gui/test_gui.py` no longer exists. `gui/*.py` are now thin launchers.

## [1.1.1] - 2026-11-30

### Fixed
- **The GUI would not start on a stock Windows console.** `gui/app.py` printed an
  arrow in its startup banner, and a default `cmd.exe` / PowerShell window
  reports cp1252, so the process died with `UnicodeEncodeError` on its very
  first line - `gui/run.bat` looked like it did nothing. The CLI already
  guarded against this inline; that guard is now `leadgen/console.py`
  (`enable_utf8()`), called by every entry point, and the entry points keep
  their console strings ASCII so the output stays readable where UTF-8 cannot be
  rendered at all. `gui/launch.py` was the worst case: its ellipsis crashed the
  packaged .exe while it was reporting a startup failure.

## [1.1.0] - 2026-11-30

The "reliable leads" release: every row that reaches the CRM CSV is qualified,
its email is verified, and it carries a stable identity. Still free, still no
API keys.

### Added
- **Qualify gate** (`leadgen/qualify.py`, `Vertical.qualify_fn`, `--no-qualify`,
  `--strict`). Separates undeniable web problems from suspects and drops clean
  sites before export; the verdict is recorded on every lead.
- **Email gate** (`leadgen/email_rules.py`, `leadgen/deliverability.py`,
  `--no-verify-emails`, `--smtp-probe`). Blocked TLDs, the wrong-organization
  rule and a key-free MX lookup; rejects move to `email_rejected`. Optional SMTP
  mailbox probe with catch-all detection, off unless you configure your own HELO
  / MAIL FROM. `python -m leadgen.deliverability` filters an existing CSV.
- **Stable identity** (`leadgen/identity.py`): `id` from the source's durable key
  (Overture GERS id, OSM node/way, NPI number, Foursquare place id, Wikidata QID)
  plus a content `fingerprint`; both on every exported row.
- **Extractor registry** (`leadgen/extractors/`): owner, email, socials, hours,
  services, reviews, photos, founding year/team size and an accessibility score,
  all parsed from the already-fetched homepage. Drop in a file to add one.
- **Wide CRM CSV**: `<stem>_crm.csv` now appends identity, verification,
  qualification, enrichment and site-audit columns to every vertical's own
  columns. Documented in `docs/CRM_HANDOFF.md`. The XLSX stays lean.
- **Politeness**: robots.txt honoured (`leadgen/robots.py`, fail-open,
  `LEADGEN_IGNORE_ROBOTS=1` to bypass) and per-host pacing
  (`LEADGEN_HOST_INTERVAL`, default 1s) on every homepage fetch.
- **Source reliability**: Socrata / NPI / ArcGIS requests retry transient
  failures with backoff; Overture release detection validates the pinned
  fallback instead of silently streaming a dead release.
- `--demo` CLI flag; `category_normalized` and `phone_e164` on every lead.
- `dnspython` is a core dependency (MX lookups).

### Changed
- `web_design` now derives tier and keep/drop from the same `qualify.assess`
  facts: HTTP-only is undeniable (Tier A), DIY/slow/no-viewport are provisional
  (Tier B, `needs_render`), clean HTTPS sites are dropped by the gate.
- The demo cafe is served over HTTPS so the demo shows a provisional lead.

### Fixed
- **Python 3.10 support** — the CLI imported `tomllib` (3.11+) unconditionally, so
  `python -m leadgen` crashed on 3.10 even though the package declared 3.10
  support. The `tomli` backport is now pulled in on 3.10.
- **Docker image was unreachable** — the server bound `127.0.0.1` inside the
  container, so `docker run -p 5000:5000` never answered. The GUI now honours
  `LEADGEN_HOST` (container default `0.0.0.0`; everywhere else still loopback).
- `pytest` from the repo root crashed collecting `gui/test_gui.py`
  (`SystemExit` at import). The engine suite is now the default `testpaths`, and
  the GUI test skips properly under pytest when Flask is missing.
- Project URLs in `pyproject.toml` pointed at a non-existent `leadgen/leadgen`
  repository; `SECURITY.md` carried a placeholder contact address.

### Changed
- Removed the unused `web_verify()` DuckDuckGo search scraper and its
  connectivity probe. It sent a spoofed browser User-Agent to a search engine,
  which contradicts the project's own "no ToS-violating scraping" rule.
- Overture / Foursquare DuckDB queries bind the bounding box as parameters
  instead of interpolating it into SQL.
- The default `cold_email` opener signs off with a `{sender}` token instead of
  a hard-coded personal name.
- `run_pipeline.last_outputs` is still set for backwards compatibility, but
  `leadgen.pipeline.last_outputs()` is the typed way to read it.
- Dockerfile: pinned `python:3.12-slim`, runs as a non-root user, adds a
  `HEALTHCHECK`, and copies only what the image needs.
- Whole codebase formatted with `ruff format` and lint-clean under the
  `pyproject.toml` ruff rule set the repo already declared.

### Added
- CI: ruff lint + format check, mypy, a 3.10–3.13 × Linux/macOS/Windows test
  matrix with coverage, an sdist/wheel build check, and a CodeQL workflow.
- Dependabot for GitHub Actions and Python dependencies.
- Release builds now attach `SHA256SUMS.txt` and a GitHub build-provenance
  attestation (SLSA) so downloads can be verified; release notes are generated.
- `pip install -e ".[dev]"` extra with every tool CI uses; `.editorconfig`.

## [1.0.0] - 2026-06-11

The first release. A universal, **key-free** local-business lead engine.

### Engine
- Pipeline: collect → dedupe → enrich → suppress → score → export, driven by
  swappable **verticals** (a dataclass + `register()`).
- Phone normalization, closed-business filtering, and **cross-source dedupe**
  (merge by phone, or same-name + nearby). Optional helpers: address parsing,
  chain detection, field-confidence, do-not-contact lists, cross-run dedupe.
- Website auditing (HTTPS / mobile / load / DIY-builder), website signals (email
  finder, copyright-year, e-commerce / booking detection, social handles), and a
  0–100 scoring helper with reason tags.
- Reliability + history: retry/backoff, per-host rate limiting, parallel collect,
  an optional TTL HTTP cache, and a SQLite run store.

### 19 verticals
`web_design`, `seo_audit`, `social_only`, `restaurants`, `home_services`,
`no_ssl`, `healthcare_web`, `directory_only`, `ecommerce_ready`, `booking_gap`,
`outdated_site`, `social_media_mgmt`, `new_business`, `restaurant_menu_gap`,
`auto_services`, `fitness_wellness`, `pet_services`, `beauty`,
`professional_services` — plus a scaffolder (`scripts/new_vertical.py`).

### 10 no-key data sources
`overture`, `osm` (all shops/crafts/offices + key amenities), `socrata`, `npi`
(healthcare), `arcgis`, `foursquare` (deep/slow mirror), `wikidata`, `ckan`,
`localfile` (your own CSV/XLSX), `url_csv` (a public CSV URL).

### Ways to run
- Python library, CLI (`python -m leadgen`, with `--count`, `--list-markets`,
  `--format`, `--config`, `--weight`, `--json-summary`, quiet/verbose/log-file),
  a Flask / desktop GUI, and an offline demo.
- GUI: live search, sortable/choosable columns, recent runs, run queue, dark
  mode, settings, first-run tour, click-to-call / copy, mark-contacted,
  export-the-filtered-view.

### Output & config
- CRM-ready CSV + color-tiered XLSX, plus JSON/JSONL, vCard, per-tier splits, a
  Markdown report, TSV, CRM-header presets, de-duplicated master-CSV append, and
  outreach opener templates.
- `leadgen.toml` config files (see `leadgen.example.toml`).

### Packaging & project health
- `pyproject.toml` (pip/pipx + ruff/black), `Dockerfile`, pre-commit, mypy,
  cross-platform build workflow, and CI running the suites on every push/PR.
- Docs: README, COOKBOOK, ADD_A_VERTICAL, RESPONSIBLE_USE, ROADMAP (100 items),
  TESTING; CONTRIBUTING, SECURITY, CODE_OF_CONDUCT, issue/PR templates.
- ~245 offline tests across 21 suites (incl. recorded-response source tests) + a
  GUI end-to-end test. The repo ships **no scraped data** (enforced by
  `.gitignore`).

[1.4.1]: https://github.com/Dukotah/leadgen/compare/v1.4.0...HEAD
[1.4.0]: https://github.com/Dukotah/leadgen/compare/v1.3.0...v1.4.0
[1.3.0]: https://github.com/Dukotah/leadgen/compare/v1.2.0...v1.3.0
[1.2.0]: https://github.com/Dukotah/leadgen/compare/v1.1.1...v1.2.0
[1.1.1]: https://github.com/Dukotah/leadgen/compare/v1.1.0...v1.1.1
[1.1.0]: https://github.com/Dukotah/leadgen/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/Dukotah/leadgen/releases/tag/v1.0.0
