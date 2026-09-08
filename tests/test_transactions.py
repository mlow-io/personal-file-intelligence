from __future__ import annotations

from pathlib import Path

import pytest

from pfi.db import Ledger
from pfi.plans import (
    apply_proposal,
    create_approval,
    create_proposal,
    preflight,
    proposal_details,
    transaction_recovery,
    undo_transaction,
)
from pfi.scanner import scan_root
from pfi.search import create_selection


def _proposal(ledger: Ledger, root: Path, action: str, destination: str | None = None):
    scan = scan_root(ledger, root, hash_all=True)
    row = ledger.connection.execute("SELECT * FROM files WHERE status='active'").fetchone()
    selection = create_selection(
        ledger, file_ids=[row["file_id"]], query={"reason": action}, root_id=scan["root_id"]
    )
    operation = {"file_id": row["file_id"], "action": action, "reason": f"test {action}"}
    if destination:
        operation["destination_relative_path"] = destination
    proposal = create_proposal(
        ledger, {"selection_id": selection["selection_id"], "summary": action, "operations": [operation]}
    )
    return row, proposal


def test_copy_requires_capability_verifies_and_undoes_only_created_copy(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    source = root / "source.txt"
    source.write_text("verified copy", encoding="utf-8")
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        row, proposal = _proposal(ledger, root, "copy", "Copies/source.txt")
        with pytest.raises(ValueError):
            create_approval(
                ledger, proposal["proposal_id"], proposal["plan_hash"],
                actor="pytest", effects=["move"],
            )
        approval = create_approval(
            ledger, proposal["proposal_id"], proposal["plan_hash"],
            actor="pytest", effects=["copy"], max_items=1, max_bytes=row["byte_size"],
        )
        transaction = apply_proposal(
            ledger, proposal["proposal_id"], approval["approval_id"], actor="pytest",
        )
        assert transaction["state"] == "completed"
        assert source.exists()
        assert (root / "Copies" / "source.txt").read_text(encoding="utf-8") == "verified copy"
        assert ledger.connection.execute("SELECT COUNT(*) FROM files WHERE status='active'").fetchone()[0] == 2

        undone = undo_transaction(ledger, transaction["transaction_id"], transaction["transaction_id"], actor="pytest")
        assert undone["state"] == "undone"
        assert source.exists()
        assert not (root / "Copies" / "source.txt").exists()


def test_quarantine_is_engine_scoped_and_restorable(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    source = root / "unsafe.jpg"
    source.write_bytes(b"review fixture")
    quarantine = tmp_path / "private-quarantine"
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        _, proposal = _proposal(ledger, root, "quarantine")
        approval = create_approval(
            ledger, proposal["proposal_id"], proposal["plan_hash"],
            actor="pytest", effects=["quarantine"],
        )
        transaction = apply_proposal(
            ledger, proposal["proposal_id"], approval["approval_id"],
            actor="pytest", quarantine_dir=quarantine,
        )
        assert transaction["state"] == "completed"
        assert not source.exists()
        entry = ledger.connection.execute("SELECT * FROM quarantine_entries").fetchone()
        assert Path(entry["quarantine_path"]).exists()
        assert entry["state"] == "quarantined"
        assert transaction_recovery(ledger, transaction["transaction_id"])["operations"][0]["destination_exists"] is True

        undone = undo_transaction(ledger, transaction["transaction_id"], transaction["transaction_id"], actor="pytest")
        assert undone["state"] == "undone"
        assert source.read_bytes() == b"review fixture"
        restored = ledger.connection.execute("SELECT state FROM quarantine_entries").fetchone()
        assert restored["state"] == "restored"


def test_verified_raw_jpeg_unit_expands_a_partial_proposal(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "IMG_0001.ARW").write_bytes(b"raw")
    (root / "IMG_0001.JPG").write_bytes(b"jpeg")
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        scan = scan_root(ledger, root, hash_all=True)
        raw = ledger.connection.execute("SELECT * FROM files WHERE extension='.arw'").fetchone()
        selection = create_selection(ledger, file_ids=[raw["file_id"]], query={"reason": "raw"}, root_id=scan["root_id"])
        proposal = create_proposal(ledger, {
            "selection_id": selection["selection_id"], "summary": "move raw pair",
            "operations": [{"file_id": raw["file_id"], "action": "move", "destination_relative_path": "Photos/IMG_0001.ARW"}],
        })
        details = proposal_details(ledger, proposal["proposal_id"])
        assert proposal["operation_count"] == 2
        assert len(proposal["co_movement_expanded_file_ids"]) == 1
        assert {item["destination_relative_path"] for item in details["plan"]["operations"]} == {
            "Photos/IMG_0001.ARW", "Photos/IMG_0001.JPG"
        }
        assert preflight(ledger, proposal["proposal_id"])["ok"] is True


def test_unpaired_xmp_requires_review_before_proposal(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "IMG_0001.xmp").write_text("sidecar", encoding="utf-8")
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        scan = scan_root(ledger, root, hash_all=True)
        row = ledger.connection.execute("SELECT * FROM files").fetchone()
        selection = create_selection(ledger, file_ids=[row["file_id"]], query={"reason": "xmp"}, root_id=scan["root_id"])
        with pytest.raises(ValueError, match="co-movement review required"):
            create_proposal(ledger, {
                "selection_id": selection["selection_id"],
                "operations": [{"file_id": row["file_id"], "destination_relative_path": "Photos/IMG_0001.xmp"}],
            })


def test_jpeg_xmp_sidecar_expands_a_partial_proposal(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "IMG_0002.JPG").write_bytes(b"jpeg")
    (root / "IMG_0002.XMP").write_text("sidecar", encoding="utf-8")
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        scan = scan_root(ledger, root, hash_all=True)
        jpeg = ledger.connection.execute("SELECT * FROM files WHERE extension='.jpg'").fetchone()
        selection = create_selection(ledger, file_ids=[jpeg["file_id"]], query={"reason": "jpeg"}, root_id=scan["root_id"])
        proposal = create_proposal(ledger, {
            "selection_id": selection["selection_id"], "summary": "move jpeg sidecar",
            "operations": [{"file_id": jpeg["file_id"], "action": "move", "destination_relative_path": "Photos/IMG_0002.JPG"}],
        })
        assert proposal["operation_count"] == 2
        assert len(proposal["co_movement_expanded_file_ids"]) == 1


def test_live_preflight_refuses_new_attachment_directory(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "message.eml").write_text("message", encoding="utf-8")
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        _, proposal = _proposal(ledger, root, "move", "Mail/message.eml")
        (root / "message attachments").mkdir()
        report = preflight(ledger, proposal["proposal_id"])
        assert report["ok"] is False
        assert report["issues"][0]["kind"] == "coMovementReviewRequired"
