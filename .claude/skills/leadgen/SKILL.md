---
name: leadgen
description: Find local-business leads from free open data with Lead Engine (no API keys). Use when asked to find businesses in an area that need a website or other help, to qualify or score a list of businesses, to check whether business emails are sendable, or to audit a small-business website.
---

# Lead Engine

Lead Engine finds local businesses with a real web problem from open data and
returns checked, CRM-ready leads. It runs locally and saves files to the person's
`Documents/Lead Engine/exports` folder.

## Setup (once)

```bash
pipx install "leadgen[mcp] @ git+https://github.com/Dukotah/leadgen"
claude mcp add leadgen -- leadgen-mcp      # or use the Python functions below
```

## Use

Prefer the MCP tools when `leadgen-mcp` is connected: `find_leads`,
`score_businesses`, `audit_website`, `verify_email`, `list_runs`, `get_run`.
Otherwise call the same functions from Python:

```bash
python -c "from leadgen import agent; import json; print(json.dumps(agent.find_leads('Austin, Texas', business_types='plumber', max_leads=20)))"
```

or from the shell: `leadgen --vertical web_design --market "Austin, Texas"
--category plumber --print-json 2>/dev/null` (JSON array on stdout).

## Guidance

- Start with `sample_run` / `agent.sample_run()` if unsure the install works.
- `find_leads` needs a `market` ("Austin, Texas"); `business_types` is optional and
  narrows to plumbers, dentists, etc. Defaults take 30 s to 2 min.
- Results are already filtered: no-problem businesses are left out and bad emails
  are removed. `email_status` "unknown" means the domain accepts mail but the mailbox
  was not proven.
- Report the file paths to the person; do not paste hundreds of rows.
- Do not use it to build lists for resale, and do not try to add Google or Yelp
  scraping to it.
