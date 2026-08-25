from __future__ import annotations

import json
from pathlib import Path

from pfi.db import Ledger
from pfi.jobs import (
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
            {"name": "text-only", "version": "1", "requirements": [{"kind": "text.extract"}]},
        )
        register_provider(
            ledger,
            {"provider_id": "native", "adapter": "builtin-text", "capabilities": [{"kind": "text.extract"}]},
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


def test_external_agent_result_and_expired_lease_recovery(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "photo.jpg").write_bytes(b"fixture")
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        _, selection_id = _fixture(ledger, root)
        register_workflow(
            ledger,
            {"name": "classify", "version": "1", "requirements": [{"kind": "classification.document", "minimum_confidence": 0.8}]},
        )
        register_provider(
            ledger,
            {"provider_id": "review", "adapter": "external-agent", "capabilities": [{"kind": "*"}]},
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
                "job_item_id": request["job_item_id"],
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
            {"name": "command-classify", "version": "1", "requirements": [
                {"kind": "classification.document", "minimum_confidence": 0.8}
            ]},
        )
        register_provider(
            ledger,
            {"provider_id": "keyword", "adapter": "command-json",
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
                "name": "chained", "version": "1",
                "requirements": [
                    {"kind": "text.extract"},
                    {"kind": "embedding.text", "config": {"input_evidence": ["text.extract"]}},
                ],
            },
        )
        register_provider(
            ledger,
            {"provider_id": "native", "adapter": "builtin-text", "capabilities": [{"kind": "text.extract"}]},
        )
        register_provider(
            ledger,
            {
                "provider_id": "embedding", "adapter": "command-json",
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
        assert ledger.connection.execute("SELECT COUNT(*) FROM artifact_inputs").fetchone()[0] == 1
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
                "provider_id": "consensus", "adapter": "builtin-sensitive-consensus",
                "capabilities": [{"kind": "classification.sensitive"}],
            },
        )
        base = {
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
