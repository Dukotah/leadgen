"""
Lead Engine as an MCP server, so an AI agent can prospect from open data.

    leadgen-mcp                 # stdio transport (what Claude Desktop, Claude Code,
    leadgen mcp                 #   Cursor, Codex and most clients expect)
    python -m leadgen.mcp_server

Every tool is a plain function in ``leadgen.agent``; this module only registers
them with the Model Context Protocol SDK. Install with ``pip install
"leadgen[mcp]"`` (the SDK is optional so the engine stays light).

Add it to a client (see docs/MCP.md for each one):

    {"mcpServers": {"leadgen": {"command": "leadgen-mcp"}}}
"""

from __future__ import annotations

import argparse
import functools
import sys

from . import agent
from ._version import __version__
from .console import enable_utf8

INSTRUCTIONS = """Lead Engine finds local businesses that need help (no website, a Facebook-only
presence, a dead or insecure site, no online booking, ...) from free, open data,
with no API keys. It runs on this machine and saves everything it finds to the
person's "Lead Engine" folder.

How to use it well:
- Call list_lead_types once to see what kinds of lead exist; web_design is the
  default and the most general.
- find_leads needs a market ("Austin, Texas") and optionally business_types
  ("plumber, hair salon"). Start with the defaults; a call takes about 30 seconds to
  two minutes. Raise enrich_cap for more complete results at the cost of time.
- Results are already filtered: businesses with no real problem are left out, and
  emails that would bounce or belong to a different company are removed. Treat
  email_status "unknown" as "domain accepts mail, mailbox not proven".
- Every run returns file paths (CSV for a CRM, XLSX, JSON, VCF). Tell the person
  where the files are rather than pasting hundreds of rows.
- Use sample_run to check the integration without network access.
- This is a prospecting tool for the person's own outreach. Do not use it to build
  lists for resale, and respect the data licences noted in the repository."""


def build_server():
    try:
        from mcp.server.mcpserver import MCPServer
    except ImportError as e:  # pragma: no cover - depends on the optional extra
        raise SystemExit(
            'The MCP server needs the MCP SDK: pip install "leadgen[mcp]"  (or: pip install "mcp>=2")'
        ) from e

    server = MCPServer(
        name="leadgen",
        title="Lead Engine",
        version=__version__,
        instructions=INSTRUCTIONS,
        website_url="https://github.com/Dukotah/leadgen",
    )
    from mcp.server.mcpserver.exceptions import ToolError

    for fn in agent.TOOLS:
        server.add_tool(_anticipated(fn, ToolError), name=fn.__name__)
    return server


def _anticipated(fn, tool_error):
    """Wrap a toolkit function so a ValueError (bad input, unknown run id, ...)
    reaches the model as its own message instead of "Error executing tool"."""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except ValueError as e:
            raise tool_error(str(e)) from e

    return wrapper


def main(argv: list[str] | None = None) -> int:
    enable_utf8()
    ap = argparse.ArgumentParser(prog="leadgen-mcp", description="Lead Engine MCP server (stdio)")
    ap.add_argument("--data-dir", default=None, help="where exports and history are kept")
    ap.add_argument("--version", action="version", version=f"leadgen-mcp {__version__}")
    args = ap.parse_args(argv)
    if args.data_dir:
        agent.use_data_dir(args.data_dir)
    server = build_server()
    # stdio: stdout is the protocol channel, so anything chatty goes to stderr.
    print(f"leadgen-mcp {__version__} ready (stdio)", file=sys.stderr)
    server.run("stdio")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
