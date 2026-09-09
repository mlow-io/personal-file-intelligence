from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from pfi.db import Ledger
from pfi.knowledge import build_exact_duplicate_relationships
from pfi.mcp_server import create_mcp_server
from pfi.scanner import register_root, scan_root
from test_owner_pilot_acceptance import create_pilot_dataset


@pytest.fixture
def pilot_env(tmp_path: Path):
    root_dir = tmp_path / "MCPTestRoot"
    root_dir.mkdir()
    create_pilot_dataset(root_dir)

    state_dir = tmp_path / "pfi_state"
    state_dir.mkdir()
    ledger_path = state_dir / "ledger.sqlite3"

    with Ledger(ledger_path) as ledger:
        root_info = register_root(ledger, root_dir)
        scan_root(ledger, root_dir, hash_all=True)
        build_exact_duplicate_relationships(ledger, root_info["root_id"])

    return {
        "root_dir": root_dir,
        "state_dir": state_dir,
        "ledger_path": ledger_path,
        "root_id": root_info["root_id"],
    }


def test_mcp_tool_registration():
    server = create_mcp_server()
    tools = asyncio.run(server.list_tools())
    tool_names = {t.name for t in tools}
    assert "pfi_roots" in tool_names
    assert "pfi_tree" in tool_names
    assert "pfi_query" in tool_names
    assert "pfi_summary" in tool_names
    assert len(tool_names) == 4  # Strictly only the 4 read-only inspection tools


def test_mcp_pfi_roots(pilot_env):
    server = create_mcp_server(default_state_dir=str(pilot_env["state_dir"]))
    result = asyncio.run(server.call_tool("pfi_roots", {}))
    raw_text = result[0][0].text
    data = json.loads(raw_text)
    assert "roots" in data
    assert len(data["roots"]) == 1
    assert data["roots"][0]["root_id"] == pilot_env["root_id"]


def test_mcp_pfi_tree(pilot_env):
    server = create_mcp_server(default_state_dir=str(pilot_env["state_dir"]))
    result = asyncio.run(server.call_tool("pfi_tree", {"depth": 2}))
    rendered = result[0][0].text
    assert "Finance/" in rendered
    assert "Photos/" in rendered
    assert "Downloads/" in rendered


def test_mcp_pfi_query(pilot_env):
    server = create_mcp_server(default_state_dir=str(pilot_env["state_dir"]))
    # Query duplicates
    result = asyncio.run(server.call_tool("pfi_query", {
        "expression": "duplicate:yes",
        "format": "compact-table",
    }))
    table = result[0][0].text
    assert "ID" in table
    assert "PATH" in table
    assert "SIZE" in table
    assert "w2_2025" in table

    # JSON format
    json_res = asyncio.run(server.call_tool("pfi_query", {
        "expression": "ext:pdf",
        "format": "json",
    }))
    data = json.loads(json_res[0][0].text)
    assert data["count"] >= 10


def test_mcp_pfi_summary(pilot_env):
    server = create_mcp_server(default_state_dir=str(pilot_env["state_dir"]))
    result = asyncio.run(server.call_tool("pfi_summary", {"kind": "duplicates"}))
    data = json.loads(result[0][0].text)
    assert data["summary_type"] == "duplicates"
    assert data["group_count"] >= 4
