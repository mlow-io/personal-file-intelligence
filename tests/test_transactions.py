from __future__ import annotations

from pathlib import Path

import pytest

from pfi.db import Ledger
from pfi.plans import (
    apply_proposal,
    create_approval,
    create_proposal,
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
