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
from pfi.vectors import rank_vector, vector_search


FIXTURE_PROVIDER = Path(__file__).parents[1] / "examples" / "providers" / "segment_embedding.py"


def _setup(ledger: Ledger, root: Path, *, max_total_segments: int = 8) -> tuple[str, dict]:
    scan = scan_root(ledger, root, hash_all=True)
    register_workflow(
        ledger,
        {
            "schema_version": 1,
            "name": "segment-fixture",
            "version": "1",
            "requirements": [
                {"kind": "text.extract", "config": {"evidence_scope": "content"}},
                {
                    "kind": "embedding.text.segment",
                    "provider": "segment-fixture",
                    "config": {
                        "evidence_scope": "content", "input_evidence": ["text.extract"],
                        "segmenter": {
                            "version": "1", "source_kinds": ["text.extract", "document.ocr"],
                            "max_tokens": 384, "max_segments_per_file": 4,
                            "max_total_segments": max_total_segments,
                        },
                    },
                },
            ],
        },
    )
    register_provider(
        ledger,
        {
            "schema_version": 1, "provider_id": "native", "adapter": "builtin-text",
            "capabilities": [{"kind": "text.extract"}], "config": {},
        },
    )
    provider = register_provider(
        ledger,
        {
            "schema_version": 1, "provider_id": "segment-fixture", "adapter": "command-json",
            "capabilities": [{"kind": "embedding.text.segment"}],
            "config": {"command": [sys.executable, str(FIXTURE_PROVIDER)]},
            "resources": {"estimated_model_bytes": 1, "estimated_peak_item_bytes": 1},
        },
    )
    register_policy(
        ledger,
        {
            "name": "segment-fixture", "version": "1",
            "tiers": [
                {"provider": "native", "kinds": ["text.extract"]},
                {"provider": "segment-fixture", "kinds": ["embedding.text.segment"]},
            ],
        },
    )
    release = register_model_release(
        ledger,
        {
            "provider_id": "segment-fixture", "name": "segment-fixture", "version": "1",
            "model_id": "fixture-segment-embedding", "revision": "1",
            "config": {"dimensions": 2, "normalization": "l2"},
        },
    )
    return scan["root_id"], release


def test_segment_vectors_are_immutable_source_bound_and_ranked_without_text(tmp_path: Path) -> None:
    root = tmp_path / "documents"
    root.mkdir()
    (root / "receipt.txt").write_text("receipt for groceries\nreference material\n", encoding="utf-8")
    (root / "tax.txt").write_text("tax return\nreference material\n", encoding="utf-8")
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        assert SCHEMA_VERSION >= 22
        root_id, release = _setup(ledger, root)
        job = create_evidence_job(ledger, workflow="segment-fixture", policy="segment-fixture", root_id=root_id)
        assert run_job(ledger, job["job_id"], worker_id="pytest", resource_profile="interactive")["state"] == "completed"
        assert ledger.connection.execute("SELECT COUNT(*) FROM segment_vector_artifacts").fetchone()[0] == 4
        artifact = ledger.connection.execute(
            "SELECT payload_json FROM artifacts WHERE kind='embedding.text.segment' ORDER BY artifact_id LIMIT 1"
        ).fetchone()
        payload = json.loads(artifact["payload_json"])
        assert payload["segment_count"] == 2
        assert "text" not in payload and "segments" not in payload
        provenance_roles = {
            row["role"] for row in ledger.connection.execute(
                "SELECT role FROM artifact_inputs WHERE artifact_id IN (SELECT artifact_id FROM artifacts WHERE kind='embedding.text.segment')"
            )
        }
        assert {"source:file", "evidence:text.extract"} <= provenance_roles
        ranked = vector_search(
            ledger, query="receipt", release_value=release["release_id"],
            kind="embedding.text.segment", root_id=root_id, save_selection=True,
        )
        assert [item["relative_path"] for item in ranked["items"]] == ["receipt.txt", "tax.txt"]
        assert ranked["items"][0]["segment"]["ordinal"] == 0
        assert "text" not in ranked["items"][0]["segment"]
        assert ranked["selection"]["count"] == 2
        evaluation = import_retrieval_manifest(
            ledger,
            {
                "schema_version": 1, "name": "segment-eval", "version": "1",
                "evidence_kind": "embedding.text.segment",
                "candidate_paths": ["receipt.txt", "tax.txt"],
                "queries": [{"text": "receipt", "relevant_paths": {"receipt.txt": 2}}],
            },
            root=str(root),
        )
        evaluated = run_evaluation(ledger, evaluation["eval_set_id"], release["release_id"])
        assert evaluated["state"] == "completed"
        assert evaluated["metrics"]["recall_at_k"]["1"] == 1.0
        with pytest.raises(Exception, match="immutable"):
            ledger.connection.execute("UPDATE segment_vector_artifacts SET ordinal=9")


def test_segment_job_refuses_over_total_cap_without_partial_segment_rows(tmp_path: Path) -> None:
    root = tmp_path / "documents"
    root.mkdir()
    (root / "receipt.txt").write_text("receipt one\nreceipt two\n", encoding="utf-8")
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        root_id, _ = _setup(ledger, root, max_total_segments=1)
        job = create_evidence_job(ledger, workflow="segment-fixture", policy="segment-fixture", root_id=root_id)
        result = run_job(ledger, job["job_id"], worker_id="pytest", resource_profile="interactive")
        assert result["state"] == "partially_completed"
        assert ledger.connection.execute("SELECT COUNT(*) FROM segment_vector_artifacts").fetchone()[0] == 0


def test_segment_job_creation_refuses_an_unbounded_persisted_vector_cap(tmp_path: Path) -> None:
    root = tmp_path / "documents"
    root.mkdir()
    (root / "receipt.txt").write_text("receipt one\n", encoding="utf-8")
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        root_id, _ = _setup(ledger, root, max_total_segments=1_001)
        with pytest.raises(ValueError, match="max_total_segments must be within 1..1000"):
            create_evidence_job(ledger, workflow="segment-fixture", policy="segment-fixture", root_id=root_id)


def test_segment_content_reuse_rematerializes_occurrence_provenance(tmp_path: Path) -> None:
    root = tmp_path / "documents"
    root.mkdir()
    content = "receipt for groceries\nreference material\n"
    (root / "receipt-a.txt").write_text(content, encoding="utf-8")
    (root / "receipt-b.txt").write_text(content, encoding="utf-8")
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        root_id, _ = _setup(ledger, root)
        job = create_evidence_job(ledger, workflow="segment-fixture", policy="segment-fixture", root_id=root_id)
        assert run_job(ledger, job["job_id"], worker_id="pytest")["state"] == "completed"
        assert ledger.connection.execute(
            "SELECT COUNT(*) FROM artifacts WHERE kind='embedding.text.segment'"
        ).fetchone()[0] == 2
        assert ledger.connection.execute("SELECT COUNT(*) FROM segment_vector_artifacts").fetchone()[0] == 4
        rows = ledger.connection.execute(
            """
            SELECT COUNT(DISTINCT ai.input_file_id) AS count
            FROM artifact_inputs ai JOIN artifacts a ON a.artifact_id=ai.artifact_id
            WHERE a.kind='embedding.text.segment' AND ai.role='source:file'
            """
        ).fetchone()
        assert rows["count"] == 2


def test_segment_content_reuse_refuses_a_job_cap_without_crashing_the_job(tmp_path: Path) -> None:
    root = tmp_path / "documents"
    root.mkdir()
    content = "receipt for groceries\nreference material\n"
    (root / "receipt-a.txt").write_text(content, encoding="utf-8")
    (root / "receipt-b.txt").write_text(content, encoding="utf-8")
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        root_id, _ = _setup(ledger, root, max_total_segments=2)
        job = create_evidence_job(ledger, workflow="segment-fixture", policy="segment-fixture", root_id=root_id)
        result = run_job(ledger, job["job_id"], worker_id="pytest")
        assert result["state"] == "partially_completed"
        assert ledger.connection.execute("SELECT COUNT(*) FROM segment_vector_artifacts").fetchone()[0] == 2
        failed = ledger.connection.execute(
            "SELECT last_error FROM job_items WHERE job_id=? AND kind='embedding.text.segment' AND state='failed'",
            (job["job_id"],),
        ).fetchone()
        assert failed is not None
        assert "above explicit limit 2" in failed["last_error"]


def test_segment_ranking_collapses_to_the_best_chunk_per_file(tmp_path: Path) -> None:
    root = tmp_path / "documents"
    root.mkdir()
    (root / "receipt.txt").write_text("reference material\nreceipt for groceries\n", encoding="utf-8")
    (root / "tax.txt").write_text("tax return\nreference material\n", encoding="utf-8")
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        root_id, release = _setup(ledger, root)
        job = create_evidence_job(ledger, workflow="segment-fixture", policy="segment-fixture", root_id=root_id)
        assert run_job(ledger, job["job_id"], worker_id="pytest")["state"] == "completed"
        ranked = rank_vector(
            ledger, query_vector=[1.0, 0.0], release=ledger.connection.execute(
                "SELECT * FROM model_releases WHERE release_id=?", (release["release_id"],)
            ).fetchone(), kind="embedding.text.segment", root_id=root_id, limit=1,
        )
        assert ranked["items"][0]["relative_path"] == "receipt.txt"
        assert ranked["items"][0]["segment"]["ordinal"] == 1
        assert ranked["scan_metrics"]["strategy"] == "bounded-linear-segment-top-k"
