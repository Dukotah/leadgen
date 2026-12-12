"""The distribution files (registry manifest, container label, client configs, citation)
must agree with the package version and with each other, or a release publishes a
broken entry. These run offline."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

from leadgen._version import __version__

ROOT = Path(__file__).resolve().parents[2]
SERVER_NAME = "io.github.Dukotah/leadgen"
IMAGE = "ghcr.io/dukotah/leadgen"


def _server_json() -> dict:
    return json.loads((ROOT / "server.json").read_text(encoding="utf-8"))


def test_server_json_matches_the_package_version_and_image():
    sj = _server_json()
    assert sj["name"] == SERVER_NAME
    assert sj["version"] == __version__
    assert len(sj["description"]) <= 100, "the registry caps description at 100 chars"
    assert sj["repository"] == {"url": "https://github.com/Dukotah/leadgen", "source": "github"}
    assert sj["websiteUrl"].startswith("https://")
    (oci,) = [p for p in sj["packages"] if p["registryType"] == "oci"]
    assert oci["identifier"] == f"{IMAGE}:{__version__}"
    assert oci["transport"] == {"type": "stdio"}
    assert [a["name"] for a in oci["runtimeArguments"] if a["name"] in ("--rm", "-i")] == [
        "--rm",
        "-i",
    ]
    assert oci["packageArguments"] == [{"type": "positional", "value": "leadgen-mcp"}]


def test_registry_ownership_markers_match_the_server_name():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert f"<!-- mcp-name: {SERVER_NAME} -->" in readme
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert f'io.modelcontextprotocol.server.name="{SERVER_NAME}"' in dockerfile
    assert '".[gui,mcp]"' in dockerfile, "the image must ship the MCP server"
    publish = (ROOT / ".github" / "workflows" / "publish.yml").read_text(encoding="utf-8")
    assert f"io.modelcontextprotocol.server.name={SERVER_NAME}" in publish
    assert f"IMAGE: {IMAGE}" in publish


def test_client_config_files_parse_and_point_at_the_server():
    mcp = json.loads((ROOT / ".mcp.json").read_text(encoding="utf-8"))
    server = mcp["mcpServers"]["leadgen"]
    assert server["command"] == "uvx"
    assert server["args"][-1] == "leadgen-mcp"
    assert any("git+https://github.com/Dukotah/leadgen" in a for a in server["args"])
    glama = json.loads((ROOT / "glama.json").read_text(encoding="utf-8"))
    assert glama["maintainers"] == ["Dukotah"]


def test_citation_file_tracks_the_version():
    cff = (ROOT / "CITATION.cff").read_text(encoding="utf-8")
    assert re.search(rf'^version: "{re.escape(__version__)}"$', cff, re.M)
    assert 'repository-code: "https://github.com/Dukotah/leadgen"' in cff


def test_llms_full_concatenates_the_docs(tmp_path):
    out = tmp_path / "llms-full.txt"
    subprocess.run([sys.executable, str(ROOT / "scripts" / "llms_full.py"), str(out)], check=True)
    text = out.read_text(encoding="utf-8")
    assert "<!-- file: README.md -->" in text
    assert "<!-- file: docs/MCP.md -->" in text
    assert "<!-- file: docs/CRM_HANDOFF.md -->" in text
    assert "<img " not in text, "html wrappers are stripped for text readers"
    assert len(text) > 20_000


def test_llms_txt_points_agents_at_every_entry_point():
    llms = (ROOT / "llms.txt").read_text(encoding="utf-8")
    for needle in ("uvx --from", IMAGE, SERVER_NAME, "llms-full.txt"):
        assert needle in llms
