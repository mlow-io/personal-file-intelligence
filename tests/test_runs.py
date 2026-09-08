from __future__ import annotations

import json
import sys
from pathlib import Path

import pfi.runs as runs_module
from pfi.db import Ledger
from pfi.jobs import register_policy, register_provider
from pfi.knowledge import register_workflow
from pfi.runs import _streaming_admission, run_spec


def test_runspec_composes_baseline_and_workflow_with_stable_handles(
    tmp_path: Path, monkeypatch,
) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "note.txt").write_text("bounded orchestration", encoding="utf-8")
    real_run_job = runs_module.run_job
    scan_states: list[str] = []

    def observe_streaming_run(*args, **kwargs):
        scan_states.extend(
            row["state"] for row in args[0].connection.execute("SELECT state FROM scans").fetchall()
        )
        return real_run_job(*args, **kwargs)

    monkeypatch.setattr(runs_module, "run_job", observe_streaming_run)
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        register_workflow(ledger, {
            "schema_version": 1, "name": "documents", "version": "1",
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
        spec = {
            "schema_version": 1,
            "roots": [str(root)],
            "index_profile": "baseline",
            "workflows": [{"name": "documents", "version": "1", "policy": "local"}],
            "resource_profile": "interactive",
            "limits": {
                "max_files": 10,
                "max_input_bytes": 100000,
                "max_pairwise_comparisons": 10,
                "max_media_items": 10,
            },
            "failure_policy": "stop",
            "stop_before": "approval",
        }
        result = run_spec(ledger, spec, worker_id="pytest")
        assert result["run"]["state"] == "complete"
        assert [(step["name"], step["handle_type"]) for step in result["steps"]] == [
            ("index:0", "pipeline-run"),
            ("workflow:0:0", "pipeline-release-registry"),
        ]
        assert scan_states == ["running"]
        admission = result["steps"][0]["result"]["streaming_admission"]
        assert admission["eligible"] is True
        assert admission["preview"]["file_count"] == 1
        assert ledger.connection.execute("SELECT COUNT(*) FROM artifacts").fetchone()[0] == 1
        job_count = ledger.connection.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
        releases = ledger.connection.execute(
            "SELECT state, selection_id, job_id FROM pipeline_releases"
        ).fetchall()
        assert len(releases) == 1
        assert dict(releases[0])["state"] == "complete"
        assert dict(releases[0])["selection_id"] is not None
        assert dict(releases[0])["job_id"] is not None
        resumed = run_spec(ledger, resume_run_id=result["run"]["run_id"], worker_id="pytest")
        assert resumed["run"]["state"] == "complete"
        assert ledger.connection.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == job_count


def test_runspec_refuses_root_limits_before_enrichment(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "large.txt").write_bytes(b"x" * 20)
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        result = run_spec(ledger, {
            "schema_version": 1,
            "roots": [str(root)],
            "index_profile": "baseline",
            "workflows": [],
            "resource_profile": "balanced",
            "limits": {"max_input_bytes": 10},
            "failure_policy": "stop",
            "stop_before": "approval",
        })
        assert result["run"]["state"] == "failed"
        assert "max_input_bytes" in result["run"]["error"]


def test_streaming_admission_refuses_incomplete_or_over_limit_previews(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "one.txt").write_bytes(b"12345")
    (root / "two.txt").write_bytes(b"67890")
    over_limit = _streaming_admission(str(root), {"max_files": 1, "max_input_bytes": 20})
    assert over_limit["eligible"] is False
    assert over_limit["preview"]["truncated"] is False
    assert any("max_files" in reason for reason in over_limit["reasons"])

    bytes_over = _streaming_admission(str(root), {"max_files": 10, "max_input_bytes": 9})
    assert bytes_over["eligible"] is False
    assert any("max_input_bytes" in reason for reason in bytes_over["reasons"])


def test_runspec_reuses_persistent_worker_across_compatible_workflow_jobs(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "note.txt").write_text("session reuse", encoding="utf-8")
    stub = Path(__file__).parents[1] / "examples" / "providers" / "persistent_stub.py"
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        for name, kind in (("first", "fixture.first"), ("second", "fixture.second")):
            register_workflow(ledger, {"schema_version": 1, "name": name, "version": "1", "requirements": [{"kind": kind}]})
        register_provider(ledger, {
            "schema_version": 1, "provider_id": "persistent", "adapter": "persistent-jsonl",
            "capabilities": [{"kind": "fixture.first"}, {"kind": "fixture.second"}],
            "config": {"command": [sys.executable, str(stub)], "timeout_seconds": 5},
            "resources": {"max_batch_items": 4, "max_batch_input_bytes": 1048576, "estimated_model_bytes": 1, "estimated_peak_item_bytes": 1},
        })
        register_policy(ledger, {"name": "local", "version": "1", "tiers": [{"provider": "persistent", "kinds": ["fixture.first", "fixture.second"]}]})
        result = run_spec(ledger, {
            "schema_version": 1, "roots": [str(root)], "index_profile": "baseline",
            "workflows": [{"name": "first", "version": "1", "policy": "local"}, {"name": "second", "version": "1", "policy": "local"}],
            "resource_profile": "interactive", "limits": {"max_files": 10, "max_input_bytes": 100000, "max_pairwise_comparisons": 10, "max_media_items": 10},
            "failure_policy": "stop", "stop_before": "approval",
        }, worker_id="pytest")
        assert result["run"]["state"] == "complete"
        attempts = [json.loads(row["measurements_json"]) for row in ledger.connection.execute("SELECT measurements_json FROM job_attempts ORDER BY started_at")]
        assert [attempt["persistent_worker_start_count"] for attempt in attempts] == [1, 1]


def test_runspec_batches_compatible_streaming_release_jobs(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "note.txt").write_text("cross release batch", encoding="utf-8")
    stub = Path(__file__).parents[1] / "examples" / "providers" / "persistent_stub.py"
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        for name in ("first", "second"):
            register_workflow(ledger, {
                "schema_version": 1, "name": name, "version": "1",
                "requirements": [{"kind": "fixture.shared"}],
            })
        register_provider(ledger, {
            "schema_version": 1, "provider_id": "persistent", "adapter": "persistent-jsonl",
            "capabilities": [{"kind": "fixture.shared"}],
            "config": {"command": [sys.executable, str(stub)], "timeout_seconds": 5},
            "resources": {"max_batch_items": 4, "max_batch_input_bytes": 1048576,
                          "estimated_model_bytes": 1, "estimated_peak_item_bytes": 1},
        })
        register_policy(ledger, {
            "name": "local", "version": "1",
            "tiers": [{"provider": "persistent", "kinds": ["fixture.shared"]}],
        })
        result = run_spec(ledger, {
            "schema_version": 1, "roots": [str(root)], "index_profile": "baseline",
            "workflows": [
                {"name": "first", "version": "1", "policy": "local"},
                {"name": "second", "version": "1", "policy": "local"},
            ],
            "resource_profile": "interactive",
            "limits": {"max_files": 10, "max_input_bytes": 100000,
                       "max_pairwise_comparisons": 10, "max_media_items": 10},
            "failure_policy": "stop", "stop_before": "approval",
        }, worker_id="pytest")
        assert result["run"]["state"] == "complete"
        releases = ledger.connection.execute(
            "SELECT job_id FROM pipeline_releases ORDER BY release_id"
        ).fetchall()
        assert len(releases) == 2
        assert len({release["job_id"] for release in releases}) == 2
        attempts = ledger.connection.execute(
            """
            SELECT ji.job_id, ji.state, ja.measurements_json
            FROM job_attempts ja JOIN job_items ji ON ji.item_id=ja.item_id
            ORDER BY ja.attempt_id
            """
        ).fetchall()
        assert {attempt["job_id"] for attempt in attempts} == {release["job_id"] for release in releases}
        assert {attempt["state"] for attempt in attempts} == {"completed"}
        measurements = [json.loads(attempt["measurements_json"]) for attempt in attempts]
        assert [attempt["batch_item_count"] for attempt in measurements] == [2, 2]


def test_runspec_persists_streaming_resource_pause_and_resumes_without_spin(
    tmp_path: Path, monkeypatch,
) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "note.txt").write_text("resource pause receipt", encoding="utf-8")
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        register_workflow(ledger, {
            "schema_version": 1, "name": "documents", "version": "1",
            "requirements": [{"kind": "text.extract"}],
        })
        register_provider(ledger, {
            "schema_version": 1, "provider_id": "native", "adapter": "builtin-text",
            "capabilities": [{"kind": "text.extract"}], "config": {},
            "resources": {"estimated_peak_item_bytes": 1024},
        })
        register_policy(ledger, {
            "name": "local", "version": "1",
            "tiers": [{"provider": "native", "kinds": ["text.extract"]}],
        })
        spec = {
            "schema_version": 1, "roots": [str(root)], "index_profile": "baseline",
            "workflows": [{"name": "documents", "version": "1", "policy": "local"}],
            "resource_profile": "interactive",
            "limits": {"max_files": 10, "max_input_bytes": 100000,
                       "max_pairwise_comparisons": 10, "max_media_items": 10},
            "failure_policy": "stop", "stop_before": "approval",
        }
        monkeypatch.setenv("PFI_TEST_AVAILABLE_MEMORY_BYTES", "1")
        paused = run_spec(ledger, spec, worker_id="pytest")
        assert paused["run"]["state"] == "running"
        workflow = next(step for step in paused["steps"] if step["name"] == "workflow:0:0")
        assert workflow["state"] == "partial"
        assert len(workflow["result"]["resource_pauses"]) == 1
        assert workflow["result"]["release_summaries"][0]["attempt_states"] == {
            "paused_resource": 1,
        }
        assert ledger.connection.execute("SELECT COUNT(*) FROM job_attempts").fetchone()[0] == 1

        monkeypatch.delenv("PFI_TEST_AVAILABLE_MEMORY_BYTES")
        resumed = run_spec(ledger, resume_run_id=paused["run"]["run_id"], worker_id="pytest")
        assert resumed["run"]["state"] == "complete"
        states = [row["state"] for row in ledger.connection.execute(
            "SELECT state FROM job_attempts ORDER BY attempt_number"
        ).fetchall()]
        assert states == ["paused_resource", "completed"]
        workflow = next(step for step in resumed["steps"] if step["name"] == "workflow:0:0")
        assert workflow["result"]["resource_pauses"] == []
        assert workflow["result"]["release_summaries"][0]["attempt_states"] == {
            "completed": 1,
            "paused_resource": 1,
        }
