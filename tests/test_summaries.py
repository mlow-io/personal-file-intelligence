from __future__ import annotations

from pathlib import Path

from pfi.db import Ledger
from pfi.jobs import create_evidence_job, register_policy, register_provider, run_job
from pfi.knowledge import register_workflow
from pfi.scanner import scan_root
from pfi.search import create_selection
from pfi.summaries import duplicate_summary, evidence_summary, job_summary, selection_summary


def test_summary_pages_have_stable_cursors_and_byte_bounds(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    for index in range(7):
        (root / f"{index}.txt").write_text("same" if index < 3 else str(index), encoding="utf-8")
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        scan = scan_root(ledger, root, hash_all=True)
        rows = ledger.connection.execute("SELECT file_id FROM files ORDER BY relative_path").fetchall()
        selection = create_selection(
            ledger, file_ids=[row["file_id"] for row in rows],
            query={"reason": "summary"}, root_id=scan["root_id"],
        )
        first = selection_summary(ledger, selection["selection_id"], limit=3, max_bytes=4096)
        assert first["row_count"] == 3
        assert first["truncated"] is True
        assert first["byte_count"] <= 4096
        second = selection_summary(
            ledger, selection["selection_id"], cursor=first["next_cursor"], limit=3, max_bytes=4096
        )
        assert {item["file_id"] for item in first["items"]}.isdisjoint(
            {item["file_id"] for item in second["items"]}
        )
        duplicates = duplicate_summary(ledger, root_id=scan["root_id"], limit=1, max_bytes=4096)
        assert duplicates["group_count"] == 1
        assert duplicates["items"][0]["item_count"] == 3


def test_job_and_evidence_summaries_return_handles_not_payload_bodies(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    for index in range(4):
        (root / f"{index}.txt").write_text(f"item {index}", encoding="utf-8")
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        scan = scan_root(ledger, root, hash_all=True)
        register_workflow(ledger, {
            "schema_version": 1, "name": "text", "version": "1",
            "requirements": [{"kind": "text.extract"}],
        })
        missing = evidence_summary(
            ledger, "text", root_id=scan["root_id"], limit=2, max_bytes=4096
        )
        assert missing["need_count"] == 4
        assert missing["truncated"] is True
        assert missing["next_cursor"] is not None
        register_provider(ledger, {
            "schema_version": 1, "provider_id": "native", "adapter": "builtin-text",
            "capabilities": [{"kind": "text.extract"}], "config": {},
        })
        register_policy(ledger, {
            "name": "local", "version": "1",
            "tiers": [{"provider": "native", "kinds": ["text.extract"]}],
        })
        job = create_evidence_job(ledger, workflow="text", policy="local", root_id=scan["root_id"])
        run_job(ledger, job["job_id"], worker_id="pytest")
        summary = job_summary(ledger, job["job_id"], limit=2, max_bytes=4096)
        assert summary["state"] == "completed"
        assert summary["truncated"] is True
        assert all("payload" not in item for item in summary["items"])
