from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pfi.scanner as scanner_module
from pfi.db import BASE_SCHEMA, Ledger, SCHEMA_VERSION
from pfi.migrations import MIGRATIONS
from pfi.maintenance import doctor
from pfi.scanner import hash_files, recover_expired_scans, scan_root
from pfi.util import utc_now


def test_partial_scan_never_marks_unseen_files_missing(tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "visible.txt").write_text("visible", encoding="utf-8")
    vanished = root / "not-enumerated.txt"
    vanished.write_text("keep prior catalog state", encoding="utf-8")

    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        first = scan_root(ledger, root, hash_all=True)
        assert first["state"] == "complete"
        vanished_id = ledger.connection.execute(
            "SELECT file_id FROM files WHERE relative_path='not-enumerated.txt'"
        ).fetchone()["file_id"]
        vanished.unlink()

        real_walk = os.walk

        def partial_walk(top, *args, **kwargs):
            onerror = kwargs.get("onerror")
            assert onerror is not None
            onerror(PermissionError(13, "fixture enumeration failure", str(root / "blocked")))
            yield from real_walk(top, *args, **kwargs)

        with monkeypatch.context() as context:
            context.setattr(scanner_module.os, "walk", partial_walk)
            partial = scan_root(ledger, root)

        assert partial["state"] == "partial"
        assert partial["enumeration_complete"] is False
        assert partial["missing_count"] == 0
        assert ledger.connection.execute(
            "SELECT status FROM files WHERE file_id=?", (vanished_id,)
        ).fetchone()["status"] == "active"
        root_row = ledger.connection.execute("SELECT * FROM roots").fetchone()
        assert root_row["last_complete_scan_id"] == first["scan_id"]

        complete = scan_root(ledger, root)
        assert complete["state"] == "complete"
        assert complete["missing_count"] == 1
        assert ledger.connection.execute(
            "SELECT status FROM files WHERE file_id=?", (vanished_id,)
        ).fetchone()["status"] == "missing"


def test_cancelled_scan_keeps_prior_catalog_state(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    source = root / "existing.txt"
    source.write_text("existing", encoding="utf-8")

    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        first = scan_root(ledger, root)
        source.unlink()
        cancelled = scan_root(ledger, root, cancel_check=lambda: True)
        assert cancelled["state"] == "cancelled"
        assert cancelled["enumeration_complete"] is False
        assert cancelled["missing_count"] == 0
        assert ledger.connection.execute("SELECT status FROM files").fetchone()["status"] == "active"
        assert ledger.connection.execute("SELECT last_complete_scan_id FROM roots").fetchone()[0] == first[
            "scan_id"
        ]


def test_checkpoint_hook_sees_committed_catalog_work_before_traversal_finishes(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    for index in range(3):
        (root / f"item-{index}.txt").write_text(str(index), encoding="utf-8")
    observed: list[dict[str, object]] = []
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        def checkpoint(event: dict[str, object]) -> None:
            active = ledger.connection.execute(
                "SELECT COUNT(*) FROM files WHERE root_id=? AND status='active'", (event["root_id"],)
            ).fetchone()[0]
            state = ledger.connection.execute(
                "SELECT state, enumeration_complete FROM scans WHERE scan_id=?", (event["scan_id"],)
            ).fetchone()
            observed.append({**event, "active": active, "state": state["state"], "complete": state["enumeration_complete"]})

        result = scan_root(ledger, root, batch_size=2, on_checkpoint=checkpoint)
        catalog_file_ids = {row["file_id"] for row in ledger.connection.execute("SELECT file_id FROM files")}

    assert result["state"] == "complete"
    assert observed[0]["scan_id"] == result["scan_id"]
    assert observed[0]["root_id"] == result["root_id"]
    assert observed[0]["discovered_count"] == observed[0]["active"] == 2
    assert observed[0]["hashed_count"] == 0
    assert observed[0]["enumeration_complete"] is False
    assert observed[0]["state"] == "running"
    assert observed[0]["complete"] == 0
    assert len(observed[0]["file_ids"]) == 2
    assert set(observed[0]["file_ids"]) <= catalog_file_ids


def test_scan_rejects_content_that_changes_during_hash(tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "root"
    root.mkdir()
    source = root / "changing.bin"
    source.write_bytes(b"before")
    real_sha256 = scanner_module.sha256_file

    def changing_sha256(path: Path, chunk_size: int = 8 * 1024 * 1024) -> str:
        digest = real_sha256(path, chunk_size)
        path.write_bytes(path.read_bytes() + b"-after")
        return digest

    monkeypatch.setattr(scanner_module, "sha256_file", changing_sha256)
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        result = scan_root(ledger, root, hash_all=True)
        row = ledger.connection.execute("SELECT * FROM files").fetchone()
        scan = ledger.connection.execute("SELECT * FROM scans WHERE scan_id=?", (result["scan_id"],)).fetchone()
        assert result["state"] == "complete"
        assert result["stale_input_count"] == 1
        assert row["status"] == "active"
        assert row["content_sha256"] is None
        assert scan["enumeration_complete"] == 1
        assert scan["stale_input_count"] == 1


def test_hashing_is_paged_idempotent_and_auditable(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    for index in range(7):
        (root / f"item-{index}.txt").write_text(f"value {index}", encoding="utf-8")

    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        scan = scan_root(ledger, root)
        first_hash = hash_files(ledger, root_id=scan["root_id"], page_size=2)
        assert first_hash["hashed_count"] == 7
        assert first_hash["error_count"] == 0

        repeated = hash_files(ledger, root_id=scan["root_id"], page_size=2)
        assert repeated["hashed_count"] == 0

        audited = hash_files(
            ledger, root_id=scan["root_id"], page_size=2, audit_rehash_limit=3
        )
        assert audited["audited_count"] == 3
        assert audited["changed_hash_count"] == 0

        rescan = scan_root(ledger, root, hash_all=True, batch_size=2)
        assert rescan["hashed_count"] == 0
        assert rescan["reused_hash_count"] == 7


def test_placeholder_hydration_policy_is_explicit(tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "remote.dat").write_bytes(b"fixture bytes")
    monkeypatch.setattr(scanner_module, "_materialization_state", lambda _path, _stat: "placeholder")

    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        local_only = scan_root(ledger, root, hash_all=True, hydration_policy="local_only")
        row = ledger.connection.execute("SELECT * FROM files").fetchone()
        assert local_only["skipped_hydration_count"] == 1
        assert row["materialization_state"] == "placeholder"
        assert row["content_sha256"] is None

        approved = scan_root(ledger, root, hash_all=True, hydration_policy="allow_download")
        row = ledger.connection.execute("SELECT * FROM files").fetchone()
        assert approved["hashed_count"] == 1
        assert row["content_sha256"] is not None


def test_schema_contains_durable_scan_generation_fields(tmp_path: Path) -> None:
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        assert SCHEMA_VERSION >= 22
        scan_columns = {
            row["name"] for row in ledger.connection.execute("PRAGMA table_info(scans)")
        }
        file_columns = {
            row["name"] for row in ledger.connection.execute("PRAGMA table_info(files)")
        }
        assert {
            "hydration_policy",
            "enumeration_complete",
            "missing_count",
            "errors_json",
            "checkpoint_json",
        } <= scan_columns
        assert {"materialization_state", "materialization_checked_at"} <= file_columns


def test_targeted_hashing_only_processes_committed_microbatch_file_ids(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "first.txt").write_text("first", encoding="utf-8")
    (root / "second.txt").write_text("second", encoding="utf-8")
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        scan = scan_root(ledger, root, batch_size=2)
        rows = ledger.connection.execute(
            "SELECT file_id, relative_path, content_sha256 FROM files ORDER BY relative_path"
        ).fetchall()
        result = hash_files(
            ledger, root_id=scan["root_id"], file_ids=[rows[0]["file_id"]]
        )
        assert result["hashed_count"] == 1
        current = ledger.connection.execute(
            "SELECT relative_path, content_sha256 FROM files ORDER BY relative_path"
        ).fetchall()
        assert current[0]["content_sha256"] is not None
        assert current[1]["content_sha256"] is None


def test_existing_v8_scan_history_migrates_without_losing_completion(tmp_path: Path) -> None:
    database = tmp_path / "state" / "ledger.sqlite3"
    database.parent.mkdir()
    connection = sqlite3.connect(database)
    connection.executescript(BASE_SCHEMA)
    connection.execute(
        "CREATE TABLE schema_migrations(version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL)"
    )
    connection.execute("INSERT INTO meta(key, value) VALUES('schema_version', '1')")
    connection.execute(
        "INSERT INTO schema_migrations(version, name, applied_at) VALUES(1, 'baseline', ?)",
        (utc_now(),),
    )
    for migration in MIGRATIONS:
        if migration.version > 8:
            break
        connection.executescript(migration.sql)
        connection.execute(
            "INSERT INTO schema_migrations(version, name, applied_at) VALUES(?, ?, ?)",
            (migration.version, migration.name, utc_now()),
        )
        connection.execute(
            "INSERT OR REPLACE INTO meta(key, value) VALUES('schema_version', ?)",
            (str(migration.version),),
        )
    connection.execute(
        "INSERT INTO roots(root_id, path, display_name, created_at) VALUES('root', ?, 'root', ?)",
        (str(tmp_path), utc_now()),
    )
    connection.execute(
        """
        INSERT INTO scans(scan_id, root_id, started_at, completed_at, state)
        VALUES('old-scan', 'root', ?, ?, 'completed')
        """,
        (utc_now(), utc_now()),
    )
    connection.commit()
    connection.close()

    with Ledger(database) as ledger:
        assert ledger.schema_version == SCHEMA_VERSION
        migrated = ledger.connection.execute(
            "SELECT state, enumeration_complete, hydration_policy FROM scans WHERE scan_id='old-scan'"
        ).fetchone()
        assert dict(migrated) == {
            "state": "complete",
            "enumeration_complete": 1,
            "hydration_policy": "local_only",
        }


def test_expired_scan_lease_is_recoverable_without_losing_catalog(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "item.txt").write_text("checkpoint", encoding="utf-8")
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        complete = scan_root(ledger, root)
        expired_id = "expired-scan"
        ledger.connection.execute(
            """
            INSERT INTO scans(
                scan_id, root_id, started_at, state, hydration_policy,
                lease_owner, lease_expires_at, heartbeat_at
            ) VALUES(?, ?, ?, 'running', 'local_only', 'dead-worker', ?, ?)
            """,
            (
                expired_id,
                complete["root_id"],
                utc_now(),
                (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(),
                utc_now(),
            ),
        )
        ledger.connection.commit()
        report = doctor(ledger, verify_paths=False)
        assert any(issue["kind"] == "scanNeedsRecovery" for issue in report["issues"])

        assert recover_expired_scans(ledger, root_id=complete["root_id"]) == 1
        row = ledger.connection.execute(
            "SELECT state, enumeration_complete, errors_json FROM scans WHERE scan_id=?",
            (expired_id,),
        ).fetchone()
        assert row["state"] == "failed"
        assert row["enumeration_complete"] == 0
        assert "expired_lease" in row["errors_json"]
        assert ledger.connection.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 1
