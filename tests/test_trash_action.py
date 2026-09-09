from __future__ import annotations

import pytest
from pathlib import Path

from pfi.db import Ledger
from pfi.plans import apply_proposal, create_approval, create_proposal, preflight, undo_transaction
from pfi.scanner import scan_root
from pfi.search import create_selection


def test_trash_action_requires_trash_effect_and_undo_restores(tmp_path: Path) -> None:
    root = tmp_path / "root"
    trash_dir = tmp_path / "custom_trash"
    root.mkdir()
    trash_dir.mkdir()

    victim = root / "victim.txt"
    victim.write_text("content to be trashed", encoding="utf-8")

    ledger_path = tmp_path / "ledger.sqlite3"
    with Ledger(ledger_path) as ledger:
        scan_root(ledger, root, hash_all=True)

        row = ledger.connection.execute(
            "SELECT * FROM files WHERE relative_path='victim.txt'"
        ).fetchone()
        file_id = row["file_id"]
        orig_sha256 = row["content_sha256"]

        selection = create_selection(ledger, file_ids=[file_id], query={"test": "trash"}, root_id=None)

        proposal_spec = {
            "selection_id": selection["selection_id"],
            "operations": [
                {
                    "file_id": file_id,
                    "action": "trash",
                }
            ],
        }

        prop = create_proposal(ledger, proposal_spec)

        # Preflight must succeed
        report = preflight(ledger, prop["proposal_id"], trash_dir=trash_dir)
        assert report["ok"] is True

        # Approval without 'trash' effect MUST fail
        with pytest.raises(ValueError, match="approval effects must cover"):
            create_approval(
                ledger,
                prop["proposal_id"],
                prop["plan_hash"],
                actor="human",
                effects=["move", "copy"],
            )

        # Approval with 'trash' succeeds
        approval = create_approval(
            ledger,
            prop["proposal_id"],
            prop["plan_hash"],
            actor="human",
            effects=["trash"],
        )

        # Apply proposal
        applied = apply_proposal(
            ledger,
            prop["proposal_id"],
            approval["approval_id"],
            trash_dir=trash_dir,
        )
        assert applied["state"] == "completed"

        # File should be removed from original root
        assert not victim.exists()

        # File in DB should be 'trashed' and removed from search_fts
        f_row = ledger.connection.execute("SELECT * FROM files WHERE file_id=?", (file_id,)).fetchone()
        assert f_row["status"] == "trashed"
        fts_count = ledger.connection.execute("SELECT COUNT(*) as c FROM search_fts WHERE file_id=?", (file_id,)).fetchone()["c"]
        assert fts_count == 0

        # Now test UNDO
        tx_id = applied["transaction_id"]
        undo_res = undo_transaction(ledger, tx_id, approval=tx_id)
        assert undo_res["state"] == "undone"

        # Original file must be restored with identical bytes
        assert victim.exists()
        assert victim.read_text(encoding="utf-8") == "content to be trashed"

        # DB status active and FTS restored
        f_row_restored = ledger.connection.execute("SELECT * FROM files WHERE file_id=?", (file_id,)).fetchone()
        assert f_row_restored["status"] == "active"
        fts_restored = ledger.connection.execute("SELECT COUNT(*) as c FROM search_fts WHERE file_id=?", (file_id,)).fetchone()["c"]
        assert fts_restored > 0
