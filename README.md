<!-- mcp-name: io.github.Dukotah/leadgen -->
<p align="center">
  <img src="docs/img/banner.svg" alt="leadgen — free, no-key local-business lead generation" width="100%">
</p>

<p align="center">
  <a href="https://github.com/Dukotah/leadgen/releases/latest"><img src="https://img.shields.io/github/v/release/Dukotah/leadgen?color=28a745&label=download%20app&style=flat-square" alt="Download"></a>
  <a href="https://github.com/Dukotah/leadgen/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/Dukotah/leadgen/ci.yml?branch=main&label=tests&style=flat-square" alt="Tests"></a>
  <a href="https://github.com/Dukotah/leadgen/actions/workflows/codeql.yml"><img src="https://img.shields.io/github/actions/workflow/status/Dukotah/leadgen/codeql.yml?branch=main&label=CodeQL&style=flat-square" alt="CodeQL"></a>
  <img src="https://img.shields.io/badge/API%20keys-none-28a745?style=flat-square" alt="No API keys">
  <a href="docs/MCP.md"><img src="https://img.shields.io/badge/MCP-server-1f4e78?style=flat-square" alt="MCP server"></a>
  <img src="https://img.shields.io/badge/python-3.10%2B-1f4e78?style=flat-square" alt="Python 3.10+">
  <img src="https://img.shields.io/badge/license-MIT-1f4e78?style=flat-square" alt="MIT License">
</p>

<p align="center">
  <b>A free, open-source desktop app that finds local businesses that need your help<br>and hands your CRM clean, checked leads. No API keys. No accounts. No per-lead fees.</b>
</p>

<p align="center">
  <img src="docs/img/gui-results.png" alt="Lead Engine showing scored leads with email checks, download buttons and a sortable table" width="92%">
</p>

**Lead Engine** reads open business data (Overture Maps, OpenStreetMap, government
open data, the CMS provider registry), visits each business's website once, and
tells you who actually needs what you sell: no website, a Facebook-only presence,
a dead or insecure site, a do-it-yourself builder page. It checks each email address
before it reaches your CRM and gives every business a stable ID so you never import
the same one twice.

It runs entirely on your computer. Nothing is uploaded, nothing needs a login, and
because it reads open datasets instead of scraping Google or Yelp, there is no
account to get banned and no site terms to break.

- **Pick a kind of lead** (no website, no booking, no online menu, spoofable email, and 16 more) and
  **a kind of business** (plumbers, dentists, hair salons, or anything you type).
- **Or bring your own list.** Upload a spreadsheet and it audits each site, checks each
  email and scores the list.
- **Results you can trust.** Businesses with no real problem are left out, and
  addresses that would bounce or belong to someone else are removed (and kept in a
  separate column, so nothing is silently lost).
- **Keep what you find.** Every run is saved in a normal folder on your computer, with
  a history you can reopen, plus Excel, CSV, JSON and contact-card (.vcf) downloads.
- **Let your AI agent do it.** An MCP server and a plain-Python toolkit expose the
  same engine to Claude, Cursor, Codex and friends. See [For AI agents](#for-ai-agents).

---

## Get it

### 1. The desktop app (easiest, no Python)

Download the file for your system from the [**latest release**](https://github.com/Dukotah/leadgen/releases/latest),
double-click it, and a window opens.

| System | File |
|---|---|
| Windows | `LeadEngine-windows.exe` |
| macOS | `LeadEngine-macos` (right-click, then Open, the first time) |
| Linux | `LeadEngine-linux` (`chmod +x` it first) |

The files are not code-signed yet, so Windows SmartScreen and macOS Gatekeeper warn
once: choose "Run anyway" / "Open". See [`gui/BUILD_EXE.md`](gui/BUILD_EXE.md) for how
they are built, and verify what you downloaded:

```bash
sha256sum -c SHA256SUMS.txt --ignore-missing        # macOS: shasum -a 256 -c …
gh attestation verify LeadEngine-linux --repo Dukotah/leadgen
```

### 2. Install with Python (3.10+)

```bash
pipx install "leadgen[gui] @ git+https://github.com/Dukotah/leadgen"
leadgen-gui                     # opens the app; `leadgen` is the command-line tool
```

The `leadgen` name on PyPI belongs to an unrelated project, so install from GitHub as
shown. `leadgen-gui --browser` uses your web browser instead of a window, and
`leadgen-gui --serve` runs headless.

### 3. For an AI agent

```bash
# Nothing to install (needs uv): the client starts the server straight from GitHub
claude mcp add leadgen -- uvx --from "leadgen[mcp] @ git+https://github.com/Dukotah/leadgen" leadgen-mcp

# Or install it once
pipx install "leadgen[mcp] @ git+https://github.com/Dukotah/leadgen"
claude mcp add leadgen -- leadgen-mcp
```

It is listed in the [MCP Registry](https://registry.modelcontextprotocol.io) as
`io.github.Dukotah/leadgen`, and cloning this repo gives Claude Code the server
automatically through `.mcp.json`. Other clients: [docs/MCP.md](docs/MCP.md).

### 4. Docker

```bash
docker run --rm -p 5000:5000 -v "$PWD/lead-engine:/data" ghcr.io/dukotah/leadgen   # the app at http://localhost:5000
docker run --rm -i -v "$PWD/lead-engine:/data" ghcr.io/dukotah/leadgen leadgen-mcp  # the MCP server, for a client config
```

Images are built for amd64 and arm64 on every release and carry a signed build
attestation. `docker build -t leadgen https://github.com/Dukotah/leadgen.git` still works.

---

## Using the app

<p align="center">
  <img src="docs/img/gui-form.png" alt="The Lead Engine search form: kind of lead, area, type of business chips and data sources" width="92%">
</p>

1. **What should we look for?** Pick the kind of lead, such as "Local businesses that
   need a website".
2. **Where?** Type any city, county or metro. Optionally narrow to a **type of
   business**: click a chip or type your own ("plumber, hair salon"). Plurals and
   close synonyms are understood.
3. Press **Find leads**. Watch the progress, **Stop** it any time, or press
   **Try a sample** to see everything work offline first.
4. Sort, filter and choose columns in the table, mark leads contacted, then download.
   Everything is also saved to your **Lead Engine** folder (`Documents/Lead Engine`),
   and **Past runs** lets you reopen any earlier search.

Under **Advanced options**: how picky to be (clear problems only, balanced, or keep
everything), whether to check emails, how many sites to visit, and a contact address
that is added to the browser identity sent to each business's site so an owner who
sees you in their logs can reach you.

More detail: [`docs/GUI.md`](docs/GUI.md).

### What it is, and isn't

- It reads **open datasets**, not Google Maps or Yelp. Coverage is good for phone,
  address and website, and patchy for email: expect plenty of leads with a phone and
  a website but no email. Emails come from the business's own site when it lists one.
- The email check is **free and honest about its limits.** It confirms the domain can
  receive mail and that the address belongs to the business, which removes most
  bounces. It cannot prove a mailbox exists unless you turn on the optional SMTP
  probe (see below), and most home networks block that.
- It is a **prospecting tool for your own outreach**. See
  [Use it responsibly](#use-it-responsibly).

---

## For AI agents

Most people now ask an assistant to "find me plumbers in Austin without a website".
Lead Engine gives the assistant a tool that does that properly: from open data, with
no API keys, with the businesses qualified and the emails checked before anything
reaches a CRM, and with every run saved where the person can find it.

```bash
claude mcp add leadgen -- uvx --from "leadgen[mcp] @ git+https://github.com/Dukotah/leadgen" leadgen-mcp
```

Claude Desktop, Cursor, Windsurf and Codex take the same server as
`{"mcpServers": {"leadgen": {"command": "leadgen-mcp"}}}` after a `pipx install`,
or as the Docker image `ghcr.io/dukotah/leadgen`. The tools:

| Tool | Does |
|---|---|
| `find_leads` | Search an area for businesses with a real problem; returns scored, checked rows and the files written |
| `score_businesses` | Audit, check and score a list the agent already has |
| `audit_website` | One site: reachable, HTTPS, builder, owner, socials, hours, accessibility |
| `verify_email` / `verify_emails` | Would this bounce or reach the wrong company? Offline rules, then DNS |
| `block_contacts` / `ledger_stats` | Never return these again; what the ledger remembers |
| `check_sources`, `list_lead_types`, `list_sources`, `output_columns` | Discovery |
| `list_runs`, `get_run`, `sample_run` | History (shared with the desktop app) and an offline test run |

The same functions are plain Python (`from leadgen import agent`), so LangChain,
the OpenAI Agents SDK or your own loop can call them without MCP, and
`leadgen ... --print-json` prints leads as JSON for shell-tool agents. Setup for
each client, the Python API and the rules the server follows:
[`docs/MCP.md`](docs/MCP.md).

---

## Command line

```bash
python -m leadgen --list                                              # show the kinds of lead
python -m leadgen --vertical web_design --market "Austin, Texas" --out austin
python -m leadgen --vertical web_design --market austin_tx --category plumber electrician
python -m leadgen --vertical web_design --market austin_tx --strict        # undeniable problems only
python -m leadgen --vertical web_design --market austin_tx --no-qualify    # keep every business
python -m leadgen --vertical web_design --market austin_tx --count         # size the pull first
python -m leadgen --vertical web_design --market austin_tx --deep-contacts --exclude-seen
python -m leadgen dnc add --csv unsubscribes.csv                      # never contact these again
python -m leadgen --demo --out demo                                   # fully offline sample
```

Useful flags: `--category` (business types), `--no-verify-emails` skips the email gate,
`--smtp-probe` adds an SMTP mailbox check (needs outbound port 25 and
`LEADGEN_SMTP_HELO` / `LEADGEN_SMTP_FROM` set to a domain you control), `--format
jsonl json vcard report per-tier` writes extra outputs, `--json-summary` prints a
machine-readable summary for scripts. A market is a **saved key** (`austin_tx`,
`phoenix_az`, `tampa_fl`, `sonoma_county_ca`) or **any place name** we look up on
the fly.

Output: `<stem>_crm.csv` (wide, import-ready: identity, verification and every
enrichment column; see [`docs/CRM_HANDOFF.md`](docs/CRM_HANDOFF.md)) and
`<stem>.xlsx` (the lean review sheet, Tier A/B/C colored).

Demo mode runs the whole pipeline on five bundled sample businesses **offline**:

```text
 Tier  Score  Confidence   Business               Why it's a lead
 ────  ─────  ───────────  ─────────────────────  ─────────────────────────────────────
  A      64   undeniable   Summit Plumbing Co     NO WEBSITE; phone listed
  A      54   undeniable   Old Town Auto Repair   site unreachable / dead; phone listed
  A      49   undeniable   Bella Hair Studio      social/directory only (facebook.com); phone listed
  B      30   provisional  Sunrise Cafe           maybe not mobile-friendly; DIY builder (Wix); needs render to confirm
              — dropped —  Evergreen Dental       reachable HTTPS site, no obvious issues
```

The fifth business never reaches the export: the **qualify gate** drops leads with
no real problem so your CRM only receives businesses worth a call.

### What makes a lead "reliable" here

Every row that reaches `<stem>_crm.csv` has been through these checks, all free and
key-less:

| Check | What it does | Where |
|---|---|---|
| **Qualify gate** | Separates *undeniable* problems (no site, social-only, dead, HTTP-only, broken SSL) from *suspects* (no viewport tag, slow, DIY builder, stale footer) and drops clean sites. Suspects are kept but flagged `needs_render`. | `leadgen/qualify.py` |
| **Email gate** | Never `.gov/.edu/.mil`. The address must belong to the business (its own domain or a personal mailbox), not the web agency or directory that published it. Then a DNS MX lookup drops domains that cannot receive mail, and the business's own pages are checked for the address: published there and MX-valid is `deliverable`; on a dead site, `risky`. Rejects move to `email_rejected`; `email` only ever holds something you could send to. Optional SMTP mailbox probe. | `leadgen/email_rules.py`, `leadgen/deliverability.py`, `leadgen/presence.py` |
| **Contacts and posture** | With *deep contacts* on, up to four contact / about / team pages per business are read for an owner and an address. Every website domain's SPF/DMARC records are read from DNS, so an IT or security pitch can open with a checkable fact. | `leadgen/contacts.py`, `leadgen/mail_security.py` |
| **The ledger** | Every exported business is remembered; anyone you block (unsubscribed, bounced, do-not-call) is matched on id, name, email or phone and never returned again. | `leadgen/ledger.py` |
| **Stable identity** | `id` is the source's durable key (Overture GERS id, OSM node/way, NPI number) namespaced by source, with a name+phone fallback; `fingerprint` is a content hash that survives re-runs. Dedupe on these, never on the name. | `leadgen/identity.py` |
| **Extractors** | Owner / decision-maker, socials, hours, services, reviews, photos, founding year, team size and an accessibility score, all parsed from the one homepage the audit already fetched. Drop a file in `leadgen/extractors/` to add one. | `leadgen/extractors/` |
| **Politeness and safety** | One homepage fetch per business, an identifiable user agent, robots.txt honoured, at most one request per second per host. Only public web addresses are ever fetched, including across redirects, so a crafted record cannot point the tool at your router. | `leadgen/robots.py`, `leadgen/net.py`, `leadgen/audit.py` |

---

## Data sources

All free, **no API keys**. Each returns the same normalized record shape, so the
rest of the pipeline is source-agnostic. Pick any combination with `--sources`:

| Source | What it is | Needs | License |
|---|---|---|---|
| **overture** | Meta/Microsoft/Amazon's open Places dataset, by bbox over S3 | `duckdb` | CC-BY 4.0 |
| **osm** | live businesses via Overpass — every named shop/craft/office + key amenities | nothing | ODbL |
| **socrata** | recently-licensed businesses from city/county Socrata open-data portals | nothing | per-portal |
| **npi** | every US healthcare provider (dentists/doctors/clinics/pharmacies) from CMS's registry | nothing | public domain |
| **arcgis** | business-license layers published on ArcGIS (point it at a layer URL) | nothing | per-publisher |
| **foursquare** | ~100M places w/ website+phone+socials via the open source.coop mirror | `duckdb` | Apache-2.0 |

```bash
python -m leadgen --vertical web_design --market "Boulder, Colorado" --sources overture osm socrata npi
```

Notes:
- **osm** is the broadest no-key *live* source — all shops, trades, offices, and
  business-y amenities (restaurants, clinics, hotels, …), not a hardcoded list.
- **npi** has no website field by design, which makes its records prime
  "needs-a-website" leads. Filter specialties with `config["npi_taxonomies"]`
  (e.g. `["Dentist", "Chiropractor"]`).
- **socrata** / **arcgis** are open *government* data: structured but per-
  jurisdiction and patchy. Point them at specific datasets via
  `config["socrata_datasets"]` / `config["arcgis_layers"]` (a `…/FeatureServer/0`
  URL from hub.arcgis.com) for reliable results.
- **foursquare** is the deepest coverage *and the slowest* — the open mirror can't
  be pruned by area, so a query scans the whole dataset (~1–2 min). It's a frozen
  2024-11-19 snapshot. Use it as an opt-in deep pass, not your default. (Foursquare's
  own live S3 bucket is now account-gated; the source.coop mirror is the no-key path.)

---

## Add your own vertical

A vertical is a plain dataclass — no subclassing. Drop one file in
`leadgen/verticals/`, call `register(...)`, and it appears in the CLI and GUI:

```python
from leadgen import register, Vertical


def _score(rec):
    score, why = 0, []
    if not rec.get("website"):
        score += 60
        why.append("NO WEBSITE")
    return score, ("A" if score >= 40 else "C"), "; ".join(why)


register(
    Vertical(
        key="my_vertical",
        label="What I'm prospecting for",
        osm_tags=["shop=bakery", "amenity=cafe"],
        score_fn=_score,
        columns=[
            ("Tier", "tier"),
            ("Score", "score"),
            ("Business", "name"),
            ("Phone", "phone"),
            ("Website", "website"),
            ("Why", "why"),
        ],
    )
)
```

Optional hooks: `enrich_fn` (visit each site for more signal), `opener_fn` (draft
a pitch), `suppression_fn` (drop businesses already served by a competitor),
`qualify_fn` (decide which leads are really in need — see the gate above). The
full walkthrough — including the optional website-audit and competitor-suppression
helpers — is in **[`docs/ADD_A_VERTICAL.md`](docs/ADD_A_VERTICAL.md)**, and
[`leadgen/verticals/web_design.py`](leadgen/verticals/web_design.py) is the
reference implementation.

---

## Tests & quality gates

Everything is offline; no network is required. CI runs the same commands on Python
3.10 to 3.13 across Linux, macOS and Windows, builds the desktop app and drives it
through its real API, and runs CodeQL:

```bash
pip install -e ".[dev,gui]"
pytest                          # ~500 offline tests, including the GUI server, in a few seconds
ruff check . && ruff format --check .
mypy leadgen
python scripts/smoke_frozen.py dist/LeadEngine     # after: pyinstaller gui/LeadEngine.spec
```

---

## Use it responsibly

This is a prospecting tool for **your own outreach**. A few ground rules baked
into the design and worth stating plainly:

- **It ships no data.** The repo is a tool; lead files are generated per run and
  live in your Lead Engine folder, not in the repo. Don't commit scraped contact data to a public repo.
- **Respect the sources.** Overture is CC-BY (credit "Overture Maps Foundation"
  in derived work); OSM is ODbL. The website audit fetches each homepage once with
  a polite, identifiable user-agent — set `LEADGEN_UA` to your own contact string.
- **Mind the law where you operate.** Reselling scraped personal contact data can
  trigger data-broker registration (e.g. California's DELETE Act) and anti-spam
  rules (CAN-SPAM, CASL, GDPR). Generating a call list for your own business is a
  very different thing from selling one — know which you're doing.

Full guidance, per-source licenses, and attribution notes: [`docs/RESPONSIBLE_USE.md`](docs/RESPONSIBLE_USE.md).

---

## More docs

The same pages as a searchable site: **https://dukotah.github.io/leadgen/** (with
`/llms.txt` and `/llms-full.txt` for assistants that read documentation).


- [`docs/MCP.md`](docs/MCP.md) — the MCP server and Python toolkit for AI agents
- [`docs/GUI.md`](docs/GUI.md) — the app, step by step, and where everything is stored
- [`docs/CRM_HANDOFF.md`](docs/CRM_HANDOFF.md) — the CSV contract: every column, how to dedupe, how to import
- [`docs/COOKBOOK.md`](docs/COOKBOOK.md) — worked recipes, one per use case
- [`docs/ADD_A_VERTICAL.md`](docs/ADD_A_VERTICAL.md) — build your own vertical
- [`docs/RESPONSIBLE_USE.md`](docs/RESPONSIBLE_USE.md) — licenses, attribution, anti-spam
- [`docs/ROADMAP.md`](docs/ROADMAP.md) — 100 planned improvements
- [`CONTRIBUTING.md`](CONTRIBUTING.md) · [`CHANGELOG.md`](CHANGELOG.md)

---

## License

MIT — see [`LICENSE`](LICENSE). Data you collect carries its source's license
(Overture: CC-BY 4.0; OSM: ODbL); attribute accordingly if you publish derived work.
