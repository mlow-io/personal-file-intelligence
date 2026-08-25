from __future__ import annotations

import json
from pathlib import Path

from pfi.db import Ledger
from pfi.evidence import enrich_text, import_artifacts, query_artifacts
from pfi.ml import run_sensitive_media_pipeline
from pfi.plans import apply_proposal, create_approval, create_proposal, preflight, undo_transaction
from pfi.scanner import exact_duplicate_groups, scan_root
from pfi.search import create_selection, search_files


def test_scan_hash_text_search_and_rename_identity(tmp_path: Path) -> None:
    root = tmp_path / "Desktop"
    root.mkdir()
    source = root / "receipt.txt"
    source.write_text("Receipt for camera equipment from Example Store", encoding="utf-8")
    ledger_path = tmp_path / "state" / "ledger.sqlite3"

    with Ledger(ledger_path) as ledger:
        first = scan_root(ledger, root, hash_all=True)
        assert first["discovered_count"] == 1
        row = ledger.connection.execute("SELECT * FROM files").fetchone()
        original_id = row["file_id"]
        assert row["content_sha256"]

        extraction = enrich_text(ledger, root_id=first["root_id"])
        assert extraction["completed_items"] == 1
        result = search_files(ledger, query="camera equipment", root_id=first["root_id"])
        assert [item["file_id"] for item in result["items"]] == [original_id]

        source.rename(root / "renamed-receipt.txt")
        scan_root(ledger, root)
        renamed = ledger.connection.execute("SELECT * FROM files WHERE status='active'").fetchone()
        assert renamed["file_id"] == original_id
        assert renamed["relative_path"] == "renamed-receipt.txt"


def test_external_evidence_is_versioned_and_search_visible(tmp_path: Path) -> None:
    root = tmp_path / "Desktop"
    root.mkdir()
    (root / "photo.jpg").write_bytes(b"not-a-real-jpeg")
    ledger_path = tmp_path / "state" / "ledger.sqlite3"

    with Ledger(ledger_path) as ledger:
        scan = scan_root(ledger, root, hash_all=True)
        file_id = ledger.connection.execute("SELECT file_id FROM files").fetchone()["file_id"]
        evidence_file = tmp_path / "evidence.jsonl"
        evidence_file.write_text(
            json.dumps(
                {
                    "file_id": file_id,
                    "kind": "classification.sensitive",
                    "provider": "test-agent",
                    "model": "fixture-model",
                    "version": "1",
                    "confidence": 0.97,
                    "payload": {"decision": "safe", "reason": "fixture"},
                }
            )
            + "\n",
            encoding="utf-8",
        )
        imported = import_artifacts(ledger, evidence_file)
        assert imported["imported_count"] == 1
        result = search_files(ledger, root_id=scan["root_id"])
        assert result["items"][0]["evidence"][0]["kind"] == "classification.sensitive"
        assert result["items"][0]["evidence"][0]["summary"] == "safe"
        queried = query_artifacts(
            ledger, kind="classification.sensitive", decision="safe", root_id=scan["root_id"]
        )
        assert [item["file_id"] for item in queried["items"]] == [file_id]


def test_duplicates_and_agent_review_escalation(tmp_path: Path) -> None:
    root = tmp_path / "Desktop"
    root.mkdir()
    (root / "one.jpg").write_bytes(b"same-image-bytes")
    (root / "two.jpg").write_bytes(b"same-image-bytes")
    config = tmp_path / "agent-review.toml"
    config.write_text(
        'name = "test"\nversion = 1\n[[tiers]]\nid = "agent-review"\nadapter = "agent-review"\n',
        encoding="utf-8",
    )

    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        scan = scan_root(ledger, root, hash_all=True)
        duplicate_report = exact_duplicate_groups(ledger, root_id=scan["root_id"])
        assert duplicate_report["group_count"] == 1
        assert duplicate_report["groups"][0]["item_count"] == 2

        file_ids = [row["file_id"] for row in ledger.connection.execute("SELECT file_id FROM files")]
        selection = create_selection(
            ledger, file_ids=file_ids, query={"reason": "safety review"}, root_id=scan["root_id"]
        )
        result = run_sensitive_media_pipeline(
            ledger, selection_id=selection["selection_id"], config_path=config
        )
        assert result["counts"] == {"safe": 0, "unsafe": 0, "ambiguous": 2}
        assert result["ambiguous_selection"]["count"] == 2


def test_proposal_requires_hash_and_is_undoable(tmp_path: Path) -> None:
    root = tmp_path / "Desktop"
    root.mkdir()
    (root / "invoice.txt").write_text("invoice", encoding="utf-8")
    ledger_path = tmp_path / "state" / "ledger.sqlite3"

    with Ledger(ledger_path) as ledger:
        scan = scan_root(ledger, root, hash_all=True)
        file_row = ledger.connection.execute("SELECT * FROM files").fetchone()
        selection = create_selection(
            ledger,
            file_ids=[file_row["file_id"]],
            query={"reason": "test"},
            root_id=scan["root_id"],
        )
        proposal = create_proposal(
            ledger,
            {
                "selection_id": selection["selection_id"],
                "summary": "Move invoice into Finance",
                "operations": [
                    {
                        "file_id": file_row["file_id"],
                        "destination_relative_path": "Finance/invoice.txt",
                        "reason": "invoice classification",
                    }
                ],
            },
        )
        assert preflight(ledger, proposal["proposal_id"])["ok"] is True
        approval = create_approval(
            ledger, proposal["proposal_id"], proposal["plan_hash"],
            actor="pytest", effects=["move"],
        )
        transaction = apply_proposal(
            ledger, proposal["proposal_id"], approval["approval_id"], actor="pytest",
        )
        assert transaction["state"] == "completed"
        assert (root / "Finance" / "invoice.txt").exists()
        assert not (root / "invoice.txt").exists()

        undone = undo_transaction(
            ledger,
            transaction["transaction_id"],
            transaction["transaction_id"],
            actor="pytest",
        )
        assert undone["state"] == "undone"
        assert (root / "invoice.txt").exists()
        assert not (root / "Finance" / "invoice.txt").exists()
