from __future__ import annotations

import json
from pathlib import Path

from pfi.db import Ledger
from pfi.jobs import (
    create_evidence_job,
    import_external_results,
    job_details,
    recover_expired_leases,
    register_policy,
    register_provider,
    run_job,
)
from pfi.knowledge import evidence_coverage, register_workflow
from pfi.scanner import scan_root
from pfi.search import create_selection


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
