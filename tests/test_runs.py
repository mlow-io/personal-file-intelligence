from __future__ import annotations

from pathlib import Path

from pfi.db import Ledger
from pfi.jobs import register_policy, register_provider
from pfi.knowledge import register_workflow
from pfi.runs import run_spec


def test_runspec_composes_baseline_and_workflow_with_stable_handles(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "note.txt").write_text("bounded orchestration", encoding="utf-8")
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
            ("workflow:0:0", "job"),
        ]
        assert ledger.connection.execute("SELECT COUNT(*) FROM artifacts").fetchone()[0] == 1
        job_count = ledger.connection.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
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
