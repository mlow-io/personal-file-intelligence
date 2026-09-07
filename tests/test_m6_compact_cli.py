from __future__ import annotations

import json
from pathlib import Path

import pytest

from pfi.cli import build_parser, dispatch
from pfi.db import Ledger
from pfi.knowledge import register_workflow
from pfi.scanner import scan_root
from pfi.summaries import bootstrap_summary


def test_compact_bootstrap_summary_is_cursor_bounded() -> None:
    loaded = {
        "providers": [{"provider_id": "provider-a"}, {"provider_id": "provider-b"}],
        "workflows": [{"workflow_release_id": "workflow-a"}],
    }
    first = bootstrap_summary(loaded, limit=1, max_bytes=4096)
    assert first["summary_type"] == "bootstrap"
    assert first["row_count"] == 1
    assert first["truncated"] is True
    assert first["byte_count"] <= 4096
    second = bootstrap_summary(loaded, cursor=first["next_cursor"], limit=2, max_bytes=4096)
    assert {item["cursor_key"] for item in first["items"]}.isdisjoint(
        {item["cursor_key"] for item in second["items"]}
    )


def test_query_and_coverage_compact_cli_avoid_absolute_manifest(tmp_path: Path) -> None:
    state_dir = tmp_path / "state"
    root = tmp_path / "root"
    root.mkdir()
    for index in range(3):
        (root / f"note-{index}.txt").write_text(f"note {index}", encoding="utf-8")
    query_spec = tmp_path / "query.json"
    query_spec.write_text(json.dumps({
        "schema_version": 1, "root": str(root), "include": [], "exclude": [], "limit": 10,
    }), encoding="utf-8")

    with Ledger(state_dir / "ledger.sqlite3") as ledger:
        scan = scan_root(ledger, root, hash_all=True)
        register_workflow(ledger, {
            "schema_version": 1, "name": "text", "version": "1",
            "requirements": [{"kind": "text.extract"}],
        })
        root_id = scan["root_id"]

    parser = build_parser()
    query = dispatch(parser.parse_args([
        "--state-dir", str(state_dir), "query-run", str(query_spec), "--compact",
        "--limit", "2", "--max-bytes", "4096",
    ]))
    assert query["summary_type"] == "query"
    assert query["selection_id"]
    assert query["truncated"] is True
    assert query["byte_count"] <= 4096
    assert str(root) not in json.dumps(query)
    assert all("absolute_path" not in item for item in query["items"])

    coverage = dispatch(parser.parse_args([
        "--state-dir", str(state_dir), "evidence-coverage", "text", "--root", root_id,
        "--compact", "--limit", "2", "--max-bytes", "4096",
    ]))
    assert coverage["summary_type"] == "evidence"
    assert coverage["need_count"] == 3
    assert coverage["truncated"] is True
    assert coverage["next_cursor"]
    assert coverage["byte_count"] <= 4096


def test_cluster_run_help_lists_examples_and_schema(capsys: pytest.CaptureFixture[str]) -> None:
    parser = build_parser()
    with pytest.raises(SystemExit) as exited:
        parser.parse_args(["cluster-run", "--help"])
    assert exited.value.code == 0
    output = capsys.readouterr().out
    assert "examples/clustering/" in output
    assert "src/pfi/schemas/cluster-spec.v1.json" in output
