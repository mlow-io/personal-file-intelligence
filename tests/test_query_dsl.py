from __future__ import annotations

from pathlib import Path

import pytest

from pfi.db import Ledger
from pfi.scanner import scan_root
from pfi.specs import parse_query_dsl, run_query_spec, validate_query_spec
from pfi.summaries import format_compact_table
from pfi.cli import main
from pfi.util import utc_now


def test_parse_query_dsl_compiles_valid_query_spec():
    dsl = "ext:pdf size:>1M evidence:ocr"
    spec = parse_query_dsl(dsl)
    # Must pass strict contract validation
    validated = validate_query_spec(spec)
    assert validated["schema_version"] == 1
    assert validated["include_mode"] == "all"

    predicates = {p["op"]: p for p in validated["include"]}
    assert "extension_in" in predicates
    assert predicates["extension_in"]["values"] == ["pdf"]

    assert "size_between" in predicates
    assert predicates["size_between"]["minimum"] == 1024 * 1024

    assert "evidence" in predicates
    assert predicates["evidence"]["kind"] == "ocr"


def test_parse_query_dsl_advanced_predicates():
    dsl = "ext:pdf,docx size:<100K path:Documents/* duplicate:yes annual report"
    spec = parse_query_dsl(dsl, root="test-root", limit=25)

    assert spec["root"] == "test-root"
    assert spec["limit"] == 25

    by_op = {p["op"]: p for p in spec["include"]}
    assert by_op["extension_in"]["values"] == ["pdf", "docx"]
    assert by_op["size_between"]["maximum"] == 100 * 1024
    assert by_op["path_glob"]["pattern"] == "Documents/*"
    assert by_op["relationship"]["relation_type"] == "exact_duplicate"
    assert by_op["lexical"]["query"] == "annual report"

    # Test duplicate:no goes to exclude
    spec_no = parse_query_dsl("duplicate:no")
    assert any(p.get("relation_type") == "exact_duplicate" for p in spec_no["exclude"])


def test_pfi_query_execution_and_compact_table(tmp_path: Path, capsys):
    root_dir = tmp_path / "corpus"
    root_dir.mkdir()

    w2 = root_dir / "2024_W2.pdf"
    w2.write_bytes(b"pdf data" * 10000)  # ~80KB

    apple_1099 = root_dir / "1099_Apple.pdf"
    apple_1099.write_bytes(b"tax form" * 10000)

    notes = root_dir / "notes.txt"
    notes.write_text("just notes", encoding="utf-8")

    state_dir = tmp_path / "state"
    state_dir.mkdir()
    ledger = Ledger(state_dir / "ledger.sqlite3")
    scan_root(ledger, root_dir, hash_all=True)

    # Insert simulated evidence
    w2_id = ledger.connection.execute(
        "SELECT file_id, content_sha256 FROM files WHERE relative_path='2024_W2.pdf'"
    ).fetchone()
    ledger.connection.execute(
        """
        INSERT INTO artifacts(artifact_id, file_id, content_sha256, kind, provider, model, version,
                              config_hash, input_hash, status, confidence, payload_json, result_hash, created_at)
        VALUES('art-1', ?, ?, 'document.ocr', 'apple', 'v1', '1', 'cfg', ?, 'completed', 0.99, '{}', 'res-1', ?)
        """,
        (w2_id["file_id"], w2_id["content_sha256"], w2_id["content_sha256"], utc_now()),
    )
    ledger.connection.commit()

    # Query with DSL: ext:pdf
    spec = parse_query_dsl("ext:pdf", root=str(root_dir))
    result = run_query_spec(ledger, spec)
    assert result["count"] == 2

    # Query with DSL: evidence:ocr
    ocr_spec = parse_query_dsl("ext:pdf evidence:ocr", root=str(root_dir))
    ocr_result = run_query_spec(ledger, ocr_spec)
    assert ocr_result["count"] == 1
    assert ocr_result["items"][0]["relative_path"] == "2024_W2.pdf"

    # Test compact table format
    table = format_compact_table(ledger, ocr_result)
    assert "ID" in table
    assert "PATH" in table
    assert "SIZE" in table
    assert "MODIFIED" in table
    assert "EVIDENCE" in table
    assert "2024_W2.pdf" in table
    assert "ocr:apple" in table

    # Test CLI execution with compact-table
    capsys.readouterr()
    main(["--state-dir", str(state_dir), "query", "ext:pdf", "--root", str(root_dir)])
    captured = capsys.readouterr().out
    assert "2024_W2.pdf" in captured
    assert "1099_Apple.pdf" in captured
    assert "PATH" in captured

    # Test CLI execution with --format json
    main(["--state-dir", str(state_dir), "query", "ext:pdf", "--root", str(root_dir), "--format", "json"])
    json_captured = capsys.readouterr().out
    assert '"count": 2' in json_captured
