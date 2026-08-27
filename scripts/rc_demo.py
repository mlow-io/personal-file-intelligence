#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from pfi.db import Ledger
from pfi.evidence import extract_text
from pfi.jobs import (
    create_evidence_job,
    import_external_results,
    register_policy,
    register_provider,
    run_job,
)
from pfi.knowledge import evidence_coverage, register_workflow
from pfi.maintenance import doctor
from pfi.pipeline import baseline_index
from pfi.plans import apply_proposal, create_approval, undo_transaction
from pfi.specs import compile_organization_spec, run_query_spec
from pfi.summaries import duplicate_summary, selection_summary


def _image(path: Path, *, quality: int) -> None:
    image = Image.new("RGB", (320, 200), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((25, 20, 280, 170), fill="navy")
    draw.ellipse((75, 45, 210, 180), fill="orange")
    image.save(path, quality=quality)


def run_demo(workspace: Path) -> dict[str, object]:
    root = workspace / "DemoRoot"
    state = workspace / "State"
    root.mkdir(parents=True)
    receipt = root / "camera-receipt.txt"
    receipt.write_text("Receipt for a camera from Example Store", encoding="utf-8")
    (root / "camera-receipt-copy.txt").write_bytes(receipt.read_bytes())
    (root / "notes.md").write_text("Unrelated project notes", encoding="utf-8")
    _image(root / "image-original.jpg", quality=96)
    _image(root / "image-recompressed.jpg", quality=60)
    oversized = workspace / "oversized.txt"
    oversized.write_bytes(b"x" * 4097)

    with Ledger(state / "ledger.sqlite3") as ledger:
        first_index = baseline_index(
            ledger, root, worker_id="rc-demo", max_media_items=10,
            max_pairwise_comparisons=100,
        )
        if first_index["run"]["state"] != "complete":
            raise RuntimeError(f"baseline failed: {first_index['run']['state']}")
        second_index = baseline_index(
            ledger, root, worker_id="rc-demo", max_media_items=10,
            max_pairwise_comparisons=100,
        )
        hash_step = next(step for step in second_index["steps"] if step["name"] == "hash")
        if hash_step["result"]["hashed_count"] != 0:
            raise RuntimeError("unchanged baseline unexpectedly rehashed content")

        register_workflow(ledger, {
            "schema_version": 1, "name": "receipt-demo", "version": "1",
            "requirements": [
                {"kind": "text.extract", "config": {"evidence_scope": "content"}},
                {"kind": "classification.document", "minimum_confidence": 0.8,
                 "config": {"evidence_scope": "content"}},
            ],
        })
        register_provider(ledger, {
            "schema_version": 1, "provider_id": "native", "adapter": "builtin-text",
            "capabilities": [{"kind": "text.extract"}], "config": {},
        })
        register_provider(ledger, {
            "schema_version": 1, "provider_id": "review", "adapter": "external-agent",
            "capabilities": [{"kind": "*"}], "config": {},
        })
        register_policy(ledger, {
            "name": "demo", "version": "1", "tiers": [
                {"provider": "native", "kinds": ["text.extract"]},
                {"provider": "review", "kinds": ["*"], "minimum_confidence": 0.8},
            ],
        })
        query = run_query_spec(ledger, {
            "schema_version": 1, "root": str(root),
            "include": [{"op": "path_glob", "pattern": "camera-receipt.txt"}], "exclude": [],
        })
        selection_id = query["selection"]["selection_id"]
        job = create_evidence_job(
            ledger, workflow="receipt-demo", policy="demo", selection_id=selection_id
        )
        waiting = run_job(
            ledger, job["job_id"], worker_id="rc-demo", resource_profile="interactive"
        )
        if waiting["state"] != "awaiting_external":
            raise RuntimeError(f"review boundary was not reached: {waiting['state']}")
        request = waiting["external_requests"][0]
        result_path = workspace / "review-results.jsonl"
        result_path.write_text(json.dumps({
            "schema_version": 1, "job_item_id": request["job_item_id"],
            "status": "completed", "model": "rc-demo-review", "version": "1",
            "confidence": 0.99, "payload": {"label": "receipt"},
        }) + "\n", encoding="utf-8")
        imported = import_external_results(ledger, result_path)
        if imported["imported_count"] != 1:
            raise RuntimeError(f"external result import failed: {imported['errors']}")
        coverage = evidence_coverage(
            ledger, workflow="receipt-demo", selection_id=selection_id
        )
        if not coverage["ready"]:
            raise RuntimeError("receipt evidence remained incomplete")

        reviewed = run_query_spec(ledger, {
            "schema_version": 1, "root": str(root),
            "include": [{
                "op": "evidence", "kind": "classification.document",
                "minimum_confidence": 0.8, "payload_equals": {"label": "receipt"},
            }],
            "exclude": [],
        })
        compiled = compile_organization_spec(ledger, {
            "schema_version": 1, "selection_id": reviewed["selection"]["selection_id"],
            "rules": [{
                "name": "reviewed receipts", "action": "move", "when": [],
                "destination_folder": "Finance/Receipts",
            }],
        })
        proposal = compiled["proposal"]
        approval = create_approval(
            ledger, proposal["proposal_id"], proposal["plan_hash"], actor="rc-demo",
            effects=["move"], max_items=1, max_bytes=receipt.stat().st_size,
        )
        transaction = apply_proposal(
            ledger, proposal["proposal_id"], approval["approval_id"], actor="rc-demo"
        )
        destination = root / "Finance" / "Receipts" / receipt.name
        if transaction["state"] != "completed" or not destination.exists():
            raise RuntimeError("reviewed move did not complete")
        undone = undo_transaction(
            ledger, transaction["transaction_id"], transaction["transaction_id"], actor="rc-demo"
        )
        if undone["state"] != "undone" or not receipt.exists() or destination.exists():
            raise RuntimeError("transaction undo did not restore the source")

        oversized_refusal = None
        try:
            extract_text(oversized, max_bytes=4096)
        except ValueError as exc:
            oversized_refusal = str(exc)
        if oversized_refusal is None:
            raise RuntimeError("oversized extraction was not refused")
        diagnostics = doctor(ledger)
        if not diagnostics["ok"]:
            raise RuntimeError(f"ledger diagnostics failed: {diagnostics['issues']}")

        return {
            "schema_version": 1,
            "workspace": str(workspace),
            "baseline_run_id": first_index["run"]["run_id"],
            "repeat_run_id": second_index["run"]["run_id"],
            "repeat_hashed_count": hash_step["result"]["hashed_count"],
            "enrichment_job_id": job["job_id"],
            "selection": selection_summary(ledger, selection_id, limit=10),
            "duplicates": duplicate_summary(ledger, root_id=first_index["run"]["root_ids"][0]),
            "proposal_id": proposal["proposal_id"],
            "transaction_id": transaction["transaction_id"],
            "transaction_state": undone["state"],
            "oversized_refusal": oversized_refusal,
            "doctor_ok": diagnostics["ok"],
        }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the PFI release-candidate demo on disposable data")
    parser.add_argument("--keep", action="store_true", help="Keep the generated workspace for inspection")
    args = parser.parse_args()
    workspace = Path(tempfile.mkdtemp(prefix="pfi-rc-demo-"))
    try:
        result = run_demo(workspace)
        result["workspace_retained"] = args.keep
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0
    finally:
        if not args.keep:
            shutil.rmtree(workspace, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
