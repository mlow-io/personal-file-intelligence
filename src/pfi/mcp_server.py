"""Read-Only Model Context Protocol (MCP) Server Adapter for PFI.

Provides a lightweight, strictly read-only inspection surface over existing
bounded PFI CLI inspection operations per M12 product-surface decision:
- pfi_roots: List registered roots
- pfi_tree: Progressive semantic directory tree rollups
- pfi_query: Concise query micro-DSL execution and compact table output
- pfi_summary: Bounded ledger summaries (duplicates, jobs, selections)

Strict Invariants:
- Read-only: No mutations, no proposals, no capabilities, no ledger writes.
- Calls existing engine/CLI inspection boundaries rather than arbitrary SQL.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from pfi.config import load_settings
from pfi.db import Ledger
from pfi.search import resolve_root_id
from pfi.specs import parse_query_dsl, run_query_spec
from pfi.summaries import (
    directory_tree_summary,
    duplicate_summary,
    evidence_summary,
    format_compact_table,
    job_summary,
    selection_summary,
)


def _get_ledger(state_dir: str | None = None) -> Ledger:
    settings = load_settings(state_dir)
    db_path = settings.database_path
    if not db_path.exists():
        raise FileNotFoundError(
            f"PFI ledger database does not exist at '{db_path}'. Register a root or initialize first."
        )
    return Ledger(db_path)


def create_mcp_server(default_state_dir: str | None = None) -> FastMCP:
    """Instantiates and registers all read-only PFI tools on a FastMCP server."""
    mcp = FastMCP(
        "PersonalFileIntelligenceKit",
        instructions="Read-only personal file intelligence inspection server.",
    )

    @mcp.tool()
    def pfi_roots(state_dir: str | None = None) -> str:
        """List registered roots in the PFI ledger and their status.

        Args:
            state_dir: Optional custom state directory path.
        """
        target_state = state_dir or default_state_dir
        with _get_ledger(target_state) as ledger:
            rows = ledger.connection.execute(
                "SELECT root_id, path, display_name, created_at, last_scan_at FROM roots ORDER BY path"
            ).fetchall()
            roots = [dict(row) for row in rows]
            return json.dumps({"roots": roots}, indent=2)

    @mcp.tool()
    def pfi_tree(
        root: str | None = None,
        path: str | None = None,
        depth: int = 2,
        compact: bool = False,
        max_bytes: int = 32768,
        state_dir: str | None = None,
    ) -> str:
        """Display hierarchical directory tree and cached byte/file rollups.

        Args:
            root: Root path or root_id (defaults to first registered root).
            path: Relative subpath to zoom into.
            depth: Maximum traversal depth relative to target (default: 2).
            compact: Single-line compact format.
            max_bytes: Maximum output bytes ceiling (default: 32768).
            state_dir: Optional custom state directory path.
        """
        target_state = state_dir or default_state_dir
        with _get_ledger(target_state) as ledger:
            root_id = resolve_root_id(ledger, root) if root else None
            if root_id is None:
                first = ledger.connection.execute(
                    "SELECT root_id FROM roots ORDER BY created_at LIMIT 1"
                ).fetchone()
                if not first:
                    return "No roots registered in ledger."
                root_id = first["root_id"]
            res = directory_tree_summary(
                ledger,
                root_id,
                path=path,
                depth=depth,
                compact=compact,
                max_bytes=max_bytes,
            )
            return res.get("rendered", "")

    @mcp.tool()
    def pfi_query(
        expression: str,
        root: str | None = None,
        format: str = "compact-table",
        limit: int = 50,
        max_bytes: int = 32768,
        state_dir: str | None = None,
    ) -> str:
        """Query cataloged files using concise micro-DSL syntax.

        Supported predicates:
            ext:pdf,jpg | size:>10M | name:*copy* | duplicate:yes | path:Photos/* | evidence:ocr

        Args:
            expression: Micro-DSL query string (e.g. 'duplicate:yes' or 'ext:pdf,docx size:>1M').
            root: Optional root path or root_id to constrain search.
            format: Output format ('compact-table' or 'json').
            limit: Maximum matching items to return (default: 50).
            max_bytes: Byte limit for output (default: 32768).
            state_dir: Optional custom state directory path.
        """
        target_state = state_dir or default_state_dir
        with _get_ledger(target_state) as ledger:
            root_id = resolve_root_id(ledger, root) if root else None
            spec = parse_query_dsl(expression, root=root_id, limit=limit)
            result = run_query_spec(ledger, spec)
            if format == "compact-table":
                return format_compact_table(ledger, result, max_bytes=max_bytes)
            return json.dumps(result, indent=2, default=str)

    @mcp.tool()
    def pfi_summary(
        kind: str = "duplicates",
        identifier: str | None = None,
        root: str | None = None,
        limit: int = 50,
        max_bytes: int = 32768,
        state_dir: str | None = None,
    ) -> str:
        """Return a bounded summary from the ledger.

        Args:
            kind: Summary kind ('duplicates', 'job', 'selection', 'evidence').
            identifier: ID required for job, selection, or evidence workflow.
            root: Optional root path or root_id.
            limit: Maximum items to include (default: 50).
            max_bytes: Byte ceiling (default: 32768).
            state_dir: Optional custom state directory path.
        """
        target_state = state_dir or default_state_dir
        with _get_ledger(target_state) as ledger:
            root_id = resolve_root_id(ledger, root) if root else None
            if kind == "duplicates":
                res = duplicate_summary(ledger, root_id=root_id, limit=limit, max_bytes=max_bytes)
            elif kind == "job":
                if not identifier:
                    raise ValueError("job summary requires a job ID")
                res = job_summary(ledger, identifier, limit=limit, max_bytes=max_bytes)
            elif kind == "selection":
                if not identifier:
                    raise ValueError("selection summary requires a selection ID")
                res = selection_summary(ledger, identifier, limit=limit, max_bytes=max_bytes)
            elif kind == "evidence":
                if not identifier:
                    raise ValueError("evidence summary requires a workflow name")
                res = evidence_summary(ledger, identifier, root_id=root_id, limit=limit, max_bytes=max_bytes)
            else:
                raise ValueError(f"Unknown summary kind '{kind}'. Expected: duplicates, job, selection, evidence")
            return json.dumps(res, indent=2, default=str)

    return mcp


def main() -> None:
    parser = argparse.ArgumentParser(description="PFI Read-Only Model Context Protocol (MCP) Server")
    parser.add_argument("--state-dir", help="Custom PFI state directory")
    args = parser.parse_args()

    server = create_mcp_server(default_state_dir=args.state_dir)
    server.run()


if __name__ == "__main__":
    main()
