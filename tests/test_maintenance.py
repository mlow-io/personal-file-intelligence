from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from pfi.db import BASE_SCHEMA, Ledger, SCHEMA_VERSION
from pfi.maintenance import backup_ledger, doctor, export_ledger, rebuild_fts
from pfi.scanner import scan_root


def test_existing_v1_database_migrates_in_place(tmp_path: Path) -> None:
    database = tmp_path / "legacy.sqlite3"
    connection = sqlite3.connect(database)
    connection.executescript(BASE_SCHEMA)
    connection.execute("INSERT INTO meta(key, value) VALUES('schema_version', '1')")
    connection.commit()
    connection.close()

    with Ledger(database) as ledger:
        assert ledger.schema_version == SCHEMA_VERSION
        versions = [
            row["version"]
            for row in ledger.connection.execute(
                "SELECT version FROM schema_migrations ORDER BY version"
            )
        ]
        assert versions == list(range(1, SCHEMA_VERSION + 1))


def test_doctor_detects_and_rebuilds_fts_drift(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "example.txt").write_text("searchable", encoding="utf-8")
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        scan_root(ledger, root)
        ledger.connection.execute("DELETE FROM search_fts")
        ledger.connection.commit()
        report = doctor(ledger)
        assert any(issue["kind"] == "ftsDrift" for issue in report["issues"])
        rebuilt = rebuild_fts(ledger)
        assert rebuilt["rebuilt_files"] == 1
        repaired = doctor(ledger)
        assert not any(issue["kind"] == "ftsDrift" for issue in repaired["issues"])


def test_verified_backup_and_portable_export(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "example.txt").write_text("backup fixture", encoding="utf-8")
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        scan_root(ledger, root, hash_all=True)
        backup_path = tmp_path / "backup.sqlite3"
        backup = backup_ledger(ledger, backup_path)
        assert backup["integrity"] == "ok"
        assert backup_path.exists()
        copied = sqlite3.connect(backup_path)
        try:
            assert copied.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert copied.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 1
        finally:
            copied.close()

        export_path = tmp_path / "ledger.json"
        exported = export_ledger(ledger, export_path)
        assert exported["table_count"] > 5
        payload = json.loads(export_path.read_text(encoding="utf-8"))
        assert payload["schema_version"] == SCHEMA_VERSION
        assert len(payload["tables"]["files"]) == 1

