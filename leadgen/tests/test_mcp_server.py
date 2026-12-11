"""The MCP server (leadgen.mcp_server): tool registry, error mapping, stdio round trip."""

import asyncio
import json
import sys

import pytest

mcp = pytest.importorskip("mcp")

from leadgen import agent  # noqa: E402
from leadgen.mcp_server import build_server  # noqa: E402

EXPECTED_TOOLS = {fn.__name__ for fn in agent.TOOLS}


@pytest.fixture
def server(tmp_path):
    agent.use_data_dir(tmp_path / "data")
    return build_server()


def _run(coro):
    return asyncio.run(coro)


def test_every_toolkit_function_is_a_tool_with_a_schema_and_description(server):
    tools = _run(server.list_tools())
    assert {t.name for t in tools} == EXPECTED_TOOLS
    for t in tools:
        assert t.description and len(t.description) > 30, t.name
        assert t.input_schema["type"] == "object"
    find = next(t for t in tools if t.name == "find_leads")
    assert find.input_schema["required"] == ["market"]
    assert {"business_types", "sources", "max_leads", "quality"} <= set(
        find.input_schema["properties"]
    )
    assert server.instructions and "find_leads" in server.instructions


def test_sample_run_over_the_server_returns_structured_content(server):
    r = _run(server.call_tool("sample_run", {"max_leads": 2}))
    assert r.is_error is False
    sc = r.structured_content
    assert sc["ok"] and sc["leads_returned"] == 2 and sc["leads_total"] == 4
    json.dumps(sc, allow_nan=False)
    # the text content is the same JSON, for clients that ignore structured content
    assert "Summit Plumbing Co" in r.content[0].text


def test_validation_errors_reach_the_model_as_messages(server):
    from mcp.server.mcpserver.exceptions import ToolError

    with pytest.raises(ToolError, match="unknown source"):
        _run(server.call_tool("find_leads", {"market": "x", "sources": ["bogus"]}))
    with pytest.raises(ToolError, match="no run with id"):
        _run(server.call_tool("get_run", {"run_id": 4242}))


def test_history_tools_see_sample_runs(server):
    _run(server.call_tool("sample_run", {}))
    listed = _run(server.call_tool("list_runs", {})).structured_content
    assert len(listed["runs"]) == 1
    one = _run(
        server.call_tool("get_run", {"run_id": listed["runs"][0]["run_id"]})
    ).structured_content
    assert one["stats"]["total"] == 4


def test_stdio_round_trip_with_a_real_client(tmp_path):
    """Start `python -m leadgen.mcp_server` as a subprocess and talk MCP to it."""
    from mcp.client.session import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    async def go():
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "leadgen.mcp_server", "--data-dir", str(tmp_path / "d")],
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                init = await session.initialize()
                assert init.server_info.name == "leadgen"
                tools = await session.list_tools()
                assert {t.name for t in tools.tools} == EXPECTED_TOOLS
                r = await session.call_tool("about", {})
                assert r.is_error is False and r.structured_content["name"].startswith(
                    "Lead Engine"
                )
                r = await session.call_tool("sample_run", {"max_leads": 1})
                assert r.is_error is False and r.structured_content["leads_returned"] == 1
                r = await session.call_tool("find_leads", {"market": "x", "sources": ["bogus"]})
                assert r.is_error is True and "unknown source" in r.content[0].text

    asyncio.run(asyncio.wait_for(go(), timeout=120))
    assert (tmp_path / "d" / "history.sqlite").exists()


def test_cli_entry_points(capsys):
    from leadgen.__main__ import main

    with pytest.raises(SystemExit) as e:
        main(["mcp", "--version"])
    assert e.value.code == 0 and "leadgen-mcp" in capsys.readouterr().out
