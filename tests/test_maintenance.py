from __future__ import annotations

import json
import sqlite3
from array import array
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
        assert ledger.connection.execute("PRAGMA foreign_key_check").fetchall() == []
        artifact_targets = {
            row["table"] for row in ledger.connection.execute("PRAGMA foreign_key_list(artifact_inputs)")
        }
        assert "artifacts" in artifact_targets


def test_evidence_tables_reject_updates_and_deletes(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "note.txt").write_text("immutable", encoding="utf-8")
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        scan_root(ledger, root, hash_all=True)
        file_id = ledger.connection.execute("SELECT file_id FROM files").fetchone()["file_id"]
        from pfi.evidence import put_artifact

        artifact_id = put_artifact(
            ledger, file_id=file_id, kind="fixture", provider="fixture",
            model="fixture", version="1", payload={"value": 1},
        )
        ledger.connection.commit()
        for statement in (
            "UPDATE artifacts SET status='failed' WHERE artifact_id=?",
            "DELETE FROM artifacts WHERE artifact_id=?",
        ):
            try:
                ledger.connection.execute(statement, (artifact_id,))
            except sqlite3.IntegrityError as exc:
                assert "immutable" in str(exc)
                ledger.connection.rollback()
            else:
                raise AssertionError("immutable evidence mutation unexpectedly succeeded")


def test_v14_migrates_legacy_vectors_to_artifact_bound_storage(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "note.txt").write_text("legacy vector", encoding="utf-8")
    database = tmp_path / "ledger.sqlite3"
    with Ledger(database) as ledger:
        scan_root(ledger, root, hash_all=True)
        file_id = ledger.connection.execute("SELECT file_id FROM files").fetchone()["file_id"]
        ledger.connection.execute(
            """
            INSERT INTO vectors(file_id, kind, provider, model, version, dims, vector_blob, created_at)
            VALUES(?, 'text', 'sentence-transformers', 'legacy', '1', 2, ?, '2026-01-01T00:00:00Z')
            """,
            (file_id, array("f", [1.0, 0.0]).tobytes()),
        )
        ledger.connection.execute("DELETE FROM schema_migrations WHERE version=14")
        ledger.connection.execute("DELETE FROM schema_migrations WHERE version=15")
        ledger.connection.execute("DELETE FROM schema_migrations WHERE version=16")
        ledger.connection.execute("DELETE FROM schema_migrations WHERE version=17")
        ledger.connection.execute("DELETE FROM schema_migrations WHERE version=18")
        ledger.connection.execute("DELETE FROM schema_migrations WHERE version=19")
        ledger.connection.execute("DELETE FROM schema_migrations WHERE version=20")
        ledger.connection.execute("DELETE FROM schema_migrations WHERE version=21")
        ledger.connection.execute("DELETE FROM schema_migrations WHERE version=22")
        ledger.connection.execute("ALTER TABLE eval_results DROP COLUMN measurements_json")
        ledger.connection.execute("UPDATE meta SET value='13' WHERE key='schema_version'")
        ledger.connection.commit()
    with Ledger(database) as migrated:
        assert migrated.connection.execute("SELECT COUNT(*) FROM vectors").fetchone()[0] == 0
        row = migrated.connection.execute(
            """
            SELECT a.kind, v.dims FROM vector_artifacts v
            JOIN artifacts a ON a.artifact_id=v.artifact_id
            """
        ).fetchone()
        assert dict(row) == {"kind": "embedding.text", "dims": 2}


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
        assert "vector_artifacts" not in payload["tables"]
