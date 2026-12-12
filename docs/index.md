# Lead Engine (leadgen)

**Free, open-source local-business lead generation. No API keys, no accounts, no
per-lead fees.** A desktop app, a command line and an MCP server for AI agents, all
reading the same open data (Overture Maps, OpenStreetMap, US government open data,
the CMS provider registry) and handing your CRM qualified, email-checked leads with
stable ids.

- **Download the app:** [latest release](https://github.com/Dukotah/leadgen/releases/latest)
  (Windows, macOS, Linux).
- **Give it to an agent:** `claude mcp add leadgen -- uvx --from "leadgen[mcp] @ git+https://github.com/Dukotah/leadgen" leadgen-mcp`,
  or the container image `ghcr.io/dukotah/leadgen`. Details in [For AI agents (MCP)](MCP.md).
- **Source and README:** [github.com/Dukotah/leadgen](https://github.com/Dukotah/leadgen).

## Pages

- **[For AI agents (MCP)](MCP.md)**: tools, client setup, the Python API, the rules the server follows.
- **[The desktop app](GUI.md)**: every switch and column explained.
- **[CRM handoff](CRM_HANDOFF.md)**: every output column, how to dedupe and import.
- **[Cookbook](COOKBOOK.md)**: one real command per use case.
- **[Add a kind of lead](ADD_A_VERTICAL.md)**: a vertical is a plain dataclass.
- **[Responsible use](RESPONSIBLE_USE.md)**: licences, attribution, anti-spam.
- **[Testing](TESTING.md)**, **[Roadmap](ROADMAP.md)**, **[Screenshots](SCREENSHOTS.md)**.

For assistants: [`/llms.txt`](https://dukotah.github.io/leadgen/llms.txt) is the short index and [`/llms-full.txt`](https://dukotah.github.io/leadgen/llms-full.txt)
is every page in one file.
