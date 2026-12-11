# Notes for AI agents working in or with this repository

Lead Engine (package `leadgen`) finds local businesses that need help, from free
open data, with no API keys. If you were asked to *use* it to find leads, read
[docs/MCP.md](docs/MCP.md): install with `pipx install "leadgen[mcp] @
git+https://github.com/Dukotah/leadgen"`, connect `leadgen-mcp`, call
`find_leads`. From Python, `from leadgen import agent`.

If you were asked to *change* it:

- Run `pip install -e ".[dev,gui,mcp]"`, then `pytest` (offline, a few seconds),
  `ruff check . && ruff format --check .`, `mypy leadgen`. All three must pass.
- The engine is `leadgen/pipeline.py`. One run for every front end is
  `leadgen/runs.py::execute_run`; the desktop app (`leadgen/gui/`), the agent toolkit
  (`leadgen/agent.py`) and the MCP server (`leadgen/mcp_server.py`) are thin layers
  over it. Add behaviour there, not in a front end.
- The email gate is `leadgen/deliverability.py` + `leadgen/email_rules.py` +
  `leadgen/presence.py`; contact pages are `leadgen/contacts.py`; SPF/DMARC is
  `leadgen/mail_security.py`; the seen / do-not-contact ledger is `leadgen/ledger.py`.
- Data sources live in `leadgen/sources.py` and `leadgen/extra_sources.py`; a source
  must need no API key and respect its licence. Kinds of lead are `leadgen/verticals/`
  (see `docs/ADD_A_VERTICAL.md`); homepage extractors are `leadgen/extractors/`.
- Hard rules (see CONTRIBUTING.md): never commit scraped data or real business
  contacts, even in tests or fixtures; never add scraping of Google, Yelp or other
  sites that forbid it; keep every network fetch behind `leadgen.audit.polite_get`
  (robots.txt, pacing, public addresses only).
- The GUI page is `leadgen/gui/index.html`; its JavaScript must escape every value
  from a lead (they come from third-party datasets). `node --check` the script
  after editing. Screenshots come from the offline sample (`scripts/capture_screenshots.js`).
- Version lives in `leadgen/_version.py` and `pyproject.toml` (a test checks they
  match); changes go in `CHANGELOG.md` under the next version.
