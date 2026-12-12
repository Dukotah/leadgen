# Lead Engine for AI agents (MCP)

Lead Engine ships an [MCP](https://modelcontextprotocol.io) server, so an agent can
prospect from open data with no API keys: search an area, score a list it already
has, audit one website, check emails, and reopen past runs. Everything runs on your
machine and lands in your `Lead Engine` folder, the same place the desktop app uses.

## Install

Three ways, pick one:

```bash
# A. No install. uv fetches and caches the package the first time a client starts it.
uvx --from "leadgen[mcp] @ git+https://github.com/Dukotah/leadgen" leadgen-mcp --version

# B. Install once (pipx keeps it isolated; pip works too)
pipx install "leadgen[mcp] @ git+https://github.com/Dukotah/leadgen"
leadgen-mcp --version

# C. Docker. Mount a folder so exports and run history survive the container.
docker run --rm -i -v "$PWD/lead-engine:/data" ghcr.io/dukotah/leadgen leadgen-mcp
```

The server is published in the official [MCP Registry](https://registry.modelcontextprotocol.io)
as **`io.github.Dukotah/leadgen`**, so clients and directories that read the registry
can install it from there. Cloning the repository gives Claude Code the server
automatically through the project-level `.mcp.json`.

`pip install "leadgen[mcp] @ git+https://github.com/Dukotah/leadgen"` works too. The
server speaks MCP over stdio, which is what every client below expects. Options:
`--data-dir DIR` to keep exports and history elsewhere.

## Connect a client

**Claude Code**

```bash
claude mcp add leadgen -- uvx --from "leadgen[mcp] @ git+https://github.com/Dukotah/leadgen" leadgen-mcp
# or, after pipx install:  claude mcp add leadgen -- leadgen-mcp
```

**Claude Desktop** (Settings → Developer → Edit Config, `claude_desktop_config.json`):

```json
{ "mcpServers": { "leadgen": { "command": "leadgen-mcp" } } }
```

or, with nothing installed but Docker:

```json
{ "mcpServers": { "leadgen": { "command": "docker",
    "args": ["run", "--rm", "-i", "-v", "/Users/you/Documents/Lead Engine:/data", "ghcr.io/dukotah/leadgen", "leadgen-mcp"] } } }
```

**Cursor** (`.cursor/mcp.json` in a project, or the global one), **Windsurf**
(`~/.codeium/windsurf/mcp_config.json`) and most other clients use the same shape:

```json
{ "mcpServers": { "leadgen": { "command": "leadgen-mcp", "args": [] } } }
```

**Codex CLI** (`~/.codex/config.toml`):

```toml
[mcp_servers.leadgen]
command = "leadgen-mcp"
```

If the client cannot find `leadgen-mcp` on its PATH, use the full path
(`which leadgen-mcp` / `where leadgen-mcp`) or `python -m leadgen.mcp_server`.

Then ask: *"Find plumbers in Austin, Texas that don't have a website and give me the
CSV."* The agent calls `find_leads`, gets scored rows back, and the files are in
`Documents/Lead Engine/exports`.

## The tools

| Tool | What it does | Typical time |
|---|---|---|
| `find_leads(market, lead_type, business_types, sources, max_leads, enrich_cap, quality, verify_emails, limit, exclude_names, contact, deep_contacts, exclude_seen)` | Search an area. Returns scored, checked rows plus the paths of the CSV/XLSX/JSON/VCF written. `deep_contacts` reads contact/about/team pages for owners and emails; `exclude_seen` drops businesses earlier runs returned. | 30 s to 2 min (longer with deep contacts) |
| `score_businesses(businesses, lead_type, verify_emails, enrich, quality, max_leads)` | Audit, check and score a list the agent already has (dicts with name, website, phone, email, ...). | seconds per business |
| `audit_website(url, deep_contacts)` | One site: reachable, HTTPS, mobile, load time, builder, the domain's SPF/DMARC posture, plus owner, socials, hours, services, reviews, founding year, accessibility score. | 1 to 5 s |
| `verify_email(email, website)` / `verify_emails(items)` | Offline rules (never .gov/.edu/.mil; must belong to the business) then a DNS MX lookup. No paid verifier. | under 1 s each |
| `block_contacts(emails, phones, names, reason)` / `ledger_stats()` | Never return these again (unsubscribed, bounced, do-not-call), and the ledger's counts. Blocked contacts are dropped from every later run under any name. | instant |
| `check_sources()` | Which data sources answer right now, in plain words. | 5 to 15 s |
| `list_lead_types()`, `list_sources()`, `output_columns()`, `about()` | Discovery: the kinds of lead, the sources, the column dictionary, the version. | instant |
| `list_runs(limit)`, `get_run(run_id, max_leads)` | Past runs, shared with the desktop app's history. | instant |
| `sample_run()` | A complete run on bundled sample businesses, fully offline. Use it to test the wiring. | 1 s |

Bad input (an unknown source, a missing market, a run id that does not exist) comes
back as a readable error message, not a crash. Rows never include the fetched
homepage HTML; `max_leads` caps what is returned while the full set is still saved
to the files.

What the rows mean, column by column: [CRM_HANDOFF.md](CRM_HANDOFF.md). In short:
`tier` A/B/C, `confidence` undeniable/provisional, `email` only ever holds an
address that passed the checks, `email_status` says how much was proven,
`email_evidence` says whether the business publishes the address itself, and `id`
is the key to dedupe on.

## Without MCP: the same functions from Python

Every tool is a plain function in `leadgen.agent` with JSON-safe arguments and
return values, so any framework can call them directly.

```python
from leadgen import agent

agent.sample_run()  # offline smoke test
r = agent.find_leads("Boulder, Colorado", business_types="dentist", max_leads=20)
for lead in r["leads"]:
    print(lead["tier"], lead["name"], lead["email"], lead["email_status"])
print(r["files"]["csv"])
```

OpenAI Agents SDK / function calling: wrap them with your framework's function-tool
decorator; the docstrings are written to serve as tool descriptions. LangChain:
`StructuredTool.from_function(agent.find_leads)`. `agent.TOOLS` is the list.

Shell-tool agents that would rather run a command:

```bash
leadgen --vertical web_design --market "Austin, Texas" --category plumber --print-json 2>/dev/null
```

prints the leads as a JSON array on stdout (the progress log goes to stderr).

## Rules the server follows, and asks the agent to follow

- It only reads open datasets (Overture, OpenStreetMap, government open data, the US
  provider registry) and visits each business's own site once, politely. It never
  scrapes Google, Yelp or any site that forbids it.
- Only public web addresses are fetched, including across redirects.
- Businesses with no real problem are filtered out; emails that would bounce or
  belong to a different company are removed and reported in `email_rejected`.
- It is a prospecting tool for the person's own outreach, not for building lists to
  resell. See [RESPONSIBLE_USE.md](RESPONSIBLE_USE.md).

The server's `instructions` field repeats the essentials to the model at connect
time.

## Distribution

Every release publishes three things from GitHub Actions, with no accounts or secrets:
the desktop apps (with SHA-256 sums and a signed provenance attestation), a
multi-arch container image at `ghcr.io/dukotah/leadgen` (labelled and attested), and
an entry in the MCP Registry generated from `server.json` at the repo root. The
version in `server.json`, `leadgen/_version.py` and `pyproject.toml` must match; a
test enforces it. The PyPI job in `publish.yml` stays off until the repository
variable `PYPI_PUBLISH` is `true` and trusted publishing is configured on PyPI.
