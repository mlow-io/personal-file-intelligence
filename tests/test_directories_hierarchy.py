from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from pfi.db import BASE_SCHEMA, Ledger
from pfi.migrations import MIGRATIONS
from pfi.scanner import register_root, scan_root
from pfi.summaries import directory_tree_summary
from pfi.cli import main
from pfi.util import utc_now


def test_migration_v23_applies_cleanly(tmp_path: Path):
    db_path = tmp_path / "test_migration.db"
    conn = sqlite3.connect(db_path)
    conn.executescript(BASE_SCHEMA)
    conn.execute(
        "CREATE TABLE schema_migrations(version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL)"
    )
    conn.execute("INSERT INTO meta(key, value) VALUES('schema_version', '1')")
    conn.execute(
        "INSERT INTO schema_migrations(version, name, applied_at) VALUES(1, 'baseline', ?)",
        (utc_now(),),
    )
    # Apply up to v22
    for migration in MIGRATIONS:
        if migration.version > 22:
            break
        conn.executescript(migration.sql)
        conn.execute(
            "INSERT INTO schema_migrations(version, name, applied_at) VALUES(?, ?, ?)",
            (migration.version, migration.name, utc_now()),
        )
        conn.execute(
            "INSERT OR REPLACE INTO meta(key, value) VALUES('schema_version', ?)",
            (str(migration.version),),
        )
    conn.commit()
    meta_ver = conn.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()[0]
    assert int(meta_ver) == 22

    # Now apply migration 23 (or open Ledger)
    conn.close()
    ledger = Ledger(db_path)
    assert ledger.schema_version == 23

    # Check table existence and columns
    cols = [r[1] for r in ledger.connection.execute("PRAGMA table_info(directories)").fetchall()]
    assert "dir_id" in cols
    assert "root_id" in cols
    assert "parent_dir_id" in cols
    assert "relative_path" in cols
    assert "name" in cols
    assert "depth" in cols
    assert "cached_file_count" in cols
    assert "cached_byte_size" in cols
    assert "last_seen_at" in cols

    indices = [r[1] for r in ledger.connection.execute("PRAGMA index_list(directories)").fetchall()]
    assert "idx_dir_parent" in indices


def test_scan_root_populates_directories_and_rollups(tmp_path: Path):
    root_dir = tmp_path / "test_root"
    root_dir.mkdir()

    (root_dir / "root_doc.txt").write_bytes(b"a" * 100)

    finances = root_dir / "Finances"
    finances.mkdir()
    (finances / "2024_w2.pdf").write_bytes(b"b" * 200)
    (finances / "1099.pdf").write_bytes(b"c" * 300)

    archive = finances / "Archive"
    archive.mkdir()
    (archive / "old.pdf").write_bytes(b"d" * 400)

    projects = root_dir / "Projects"
    projects.mkdir()
    (projects / "readme.md").write_bytes(b"e" * 50)
    (projects / "script.py").write_bytes(b"f" * 150)

    empty_dir = root_dir / "EmptyDir"
    empty_dir.mkdir()

    ledger = Ledger(tmp_path / "ledger.db")
    scan_result = scan_root(ledger, root_dir)
    assert scan_result["state"] == "complete"

    rows = ledger.connection.execute(
        "SELECT * FROM directories ORDER BY relative_path"
    ).fetchall()
    by_rel = {r["relative_path"]: dict(r) for r in rows}

    # Verify all directories exist
    assert "" in by_rel
    assert "Finances" in by_rel
    assert "Finances/Archive" in by_rel
    assert "Projects" in by_rel
    assert "EmptyDir" in by_rel

    # Check parent-child relationships
    root_id = by_rel[""]["dir_id"]
    assert by_rel[""]["parent_dir_id"] is None
    assert by_rel[""]["depth"] == 0

    assert by_rel["Finances"]["parent_dir_id"] == root_id
    assert by_rel["Finances"]["depth"] == 1

    assert by_rel["Finances/Archive"]["parent_dir_id"] == by_rel["Finances"]["dir_id"]
    assert by_rel["Finances/Archive"]["depth"] == 2

    assert by_rel["Projects"]["parent_dir_id"] == root_id
    assert by_rel["Projects"]["depth"] == 1

    assert by_rel["EmptyDir"]["parent_dir_id"] == root_id
    assert by_rel["EmptyDir"]["depth"] == 1

    # Check rollups:
    # Root: 100 + 200 + 300 + 400 + 50 + 150 = 1200 bytes, 6 files
    assert by_rel[""]["cached_file_count"] == 6
    assert by_rel[""]["cached_byte_size"] == 1200

    # Finances: 200 + 300 + 400 = 900 bytes, 3 files
    assert by_rel["Finances"]["cached_file_count"] == 3
    assert by_rel["Finances"]["cached_byte_size"] == 900

    # Finances/Archive: 400 bytes, 1 file
    assert by_rel["Finances/Archive"]["cached_file_count"] == 1
    assert by_rel["Finances/Archive"]["cached_byte_size"] == 400

    # Projects: 50 + 150 = 200 bytes, 2 files
    assert by_rel["Projects"]["cached_file_count"] == 2
    assert by_rel["Projects"]["cached_byte_size"] == 200

    # EmptyDir: 0 bytes, 0 files
    assert by_rel["EmptyDir"]["cached_file_count"] == 0
    assert by_rel["EmptyDir"]["cached_byte_size"] == 0


def test_directory_tree_summary_and_cli_zoom(tmp_path: Path, capsys):
    root_dir = tmp_path / "Documents"
    root_dir.mkdir()

    (root_dir / "top.txt").write_bytes(b"x" * 100)
    finances = root_dir / "Finances"
    finances.mkdir()
    (finances / "doc1.pdf").write_bytes(b"y" * 500)
    (finances / "doc2.pdf").write_bytes(b"z" * 500)

    projects = root_dir / "Projects"
    projects.mkdir()
    (projects / "code.py").write_bytes(b"w" * 200)

    state_dir = tmp_path / "state"
    state_dir.mkdir()
    ledger = Ledger(state_dir / "ledger.sqlite3")
    scan_root(ledger, root_dir)
    root_row = ledger.connection.execute("SELECT root_id FROM roots").fetchone()
    root_id = root_row["root_id"]

    # Test full tree summary
    summary = directory_tree_summary(ledger, root_id)
    assert summary["summary_type"] == "directory_tree"
    assert summary["total_files"] == 4
    assert "Finances/" in summary["rendered"]
    assert "Projects/" in summary["rendered"]
    assert "PDF" in summary["rendered"]

    # Test zoom to Finances
    sub_summary = directory_tree_summary(ledger, root_id, path="Finances")
    assert sub_summary["path"] == "Finances"
    assert sub_summary["total_files"] == 2
    assert "Finances/" in sub_summary["rendered"]
    assert "Projects/" not in sub_summary["rendered"]

    # Test depth limitation
    depth_summary = directory_tree_summary(ledger, root_id, depth=0)
    assert depth_summary["node_count"] == 1

    # Test compact format
    compact_summary = directory_tree_summary(ledger, root_id, compact=True)
    assert "Finances/ |" in compact_summary["rendered"]

    # Test max_bytes truncation
    tiny_summary = directory_tree_summary(ledger, root_id, max_bytes=120)
    assert tiny_summary["truncated"] is True
    assert "truncated" in tiny_summary["rendered"]

    # Test CLI execution
    capsys.readouterr()
    main(["--state-dir", str(state_dir), "tree", str(root_dir)])
    captured = capsys.readouterr().out
    assert "[root] Documents/" in captured
    assert "Finances/" in captured

    # Test CLI with --compact
    main(["--state-dir", str(state_dir), "tree", str(root_dir), "--compact"])
    compact_captured = capsys.readouterr().out
    assert "Finances/ |" in compact_captured
