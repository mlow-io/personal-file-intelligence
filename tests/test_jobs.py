from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

import pfi.jobs as jobs_module
from pfi.db import Ledger
from pfi.jobs import (
    cancel_job,
    close_worker_runtimes,
    create_evidence_job,
    execute_provider_request,
    import_external_results,
    job_details,
    recover_expired_leases,
    register_policy,
    register_provider,
    run_job,
)
from pfi.evaluation import register_model_release
from pfi.knowledge import evidence_coverage, register_workflow
from pfi.scanner import scan_root
from pfi.search import create_selection
from pfi.vectors import vector_search


def _fixture(ledger: Ledger, root: Path) -> tuple[str, str]:
    scan = scan_root(ledger, root, hash_all=True)
    file_id = ledger.connection.execute("SELECT file_id FROM files").fetchone()["file_id"]
    selection = create_selection(
        ledger, file_ids=[file_id], query={"reason": "job test"}, root_id=scan["root_id"]
    )
    return file_id, selection["selection_id"]


def test_builtin_provider_job_is_resumable_and_completes(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "note.txt").write_text("durable job fixture", encoding="utf-8")
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        _, selection_id = _fixture(ledger, root)
        register_workflow(
            ledger,
            {"schema_version": 1, "name": "text-only", "version": "1", "requirements": [{"kind": "text.extract"}]},
        )
        register_provider(
            ledger,
            {"schema_version": 1, "provider_id": "native", "adapter": "builtin-text", "capabilities": [{"kind": "text.extract"}], "config": {}},
        )
        register_policy(
            ledger,
            {"name": "local", "version": "1", "tiers": [{"provider": "native", "kinds": ["text.extract"], "max_attempts": 2}]},
        )
        job = create_evidence_job(
            ledger, workflow="text-only", policy="local", selection_id=selection_id
        )
        assert job["item_count"] == 1
        result = run_job(ledger, job["job_id"], worker_id="pytest", limit=1)
        assert result["state"] == "completed"
        assert job_details(ledger, job["job_id"])["items"][0]["attempt_count"] == 1
        assert evidence_coverage(
            ledger, workflow="text-only", selection_id=selection_id
        )["ready"] is True
        assert run_job(ledger, job["job_id"], worker_id="pytest")["processed"] == 0


def test_item_completion_callback_observes_committed_evidence(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "note.txt").write_text("durable callback fixture", encoding="utf-8")
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        _, selection_id = _fixture(ledger, root)
        register_workflow(ledger, {
            "schema_version": 1, "name": "callback-text", "version": "1",
            "requirements": [{"kind": "text.extract"}],
        })
        register_provider(ledger, {
            "schema_version": 1, "provider_id": "native", "adapter": "builtin-text",
            "capabilities": [{"kind": "text.extract"}], "config": {},
        })
        register_policy(ledger, {
            "name": "local", "version": "1",
            "tiers": [{"provider": "native", "kinds": ["text.extract"]}],
        })
        job = create_evidence_job(
            ledger, workflow="callback-text", policy="local", selection_id=selection_id
        )
        events: list[dict[str, str | None]] = []

        def observe(event: dict[str, str | None]) -> None:
            row = ledger.connection.execute(
                "SELECT state, artifact_id FROM job_items WHERE item_id=?",
                (event["job_item_id"],),
            ).fetchone()
            assert row is not None
            assert dict(row) == {"state": "completed", "artifact_id": event["artifact_id"]}
            artifact = ledger.connection.execute(
                "SELECT 1 FROM artifacts WHERE artifact_id=?", (event["artifact_id"],)
            ).fetchone()
            assert artifact is not None
            events.append(event)
            raise RuntimeError("downstream scheduler unavailable")

        result = run_job(
            ledger, job["job_id"], worker_id="pytest", on_item_complete=observe
        )
        assert len(events) == 1
        assert events[0]["job_id"] == job["job_id"]
        assert events[0]["kind"] == "text.extract"
        assert events[0]["state"] == "completed"
        assert events[0]["artifact_id"] is not None
        assert result["completion_callback_errors"] == [{
            "job_item_id": events[0]["job_item_id"],
            "error": "downstream scheduler unavailable",
        }]
        assert ledger.connection.execute(
            "SELECT state FROM job_items WHERE item_id=?", (events[0]["job_item_id"],)
        ).fetchone()["state"] == "completed"


def test_item_completion_callback_does_not_fire_before_failed_transaction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "note.txt").write_text("rollback callback fixture", encoding="utf-8")
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        _, selection_id = _fixture(ledger, root)
        register_workflow(ledger, {
            "schema_version": 1, "name": "callback-rollback", "version": "1",
            "requirements": [{"kind": "text.extract"}],
        })
        register_provider(ledger, {
            "schema_version": 1, "provider_id": "native", "adapter": "builtin-text",
            "capabilities": [{"kind": "text.extract"}], "config": {},
        })
        register_policy(ledger, {
            "name": "local", "version": "1",
            "tiers": [{"provider": "native", "kinds": ["text.extract"]}],
        })
        job = create_evidence_job(
            ledger, workflow="callback-rollback", policy="local", selection_id=selection_id
        )
        events: list[dict[str, str | None]] = []

        def fail_at(name: str) -> None:
            if name == "artifact":
                raise ValueError("forced completion rollback")

        monkeypatch.setattr(jobs_module, "_completion_checkpoint", fail_at)
        result = run_job(
            ledger, job["job_id"], worker_id="pytest", on_item_complete=events.append
        )
        assert events == []
        assert result["state"] == "failed"
        assert ledger.connection.execute("SELECT COUNT(*) FROM artifacts").fetchone()[0] == 0


def test_builtin_text_refuses_same_metadata_content_change(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    source = root / "note.txt"
    source.write_text("alpha", encoding="utf-8")
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        _, selection_id = _fixture(ledger, root)
        register_workflow(
            ledger,
            {"schema_version": 1, "name": "text-hash-bound", "version": "1", "requirements": [{"kind": "text.extract"}]},
        )
        register_provider(
            ledger,
            {"schema_version": 1, "provider_id": "native", "adapter": "builtin-text", "capabilities": [{"kind": "text.extract"}], "config": {}},
        )
        register_policy(
            ledger,
            {"name": "once", "version": "1", "tiers": [{"provider": "native", "kinds": ["text.extract"], "max_attempts": 1}]},
        )
        job = create_evidence_job(
            ledger, workflow="text-hash-bound", policy="once", selection_id=selection_id
        )
        original = source.stat()
        source.write_text("omega", encoding="utf-8")
        os.utime(source, ns=(original.st_atime_ns, original.st_mtime_ns))

        result = run_job(ledger, job["job_id"], worker_id="pytest")

        assert result["state"] == "failed"
        assert ledger.connection.execute("SELECT COUNT(*) FROM artifacts").fetchone()[0] == 0
        error = ledger.connection.execute("SELECT error FROM job_attempts").fetchone()["error"]
        assert "pinned catalog hash" in error


def test_job_cancellation_preserves_completed_items_and_evidence(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "one.txt").write_text("one", encoding="utf-8")
    (root / "two.txt").write_text("two", encoding="utf-8")
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        scan = scan_root(ledger, root, hash_all=True)
        register_workflow(ledger, {
            "schema_version": 1, "name": "cancel", "version": "1",
            "requirements": [{"kind": "text.extract"}],
        })
        register_provider(ledger, {
            "schema_version": 1, "provider_id": "native", "adapter": "builtin-text",
            "capabilities": [{"kind": "text.extract"}], "config": {},
        })
        register_policy(ledger, {
            "name": "cancel", "version": "1",
            "tiers": [{"provider": "native", "kinds": ["text.extract"]}],
        })
        job = create_evidence_job(
            ledger, workflow="cancel", policy="cancel", root_id=scan["root_id"]
        )
        partial = run_job(ledger, job["job_id"], worker_id="pytest", limit=1)
        assert partial["state"] == "pending"
        assert ledger.connection.execute("SELECT COUNT(*) FROM artifacts").fetchone()[0] == 1
        assert cancel_job(ledger, job["job_id"])["state"] == "cancelled"
        assert cancel_job(ledger, job["job_id"])["state"] == "cancelled"
        states = {
            row["state"]: row["count"] for row in ledger.connection.execute(
                "SELECT state, COUNT(*) AS count FROM job_items GROUP BY state"
            )
        }
        assert states == {"cancelled": 1, "completed": 1}
        assert ledger.connection.execute("SELECT COUNT(*) FROM artifacts").fetchone()[0] == 1


def test_lease_recovery_and_cancellation_close_live_attempt_receipts(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "note.txt").write_text("durable interruption receipts", encoding="utf-8")
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        _, selection_id = _fixture(ledger, root)
        register_workflow(ledger, {
            "schema_version": 1, "name": "receipt", "version": "1",
            "requirements": [{"kind": "text.extract"}],
        })
        register_provider(ledger, {
            "schema_version": 1, "provider_id": "native", "adapter": "builtin-text",
            "capabilities": [{"kind": "text.extract"}], "config": {},
        })
        register_policy(ledger, {
            "name": "receipt", "version": "1",
            "tiers": [{"provider": "native", "kinds": ["text.extract"]}],
        })
        job = create_evidence_job(
            ledger, workflow="receipt", policy="receipt", selection_id=selection_id
        )
        claimed = jobs_module._claim_item(ledger, job["job_id"], "crashed-worker", 300)
        assert claimed is not None
        ledger.connection.execute(
            "UPDATE job_items SET lease_expires_at='2000-01-01T00:00:00+00:00' WHERE item_id=?",
            (claimed["item_id"],),
        )
        ledger.connection.commit()
        assert recover_expired_leases(ledger, job["job_id"]) == 1
        expired = ledger.connection.execute(
            "SELECT state, error, completed_at FROM job_attempts WHERE attempt_id=?",
            (claimed["attempt_id"],),
        ).fetchone()
        assert dict(expired)["state"] == "expired_lease"
        assert "lease expired" in expired["error"]
        assert expired["completed_at"] is not None

        reclaimed = jobs_module._claim_item(ledger, job["job_id"], "cancelled-worker", 300)
        assert reclaimed is not None
        assert cancel_job(ledger, job["job_id"])["state"] == "cancelled"
        states = [dict(row) for row in ledger.connection.execute(
            "SELECT state, completed_at FROM job_attempts ORDER BY attempt_number"
        ).fetchall()]
        assert [row["state"] for row in states] == ["expired_lease", "cancelled"]
        assert all(row["completed_at"] is not None for row in states)


def test_job_remains_pinned_to_provider_release_after_current_provider_changes(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "note.txt").write_text("pinned provider", encoding="utf-8")
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        _, selection_id = _fixture(ledger, root)
        register_workflow(ledger, {
            "schema_version": 1, "name": "pin", "version": "1",
            "requirements": [{"kind": "text.extract"}],
        })
        first = register_provider(ledger, {
            "schema_version": 1, "provider_id": "native", "adapter": "builtin-text",
            "capabilities": [{"kind": "text.extract"}], "config": {"release": 1},
        })
        register_policy(ledger, {
            "name": "pin", "version": "1",
            "tiers": [{"provider": "native", "kinds": ["text.extract"]}],
        })
        job = create_evidence_job(ledger, workflow="pin", policy="pin", selection_id=selection_id)
        second = register_provider(ledger, {
            "schema_version": 1, "provider_id": "native", "adapter": "builtin-text",
            "capabilities": [{"kind": "text.extract"}], "config": {"release": 2},
        })
        assert first["provider_release_id"] != second["provider_release_id"]
        assert run_job(ledger, job["job_id"], worker_id="pytest")["state"] == "completed"
        artifact = ledger.connection.execute("SELECT provider_release_id FROM artifacts").fetchone()
        assert artifact["provider_release_id"] == first["provider_release_id"]


def test_resource_pressure_pauses_and_hard_byte_limit_refuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "note.txt").write_text("resource budget", encoding="utf-8")
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        _, selection_id = _fixture(ledger, root)
        register_workflow(ledger, {
            "schema_version": 1, "name": "resource", "version": "1",
            "requirements": [{"kind": "text.extract"}],
        })
        register_provider(ledger, {
            "schema_version": 1, "provider_id": "native", "adapter": "builtin-text",
            "capabilities": [{"kind": "text.extract"}], "config": {},
            "resources": {"estimated_peak_item_bytes": 1024},
        })
        register_policy(ledger, {
            "name": "resource", "version": "1",
            "tiers": [{"provider": "native", "kinds": ["text.extract"]}],
        })
        paused_job = create_evidence_job(
            ledger, workflow="resource", policy="resource", selection_id=selection_id
        )
        monkeypatch.setenv("PFI_TEST_AVAILABLE_MEMORY_BYTES", "1")
        paused = run_job(ledger, paused_job["job_id"], worker_id="pytest")
        assert paused["state"] == "pending"
        assert paused["resource_pause"] is not None
        assert ledger.connection.execute("SELECT state FROM job_attempts").fetchone()["state"] == "paused_resource"
        assert ledger.connection.execute("SELECT COUNT(*) FROM artifacts").fetchone()[0] == 0

        monkeypatch.delenv("PFI_TEST_AVAILABLE_MEMORY_BYTES")
        refused = run_job(
            ledger, paused_job["job_id"], worker_id="pytest",
            resource_limits={"max_item_input_bytes": 1},
        )
        assert refused["state"] == "failed"
        assert ledger.connection.execute("SELECT COUNT(*) FROM artifacts").fetchone()[0] == 0


def test_persistent_worker_loads_once_for_multiple_durable_items(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "one.txt").write_text("one", encoding="utf-8")
    (root / "two.txt").write_text("two", encoding="utf-8")
    stub = Path(__file__).parents[1] / "examples" / "providers" / "persistent_stub.py"
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        scan = scan_root(ledger, root, hash_all=True)
        register_workflow(ledger, {
            "schema_version": 1, "name": "persistent", "version": "1",
            "requirements": [{"kind": "fixture.persistent"}],
        })
        register_provider(ledger, {
            "schema_version": 1, "provider_id": "persistent", "adapter": "persistent-jsonl",
            "capabilities": [{"kind": "fixture.persistent"}],
            "config": {"command": [sys.executable, str(stub)], "timeout_seconds": 5},
            "resources": {
                "max_batch_items": 4, "max_batch_input_bytes": 1048576,
                "estimated_model_bytes": 1, "estimated_peak_item_bytes": 1,
            },
        })
        register_policy(ledger, {
            "name": "persistent", "version": "1",
            "tiers": [{"provider": "persistent", "kinds": ["fixture.persistent"]}],
        })
        job = create_evidence_job(
            ledger, workflow="persistent", policy="persistent", root_id=scan["root_id"]
        )
        result = run_job(ledger, job["job_id"], worker_id="pytest")
        assert result["state"] == "completed"
        assert result["processed"] == 2
        attempts = [json.loads(row["measurements_json"]) for row in ledger.connection.execute(
            "SELECT measurements_json FROM job_attempts ORDER BY attempt_number, attempt_id"
        )]
        assert [item["persistent_worker_start_count"] for item in attempts] == [1, 1]
        assert all(item["persistent_worker_heartbeats"] == 1 for item in attempts)
        assert [item["batch_item_count"] for item in attempts] == [2, 2]
        assert len({item["batch_provider_release_id"] for item in attempts}) == 1


def test_persistent_batch_waits_for_same_tier_prerequisites(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    for index in range(5):
        (root / f"item-{index}.txt").write_text(f"dependency fixture {index}", encoding="utf-8")
    stub = Path(__file__).parents[1] / "examples" / "providers" / "persistent_stub.py"
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        scan = scan_root(ledger, root, hash_all=True)
        register_workflow(ledger, {
            "schema_version": 1, "name": "dependent-persistent", "version": "1",
            "requirements": [
                {"kind": "text.extract", "config": {"evidence_scope": "content"}},
                {
                    "kind": "fixture.persistent", "provider": "persistent",
                    "config": {"input_evidence": ["text.extract"], "evidence_scope": "content"},
                },
            ],
        })
        register_provider(ledger, {
            "schema_version": 1, "provider_id": "native", "adapter": "builtin-text",
            "capabilities": [{"kind": "text.extract"}], "config": {},
        })
        register_provider(ledger, {
            "schema_version": 1, "provider_id": "persistent", "adapter": "persistent-jsonl",
            "capabilities": [{"kind": "fixture.persistent"}],
            "config": {"command": [sys.executable, str(stub)], "timeout_seconds": 5},
            "resources": {
                "max_batch_items": 4, "max_batch_input_bytes": 1048576,
                "estimated_model_bytes": 1, "estimated_peak_item_bytes": 1,
            },
        })
        register_policy(ledger, {
            "name": "dependent-persistent", "version": "1",
            "tiers": [
                {"provider": "native", "kinds": ["text.extract"]},
                {"provider": "persistent", "kinds": ["fixture.persistent"]},
            ],
        })
        job = create_evidence_job(
            ledger, workflow="dependent-persistent", policy="dependent-persistent", root_id=scan["root_id"]
        )
        assert run_job(ledger, job["job_id"], worker_id="pytest")["state"] == "completed"
        attempts = [json.loads(row["measurements_json"]) for row in ledger.connection.execute(
            """
            SELECT attempts.measurements_json FROM job_attempts AS attempts
            JOIN job_items AS items ON items.item_id=attempts.item_id
            WHERE items.kind='fixture.persistent' ORDER BY attempts.started_at, attempts.attempt_id
            """
        )]
        assert [item["batch_item_count"] for item in attempts] == [4, 4, 4, 4, 1]
        assert [item["persistent_worker_start_count"] for item in attempts] == [1, 1, 1, 1, 1]


def test_persistent_batch_intersects_provider_and_profile_queue_limits() -> None:
    resources = {
        "max_batch_items": 16,
        "max_batch_input_bytes": 500,
    }
    assert jobs_module._batch_bounds(
        resources, profile="balanced", limits={"max_queue_items": 3, "max_queue_bytes": 200}
    ) == (3, 200)
    assert jobs_module._batch_bounds(resources, profile="interactive", limits=None)[0] == 8
    with pytest.raises(ValueError, match="positive"):
        jobs_module._batch_bounds(resources, profile="balanced", limits={"max_queue_items": 0})


def test_executor_session_reuses_one_persistent_worker_across_jobs(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "one.txt").write_text("one", encoding="utf-8")
    (root / "two.txt").write_text("two", encoding="utf-8")
    stub = Path(__file__).parents[1] / "examples" / "providers" / "persistent_stub.py"
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        scan = scan_root(ledger, root, hash_all=True)
        file_ids = [row["file_id"] for row in ledger.connection.execute(
            "SELECT file_id FROM files ORDER BY relative_path"
        )]
        selections = [create_selection(ledger, file_ids=[file_id], root_id=scan["root_id"], query={"test": file_id}) for file_id in file_ids]
        register_workflow(ledger, {"schema_version": 1, "name": "session", "version": "1", "requirements": [{"kind": "fixture.session"}]})
        register_provider(ledger, {
            "schema_version": 1, "provider_id": "session", "adapter": "persistent-jsonl",
            "capabilities": [{"kind": "fixture.session"}],
            "config": {"command": [sys.executable, str(stub)], "timeout_seconds": 5},
            "resources": {"max_batch_items": 4, "max_batch_input_bytes": 1048576, "estimated_model_bytes": 1, "estimated_peak_item_bytes": 1},
        })
        register_policy(ledger, {"name": "session", "version": "1", "tiers": [{"provider": "session", "kinds": ["fixture.session"]}]})
        jobs = [create_evidence_job(ledger, workflow="session", policy="session", selection_id=item["selection_id"]) for item in selections]
        runtimes: dict[str, object] = {}
        try:
            for job in jobs:
                assert run_job(ledger, job["job_id"], worker_id="pytest", worker_runtimes=runtimes)["state"] == "completed"
        finally:
            close_worker_runtimes(runtimes)  # type: ignore[arg-type]
        attempts = [json.loads(row["measurements_json"]) for row in ledger.connection.execute("SELECT measurements_json FROM job_attempts ORDER BY started_at")]
        assert [item["persistent_worker_start_count"] for item in attempts] == [1, 1]


def test_unexpected_job_exception_closes_persistent_worker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "item.txt").write_text("close worker on interruption", encoding="utf-8")
    closed: list[str] = []

    class Runtime:
        def close(self) -> None:
            closed.append("closed")

    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        _, selection_id = _fixture(ledger, root)
        register_workflow(ledger, {
            "schema_version": 1, "name": "unexpected", "version": "1",
            "requirements": [{"kind": "fixture.unexpected"}],
        })
        register_provider(ledger, {
            "schema_version": 1, "provider_id": "unexpected", "adapter": "persistent-jsonl",
            "capabilities": [{"kind": "fixture.unexpected"}], "config": {"command": ["unused"]},
        })
        register_policy(ledger, {
            "name": "unexpected", "version": "1",
            "tiers": [{"provider": "unexpected", "kinds": ["fixture.unexpected"]}],
        })
        job = create_evidence_job(
            ledger, workflow="unexpected", policy="unexpected", selection_id=selection_id
        )

        def interrupted_batch(
            _ledger: Ledger, _items: list[dict[str, object]], *, resources: dict[str, object],
            resource_profile: str, resource_limits: dict[str, int] | None,
            worker_runtimes: dict[str, Runtime],
        ) -> tuple[list[object], list[object]]:
            assert resources["max_batch_items"] >= 1
            assert resource_profile == "balanced"
            assert resource_limits is None
            worker_runtimes["unexpected"] = Runtime()
            raise RuntimeError("simulated interruption")

        monkeypatch.setattr(jobs_module, "_execute_persistent_batch", interrupted_batch)
        with pytest.raises(RuntimeError, match="simulated interruption"):
            run_job(ledger, job["job_id"], worker_id="pytest")

    assert closed == ["closed"]


def test_interrupted_persistent_batch_recovers_expired_leases_without_repeating_artifacts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "root"
    root.mkdir()
    for index in range(5):
        (root / f"item-{index}.txt").write_text(f"recover batch {index}", encoding="utf-8")
    stub = Path(__file__).parents[1] / "examples" / "providers" / "persistent_stub.py"
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        scan = scan_root(ledger, root, hash_all=True)
        register_workflow(ledger, {
            "schema_version": 1, "name": "interrupted-batch", "version": "1",
            "requirements": [{"kind": "fixture.interrupted"}],
        })
        register_provider(ledger, {
            "schema_version": 1, "provider_id": "persistent", "adapter": "persistent-jsonl",
            "capabilities": [{"kind": "fixture.interrupted"}],
            "config": {"command": [sys.executable, str(stub)], "timeout_seconds": 5},
            "resources": {
                "max_batch_items": 4, "max_batch_input_bytes": 1048576,
                "estimated_model_bytes": 1, "estimated_peak_item_bytes": 1,
            },
        })
        register_policy(ledger, {
            "name": "interrupted-batch", "version": "1",
            "tiers": [{"provider": "persistent", "kinds": ["fixture.interrupted"]}],
        })
        job = create_evidence_job(
            ledger, workflow="interrupted-batch", policy="interrupted-batch", root_id=scan["root_id"]
        )
        original = jobs_module._execute_persistent_batch

        def interrupt_once(*_args: object, **_kwargs: object) -> tuple[list[object], list[object]]:
            raise RuntimeError("simulated process interruption")

        monkeypatch.setattr(jobs_module, "_execute_persistent_batch", interrupt_once)
        with pytest.raises(RuntimeError, match="simulated process interruption"):
            run_job(ledger, job["job_id"], worker_id="interrupted-worker")
        live_attempts = ledger.connection.execute(
            "SELECT COUNT(*) FROM job_attempts WHERE state='running'"
        ).fetchone()[0]
        assert live_attempts == 4
        ledger.connection.execute(
            "UPDATE job_items SET lease_expires_at='2000-01-01T00:00:00+00:00' WHERE state='running'"
        )
        ledger.connection.commit()
        monkeypatch.setattr(jobs_module, "_execute_persistent_batch", original)
        resumed = run_job(ledger, job["job_id"], worker_id="recovery-worker")
        assert resumed["state"] == "completed"
        assert ledger.connection.execute("SELECT COUNT(*) FROM artifacts").fetchone()[0] == 5
        attempt_states = {
            row["state"]: row["count"] for row in ledger.connection.execute(
                "SELECT state, COUNT(*) AS count FROM job_attempts GROUP BY state"
            )
        }
        assert attempt_states == {"completed": 5, "expired_lease": 4}
        assert len({row["item_id"] for row in ledger.connection.execute(
            "SELECT item_id FROM job_attempts WHERE state='completed'"
        )}) == 5


def test_persistent_worker_restarts_after_process_death_and_retries_item(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "item.txt").write_text("restart me", encoding="utf-8")
    marker = tmp_path / "crashed-once"
    worker = tmp_path / "crash_once.py"
    worker.write_text(
        """
import json, pathlib, sys
marker = pathlib.Path(sys.argv[1])
def emit(value): print(json.dumps(value), flush=True)
emit({'schema_version': 1, 'type': 'ready', 'observed_memory_bytes': 1})
for line in sys.stdin:
    frame = json.loads(line)
    if frame.get('type') == 'shutdown': break
    if not marker.exists():
        marker.write_text('crashed')
        raise SystemExit(17)
    for request in frame['requests']:
        emit({'schema_version': 1, 'type': 'result', 'batch_id': frame['batch_id'],
              'request_id': request['request_id'], 'result': {
                  'schema_version': 1, 'status': 'completed', 'model': 'restart-fixture',
                  'version': '1', 'payload': {'recovered': True}}})
""".lstrip(),
        encoding="utf-8",
    )
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        scan = scan_root(ledger, root, hash_all=True)
        register_workflow(ledger, {
            "schema_version": 1, "name": "restart", "version": "1",
            "requirements": [{"kind": "fixture.restart"}],
        })
        register_provider(ledger, {
            "schema_version": 1, "provider_id": "restart", "adapter": "persistent-jsonl",
            "capabilities": [{"kind": "fixture.restart"}],
            "config": {"command": [sys.executable, str(worker), str(marker)], "timeout_seconds": 2},
            "resources": {"estimated_model_bytes": 1, "estimated_peak_item_bytes": 1},
        })
        register_policy(ledger, {
            "name": "restart", "version": "1",
            "tiers": [{"provider": "restart", "kinds": ["fixture.restart"], "max_attempts": 2}],
        })
        job = create_evidence_job(
            ledger, workflow="restart", policy="restart", root_id=scan["root_id"]
        )
        result = run_job(ledger, job["job_id"], worker_id="pytest")
        assert result["state"] == "completed"
        attempts = ledger.connection.execute(
            "SELECT state, error, measurements_json FROM job_attempts ORDER BY attempt_number"
        ).fetchall()
        assert [row["state"] for row in attempts] == ["failed", "completed"]
        assert "exited with code 17" in attempts[0]["error"]
        measurements = json.loads(attempts[1]["measurements_json"])
        assert measurements["persistent_worker_start_count"] == 2

def test_content_scoped_evidence_runs_once_for_duplicate_bytes(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "one.txt").write_text("same bytes", encoding="utf-8")
    (root / "two.txt").write_text("same bytes", encoding="utf-8")
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        scan = scan_root(ledger, root, hash_all=True)
        file_ids = [row["file_id"] for row in ledger.connection.execute(
            "SELECT file_id FROM files ORDER BY relative_path"
        )]
        selection = create_selection(
            ledger, file_ids=file_ids, query={"reason": "duplicate content"}, root_id=scan["root_id"]
        )
        register_workflow(ledger, {
            "schema_version": 1, "name": "content-text", "version": "1",
            "requirements": [{"kind": "text.extract", "config": {"evidence_scope": "content"}}],
        })
        register_provider(ledger, {
            "schema_version": 1, "provider_id": "native", "adapter": "builtin-text",
            "capabilities": [{"kind": "text.extract"}], "config": {},
        })
        register_policy(ledger, {
            "name": "local", "version": "1",
            "tiers": [{"provider": "native", "kinds": ["text.extract"]}],
        })
        job = create_evidence_job(
            ledger, workflow="content-text", policy="local", selection_id=selection["selection_id"]
        )
        result = run_job(ledger, job["job_id"], worker_id="pytest")
        assert result["state"] == "completed"
        assert result["processed"] == 1
        assert ledger.connection.execute("SELECT COUNT(*) FROM artifacts").fetchone()[0] == 2
        assert ledger.connection.execute("SELECT COUNT(*) FROM content_evidence").fetchone()[0] == 1
        assert ledger.connection.execute("SELECT SUM(attempt_count) FROM job_items").fetchone()[0] == 1
        assert {row["relative_path"] for row in ledger.connection.execute(
            "SELECT relative_path FROM files"
        )} == {"one.txt", "two.txt"}


@pytest.mark.parametrize("checkpoint", ["artifact", "vector", "provenance", "item", "attempt"])
def test_completion_is_atomic_at_every_write_boundary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, checkpoint: str
) -> None:
    root = tmp_path / checkpoint
    root.mkdir()
    (root / "note.txt").write_text("atomic result", encoding="utf-8")
    with Ledger(tmp_path / f"{checkpoint}.sqlite3") as ledger:
        _, selection_id = _fixture(ledger, root)
        register_workflow(ledger, {
            "schema_version": 1, "name": "atomic", "version": "1",
            "requirements": [{"kind": "text.extract", "config": {"evidence_scope": "content"}}],
        })
        register_provider(ledger, {
            "schema_version": 1, "provider_id": "native", "adapter": "builtin-text",
            "capabilities": [{"kind": "text.extract"}], "config": {},
        })
        register_policy(ledger, {
            "name": "once", "version": "1",
            "tiers": [{"provider": "native", "kinds": ["text.extract"]}],
        })
        job = create_evidence_job(ledger, workflow="atomic", policy="once", selection_id=selection_id)

        def fail_at(name: str) -> None:
            if name == checkpoint:
                raise ValueError(f"injected failure at {name}")

        monkeypatch.setattr(jobs_module, "_completion_checkpoint", fail_at)
        result = run_job(ledger, job["job_id"], worker_id="pytest")
        assert result["state"] == "failed"
        assert ledger.connection.execute("SELECT COUNT(*) FROM artifacts").fetchone()[0] == 0
        assert ledger.connection.execute("SELECT COUNT(*) FROM content_evidence").fetchone()[0] == 0
        assert ledger.connection.execute("SELECT COUNT(*) FROM vector_artifacts").fetchone()[0] == 0
        attempt = ledger.connection.execute("SELECT state, result_json FROM job_attempts").fetchone()
        assert attempt["state"] == "failed"
        assert attempt["result_json"] is None


def test_external_agent_result_and_expired_lease_recovery(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "photo.jpg").write_bytes(b"fixture")
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        _, selection_id = _fixture(ledger, root)
        register_workflow(
            ledger,
            {"schema_version": 1, "name": "classify", "version": "1", "requirements": [{"kind": "classification.document", "minimum_confidence": 0.8}]},
        )
        register_provider(
            ledger,
            {"schema_version": 1, "provider_id": "review", "adapter": "external-agent", "capabilities": [{"kind": "*"}], "config": {}},
        )
        register_policy(
            ledger,
            {"name": "review", "version": "1", "tiers": [{"provider": "review", "kinds": ["*"], "minimum_confidence": 0.8}]},
        )
        job = create_evidence_job(
            ledger, workflow="classify", policy="review", selection_id=selection_id
        )
        waiting = run_job(ledger, job["job_id"], worker_id="pytest")
        assert waiting["state"] == "awaiting_external"
        request = waiting["external_requests"][0]
        result_file = tmp_path / "results.jsonl"
        result_file.write_text(
            json.dumps({
                "schema_version": 1,
                "job_item_id": request["job_item_id"],
                "status": "completed",
                "model": "pytest-agent",
                "version": "1",
                "confidence": 0.95,
                "payload": {"label": "reference", "decision": "reference"},
            }) + "\n",
            encoding="utf-8",
        )
        imported = import_external_results(ledger, result_file)
        assert imported["imported_count"] == 1
        assert imported["jobs"][0]["state"] == "completed"

        item_id = request["job_item_id"]
        ledger.connection.execute(
            "UPDATE job_items SET state='running', lease_owner='dead', lease_expires_at='2000-01-01T00:00:00+00:00' WHERE item_id=?",
            (item_id,),
        )
        ledger.connection.commit()
        assert recover_expired_leases(ledger, job["job_id"]) == 1
        recovered = ledger.connection.execute("SELECT state FROM job_items WHERE item_id=?", (item_id,)).fetchone()
        assert recovered["state"] == "pending"


def test_command_json_provider_add_in_contract(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "receipt.txt").write_text("Receipt from local store", encoding="utf-8")
    worker = Path(__file__).parents[1] / "examples" / "providers" / "keyword_document_classifier.py"
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        _, selection_id = _fixture(ledger, root)
        register_workflow(
            ledger,
            {"schema_version": 1, "name": "command-classify", "version": "1", "requirements": [
                {"kind": "classification.document", "minimum_confidence": 0.8}
            ]},
        )
        register_provider(
            ledger,
            {"schema_version": 1, "provider_id": "keyword", "adapter": "command-json",
             "capabilities": [{"kind": "classification.document"}],
             "config": {"command": ["/usr/bin/python3", str(worker)], "timeout_seconds": 10}},
        )
        register_policy(
            ledger,
            {"name": "command", "version": "1", "tiers": [
                {"provider": "keyword", "kinds": ["classification.document"], "minimum_confidence": 0.8}
            ]},
        )
        job = create_evidence_job(
            ledger, workflow="command-classify", policy="command", selection_id=selection_id
        )
        result = run_job(ledger, job["job_id"], worker_id="pytest")
        assert result["state"] == "completed"
        artifact = ledger.connection.execute(
            "SELECT payload_json FROM artifacts WHERE kind='classification.document'"
        ).fetchone()
        assert json.loads(artifact["payload_json"])["label"] == "receipt"


@pytest.mark.parametrize("mode", ["missing_schema", "non_finite", "oversized"])
def test_malformed_provider_results_fail_without_persisting_evidence(
    tmp_path: Path, mode: str
) -> None:
    root = tmp_path / mode
    root.mkdir()
    (root / "note.txt").write_text("malformed provider", encoding="utf-8")
    worker = tmp_path / f"{mode}.py"
    if mode == "missing_schema":
        output = "{'status':'completed','model':'bad','version':'1','payload':{}}"
    elif mode == "non_finite":
        output = "{'schema_version':1,'status':'completed','model':'bad','version':'1','confidence':float('nan'),'payload':{}}"
    else:
        output = "{'schema_version':1,'status':'completed','model':'bad','version':'1','payload':{'text':'x'*1100000}}"
    worker.write_text(
        "import json\n" + f"print(json.dumps({output}))\n",
        encoding="utf-8",
    )
    with Ledger(tmp_path / f"{mode}.sqlite3") as ledger:
        _, selection_id = _fixture(ledger, root)
        register_workflow(ledger, {
            "schema_version": 1, "name": mode, "version": "1",
            "requirements": [{"kind": "text.extract"}],
        })
        register_provider(ledger, {
            "schema_version": 1, "provider_id": "bad", "adapter": "command-json",
            "capabilities": [{"kind": "text.extract"}],
            "config": {"command": ["/usr/bin/python3", str(worker)]},
        })
        register_policy(ledger, {
            "name": mode, "version": "1", "tiers": [{"provider": "bad", "kinds": ["text.extract"]}],
        })
        job = create_evidence_job(ledger, workflow=mode, policy=mode, selection_id=selection_id)
        result = run_job(ledger, job["job_id"], worker_id="pytest")
        assert result["state"] == "failed"
        assert ledger.connection.execute("SELECT COUNT(*) FROM artifacts").fetchone()[0] == 0
        assert ledger.connection.execute("SELECT state FROM job_attempts").fetchone()["state"] == "failed"


def test_evidence_dependency_unblocks_and_records_vector_provenance(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "note.txt").write_text("dependency-aware embedding", encoding="utf-8")
    worker = Path(__file__).parents[1] / "examples" / "providers" / "evidence_embedding.py"
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        _, selection_id = _fixture(ledger, root)
        register_workflow(
            ledger,
            {
                "schema_version": 1, "name": "chained", "version": "1",
                "requirements": [
                    {"kind": "text.extract"},
                    {"kind": "embedding.text", "config": {"input_evidence": ["text.extract"]}},
                ],
            },
        )
        register_provider(
            ledger,
            {"schema_version": 1, "provider_id": "native", "adapter": "builtin-text", "capabilities": [{"kind": "text.extract"}], "config": {}},
        )
        register_provider(
            ledger,
            {
                "schema_version": 1, "provider_id": "embedding", "adapter": "command-json",
                "capabilities": [{"kind": "embedding.text"}],
                "config": {"command": ["/usr/bin/python3", str(worker)]},
            },
        )
        register_policy(
            ledger,
            {
                "name": "chained", "version": "1",
                "tiers": [
                    {"provider": "native", "kinds": ["text.extract"]},
                    {"provider": "embedding", "kinds": ["embedding.text"]},
                ],
            },
        )
        job = create_evidence_job(
            ledger, workflow="chained", policy="chained", selection_id=selection_id
        )
        states = {
            row["kind"]: row["state"]
            for row in ledger.connection.execute("SELECT kind, state FROM job_items WHERE job_id=?", (job["job_id"],))
        }
        assert states == {"embedding.text": "blocked_dependency", "text.extract": "pending"}
        result = run_job(ledger, job["job_id"], worker_id="pytest")
        assert result["state"] == "completed"
        vector = ledger.connection.execute(
            """
            SELECT v.dims, a.payload_json FROM vector_artifacts v
            JOIN artifacts a ON a.artifact_id=v.artifact_id
            WHERE a.kind='embedding.text'
            """
        ).fetchone()
        assert vector["dims"] == 3
        assert "embedding" not in json.loads(vector["payload_json"])
        # Each completed job artifact has a direct immutable source-file edge;
        # the embedding has an additional explicit upstream text-evidence edge.
        assert ledger.connection.execute("SELECT COUNT(*) FROM artifact_inputs").fetchone()[0] == 3
        release = register_model_release(
            ledger,
            {
                "provider_id": "embedding", "name": "fixture-vector", "version": "1",
                "model_id": "example-evidence-embedding", "revision": "1",
            },
        )
        search = vector_search(
            ledger, query="find this", release_value=release["release_id"],
            kind="embedding.text", limit=5,
        )
        assert search["count"] == 1
        assert search["items"][0]["score"] == 1.0


def test_sensitive_consensus_requires_two_independent_agreeing_inputs(tmp_path: Path) -> None:
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        register_provider(
            ledger,
            {
                "schema_version": 1, "provider_id": "consensus", "adapter": "builtin-sensitive-consensus",
                "capabilities": [{"kind": "classification.sensitive"}],
                "config": {},
            },
        )
        base = {
            "schema_version": 1,
            "request_id": "fixture-item",
            "job_item_id": "fixture-item",
            "file_id": "fixture-file",
            "relative_path": "fixture.jpg",
            "mime_type": "image/jpeg",
            "byte_size": 1,
            "requirement": {},
            "kind": "classification.sensitive",
            "evidence_inputs": [
                {"artifact_id": "apple", "kind": "classification.sensitive.apple", "payload": {"decision": "safe"}},
                {"artifact_id": "vit", "kind": "classification.sensitive.vit", "payload": {"decision": "safe", "confidence": 0.94}},
            ],
        }
        agreed = execute_provider_request(ledger, "consensus", base)
        assert agreed["status"] == "completed"
        assert agreed["payload"]["decision"] == "safe"
        base["evidence_inputs"][1]["payload"]["decision"] = "unsafe"
        disagreed = execute_provider_request(ledger, "consensus", base)
        assert disagreed["status"] == "ambiguous"
        assert disagreed["payload"]["decision"] == "ambiguous"
