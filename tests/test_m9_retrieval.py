from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from pfi.db import Ledger, SCHEMA_VERSION
from pfi.eval_manifests import import_retrieval_manifest
from pfi.evaluation import register_model_release, run_evaluation
from pfi.jobs import create_evidence_job, register_policy, register_provider, run_job
from pfi.knowledge import register_workflow
from pfi.scanner import scan_root
from pfi.summaries import job_summary


def _manifest(root: Path) -> dict:
    return {
        "schema_version": 1,
        "name": "retrieval-fixture",
        "version": "1",
        "candidate_paths": ["receipt.txt", "tax.txt"],
        "queries": [
            {"text": "receipt", "relevant_paths": {"receipt.txt": 2}},
            {"text": "tax", "relevant_paths": {"tax.txt": 2}},
        ],
    }


def test_manifest_drives_canonical_vectors_and_persisted_retrieval_metrics(tmp_path: Path) -> None:
    root = tmp_path / "corpus"
    root.mkdir()
    (root / "receipt.txt").write_text("receipt for groceries", encoding="utf-8")
    (root / "tax.txt").write_text("tax return form", encoding="utf-8")
    provider = Path(__file__).parents[1] / "examples/providers/retrieval_embedding.py"
    with Ledger(tmp_path / "state/ledger.sqlite3") as ledger:
        assert SCHEMA_VERSION == 15
        scan = scan_root(ledger, root, hash_all=True)
        register_workflow(
            ledger,
            {
                "schema_version": 1,
                "name": "retrieval-fixture",
                "version": "1",
                "requirements": [
                    {"kind": "text.extract", "config": {"evidence_scope": "content"}},
                    {
                        "kind": "embedding.text",
                        "provider": "retrieval-fixture",
                        "config": {"input_evidence": ["text.extract"], "evidence_scope": "content"},
                    },
                ],
            },
        )
        register_provider(
            ledger,
            {
                "schema_version": 1,
                "provider_id": "native",
                "adapter": "builtin-text",
                "capabilities": [{"kind": "text.extract"}],
                "config": {},
            },
        )
        register_provider(
            ledger,
            {
                "schema_version": 1,
                "provider_id": "retrieval-fixture",
                "adapter": "command-json",
                "capabilities": [{"kind": "embedding.text"}],
                "config": {"command": [sys.executable, str(provider)]},
                "resources": {"estimated_model_bytes": 1, "estimated_peak_item_bytes": 1},
            },
        )
        register_policy(
            ledger,
            {
                "name": "retrieval-fixture",
                "version": "1",
                "tiers": [
                    {"provider": "native", "kinds": ["text.extract"]},
                    {"provider": "retrieval-fixture", "kinds": ["embedding.text"]},
                ],
            },
        )
        release = register_model_release(
            ledger,
            {
                "provider_id": "retrieval-fixture",
                "name": "retrieval-fixture",
                "version": "1",
                "model_id": "retrieval-fixture",
                "revision": "1",
                "config": {"dimensions": 6, "normalization": "l2"},
            },
        )
        job = create_evidence_job(
            ledger,
            workflow="retrieval-fixture",
            policy="retrieval-fixture",
            root_id=scan["root_id"],
        )
        completed = run_job(
            ledger, job["job_id"], worker_id="pytest", resource_profile="interactive"
        )
        assert completed["state"] == "completed"
        assert ledger.connection.execute("SELECT COUNT(*) FROM vector_artifacts").fetchone()[0] == 2
        repeat = create_evidence_job(
            ledger,
            workflow="retrieval-fixture",
            policy="retrieval-fixture",
            root_id=scan["root_id"],
        )
        assert repeat["state"] == "completed"
        assert repeat["item_count"] == 0
        bounded = job_summary(ledger, job["job_id"], limit=1, max_bytes=4096)
        assert bounded["truncated"] is True
        assert bounded["next_cursor"]

        eval_set = import_retrieval_manifest(ledger, _manifest(root), root=str(root))
        result = run_evaluation(
            ledger,
            eval_set["eval_set_id"],
            release["release_id"],
            resource_profile="interactive",
        )
        assert result["state"] == "completed"
        assert result["metrics"]["recall_at_k"]["1"] == 1.0
        assert result["metrics"]["mean_reciprocal_rank"] == 1.0
        rows = ledger.connection.execute(
            "SELECT measurements_json FROM eval_results ORDER BY eval_item_id"
        ).fetchall()
        measurements = [json.loads(row["measurements_json"]) for row in rows]
        assert all(item["retrieval_scan"]["candidate_count"] == 2 for item in measurements)
        assert all(item["retrieval_scan"]["vector_bytes_read"] == 48 for item in measurements)
        request = json.loads(
            ledger.connection.execute("SELECT request_json FROM eval_runs").fetchone()["request_json"]
        )
        assert request["resource_profile"] == "interactive"


def test_private_manifest_rejects_absolute_and_unhashed_paths(tmp_path: Path) -> None:
    root = tmp_path / "corpus"
    root.mkdir()
    (root / "note.txt").write_text("note", encoding="utf-8")
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        scan_root(ledger, root, hash_all=False)
        with pytest.raises(ValueError, match="root-relative"):
            import_retrieval_manifest(
                ledger,
                {
                    "schema_version": 1,
                    "name": "bad",
                    "version": "1",
                    "candidate_paths": [str(root / "note.txt")],
                    "queries": [{"text": "note", "relevant_paths": {"note.txt": 1}}],
                },
                root=str(root),
            )
        with pytest.raises(ValueError, match="SHA-256 pinned"):
            import_retrieval_manifest(
                ledger,
                {
                    "schema_version": 1,
                    "name": "unhashed",
                    "version": "1",
                    "candidate_paths": ["note.txt"],
                    "queries": [{"text": "note", "relevant_paths": {"note.txt": 1}}],
                },
                root=str(root),
            )
