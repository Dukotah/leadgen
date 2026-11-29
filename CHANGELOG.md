# Changelog

All notable changes to this project are documented here. Format follows
[Keep a Changelog](https://keepachangelog.com/); this project aims for
[Semantic Versioning](https://semver.org/).

## [Unreleased]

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

[Unreleased]: https://github.com/Dukotah/leadgen/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/Dukotah/leadgen/releases/tag/v1.0.0
