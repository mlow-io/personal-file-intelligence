from __future__ import annotations

import json
import sys
from pathlib import Path

import pfi.runs as runs_module
from pfi.db import Ledger
from pfi.jobs import register_policy, register_provider
from pfi.knowledge import register_workflow
from pfi.runs import run_spec


def test_runspec_releases_hash_ready_microbatches_before_a_large_mixed_scan_finishes(
    tmp_path: Path, monkeypatch,
) -> None:
    """Exercise the ordinary RunSpec executor across its 250-file release boundary."""
    root = tmp_path / "mixed-root"
    nested = root / "nested"
    nested.mkdir(parents=True)
    for index in range(253):
        directory = root if index % 2 == 0 else nested
        suffix = ".txt" if index % 3 else ".bin"
        (directory / f"item-{index:03d}{suffix}").write_bytes(
            f"disposable streaming fixture {index}".encode("utf-8")
        )

    observed_scan_states: list[str] = []
    real_run_job = runs_module.run_job

    def observe_release_job(*args, **kwargs):
        observed_scan_states.append(
            args[0].connection.execute("SELECT state FROM scans").fetchone()[0]
        )
        return real_run_job(*args, **kwargs)

    monkeypatch.setattr(runs_module, "run_job", observe_release_job)
    stub = Path(__file__).parents[1] / "examples" / "providers" / "persistent_stub.py"
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        register_workflow(ledger, {
            "schema_version": 1,
            "name": "persistent-fixture",
            "version": "1",
            "requirements": [{"kind": "fixture.persistent"}],
        })
        register_provider(ledger, {
            "schema_version": 1,
            "provider_id": "persistent",
            "adapter": "persistent-jsonl",
            "capabilities": [{"kind": "fixture.persistent"}],
            "config": {"command": [sys.executable, str(stub)], "timeout_seconds": 5},
            "resources": {
                "max_batch_items": 500,
                "max_batch_input_bytes": 1_048_576,
                "estimated_model_bytes": 1,
                "estimated_peak_item_bytes": 1,
            },
        })
        register_policy(ledger, {
            "name": "local",
            "version": "1",
            "tiers": [{"provider": "persistent", "kinds": ["fixture.persistent"]}],
        })
        spec = {
            "schema_version": 1,
            "roots": [str(root)],
            "index_profile": "baseline",
            "workflows": [{"name": "persistent-fixture", "version": "1", "policy": "local"}],
            "resource_profile": "interactive",
            "limits": {
                "max_files": 300,
                "max_input_bytes": 1_000_000,
                "max_pairwise_comparisons": 10,
                "max_media_items": 10,
            },
            "failure_policy": "stop",
            "stop_before": "approval",
        }

        first = run_spec(ledger, spec, worker_id="pytest-m8")
        assert first["run"]["state"] == "complete"
        # Each release job ran while the catalog scan was still open, including
        # the final partial microbatch rather than one whole-root job afterward.
        assert observed_scan_states == ["running", "running"]
        releases = ledger.connection.execute(
            "SELECT release_id, selection_id, job_id, state FROM pipeline_releases"
        ).fetchall()
        assert len(releases) == 2
        assert {row["state"] for row in releases} == {"complete"}
        assert all(row["selection_id"] and row["job_id"] for row in releases)
        selection_sizes = {
            ledger.connection.execute(
                "SELECT item_count FROM selections WHERE selection_id=?", (row["selection_id"],)
            ).fetchone()[0]
            for row in releases
        }
        assert selection_sizes == {3, 250}
        job_ids = {row["job_id"] for row in releases}
        attempts = [
            json.loads(row["measurements_json"])
            for row in ledger.connection.execute(
                """
                SELECT attempts.measurements_json
                FROM job_attempts AS attempts
                JOIN job_items AS items ON items.item_id=attempts.item_id
                WHERE items.job_id IN (?, ?)
                ORDER BY attempts.started_at
                """,
                tuple(job_ids),
            )
        ]
        assert len(attempts) == 253
        assert {attempt["persistent_worker_start_count"] for attempt in attempts} == {1}

        release_ids = {row["release_id"] for row in releases}
        job_count = ledger.connection.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
        attempt_count = len(attempts)
        resumed = run_spec(ledger, resume_run_id=first["run"]["run_id"], worker_id="pytest-m8")
        assert resumed["run"]["state"] == "complete"
        assert {
            row["release_id"]
            for row in ledger.connection.execute("SELECT release_id FROM pipeline_releases").fetchall()
        } == release_ids
        assert ledger.connection.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == job_count
        assert ledger.connection.execute("SELECT COUNT(*) FROM job_attempts").fetchone()[0] == attempt_count
