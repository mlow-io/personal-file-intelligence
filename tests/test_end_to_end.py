from __future__ import annotations

import json
from pathlib import Path

from pfi.db import Ledger
from pfi.jobs import create_evidence_job, import_external_results, register_policy, register_provider, run_job
from pfi.knowledge import evidence_coverage, register_taxonomy, register_workflow
from pfi.plans import apply_proposal, create_approval, undo_transaction
from pfi.scanner import scan_root
from pfi.specs import compile_organization_spec, run_query_spec


def test_complete_agent_workflow_from_index_to_undo(tmp_path: Path) -> None:
    root = tmp_path / "Desktop"
    root.mkdir()
    source = root / "camera-receipt.txt"
    source.write_text("Receipt for a camera from Example Store", encoding="utf-8")
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        scan_root(ledger, root, hash_all=True)
        register_taxonomy(
            ledger, {"name": "documents", "version": "1", "definition": {"labels": ["receipt", "other"]}}
        )
        register_workflow(
            ledger,
            {"schema_version": 1, "name": "receipt-organization", "version": "1", "requirements": [
                {"kind": "text.extract"},
                {"kind": "classification.document", "minimum_confidence": 0.8},
            ]},
        )
        register_provider(
            ledger, {"schema_version": 1, "provider_id": "native", "adapter": "builtin-text", "capabilities": [{"kind": "text.extract"}], "config": {}}
        )
        register_provider(
            ledger, {"schema_version": 1, "provider_id": "review", "adapter": "external-agent", "capabilities": [{"kind": "*"}], "config": {}}
        )
        register_policy(
            ledger, {"name": "cheap-first", "version": "1", "tiers": [
                {"provider": "native", "kinds": ["text.extract"], "max_attempts": 2},
                {"provider": "review", "kinds": ["*"], "minimum_confidence": 0.8},
            ]},
        )

        initial_query = run_query_spec(ledger, {
            "schema_version": 1, "root": str(root),
            "include": [{"op": "extension_in", "values": ["txt"]}], "exclude": [],
        })
        selection_id = initial_query["selection"]["selection_id"]
        job = create_evidence_job(
            ledger, workflow="receipt-organization", policy="cheap-first", selection_id=selection_id
        )
        run = run_job(ledger, job["job_id"], worker_id="acceptance")
        assert run["state"] == "awaiting_external"
        request = run["external_requests"][0]
        result_path = tmp_path / "agent-results.jsonl"
        result_path.write_text(json.dumps({
            "schema_version": 1, "job_item_id": request["job_item_id"],
            "status": "completed", "model": "acceptance-agent", "version": "1",
            "confidence": 0.98, "payload": {"label": "receipt", "labels": ["finance"]},
        }) + "\n", encoding="utf-8")
        assert import_external_results(ledger, result_path)["jobs"][0]["state"] == "completed"
        assert evidence_coverage(
            ledger, workflow="receipt-organization", selection_id=selection_id
        )["ready"] is True

        reviewed = run_query_spec(ledger, {
            "schema_version": 1, "root": str(root),
            "include": [{"op": "evidence", "kind": "classification.document",
                         "minimum_confidence": 0.8, "payload_equals": {"label": "receipt"}}],
            "exclude": [],
        })
        compiled = compile_organization_spec(ledger, {
            "schema_version": 1, "selection_id": reviewed["selection"]["selection_id"],
            "rules": [{"name": "receipts", "action": "move", "when": [],
                       "destination_folder": "Finance/Receipts"}],
        })
        proposal = compiled["proposal"]
        approval = create_approval(
            ledger, proposal["proposal_id"], proposal["plan_hash"], actor="acceptance",
            effects=["move"], max_items=1, max_bytes=source.stat().st_size,
        )
        transaction = apply_proposal(
            ledger, proposal["proposal_id"], approval["approval_id"], actor="acceptance",
        )
        destination = root / "Finance" / "Receipts" / source.name
        assert transaction["state"] == "completed" and destination.exists()
        undone = undo_transaction(
            ledger, transaction["transaction_id"], transaction["transaction_id"], actor="acceptance"
        )
        assert undone["state"] == "undone" and source.exists() and not destination.exists()
