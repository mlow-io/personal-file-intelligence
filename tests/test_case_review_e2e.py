"""Disposable end-to-end Case/review acceptance with no filesystem authority."""

from __future__ import annotations

import hashlib
from pathlib import Path

from pfi.cases import case_summary, create_case, link_case_object, set_case_status
from pfi.clusters import run_cluster
from pfi.db import Ledger
from pfi.inspections import append_inspection_attempt
from pfi.outcomes import case_outcomes, record_case_outcome
from pfi.reviews import create_review_item, decide_review_item, review_inbox
from pfi.scanner import scan_root
from pfi.search import create_selection


def _digest_tree(root: Path) -> dict[str, str]:
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*")) if path.is_file()
    }


def test_disposable_case_review_path_is_resumable_and_has_no_mutation_authority(tmp_path: Path) -> None:
    root = tmp_path / "case-source"
    root.mkdir()
    (root / "receipt-a.txt").write_text("same receipt", encoding="utf-8")
    (root / "receipt-b.txt").write_text("same receipt", encoding="utf-8")
    (root / "uncertain.txt").write_text("unrelated note", encoding="utf-8")
    before = _digest_tree(root)
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        case = create_case(ledger, {
            "schema_version": 1, "objective": "Review one duplicate group without changing files.",
            "operating_mode": "read_only", "constraints": {"max_roots": 1, "stop_before": "selection"},
            "roots": [str(root)], "actor": "owner-fixture",
        })
        scan = scan_root(ledger, root, hash_all=True)
        link_case_object(ledger, case["case_id"], link_type="root", target_id=scan["root_id"])
        rows = ledger.connection.execute(
            "SELECT * FROM files WHERE root_id=? AND status='active' ORDER BY relative_path", (scan["root_id"],)
        ).fetchall()
        selection = create_selection(
            ledger, file_ids=[row["file_id"] for row in rows], query={"reason": "disposable case review"},
            root_id=scan["root_id"],
        )
        link_case_object(ledger, case["case_id"], link_type="selection", target_id=selection["selection_id"])
        cluster = run_cluster(ledger, {
            "schema_version": 1, "selection_id": selection["selection_id"], "algorithm": "exact_components",
            "signals": [{"kind": "exact-content"}],
            "limits": {"max_items": 20, "max_vector_bytes": 4096, "max_neighbors": 4,
                       "max_comparisons": 100, "max_runtime_seconds": 10,
                       "max_candidate_configurations": 3},
        })
        link_case_object(ledger, case["case_id"], link_type="cluster-run", target_id=cluster["cluster_run_id"])
        subject = rows[0]
        inspection = append_inspection_attempt(ledger, {
            "schema_version": 1, "case_id": case["case_id"],
            "subject": {"kind": "file", "handle": subject["file_id"]},
            "reason": "Confirm the duplicate exemplar before the review decision.",
            "actor": "agent:fixture", "tool": "fixture-inspector", "tool_version": "1",
            "model": "deterministic", "model_version": "1", "scope": {"ranges": []},
            "findings": [{"kind": "duplicate", "summary": "Exact content match retained in cluster."}],
            "source_identity_recheck": {
                "status": "matched",
                "expected": {"content_sha256": subject["content_sha256"], "byte_size": subject["byte_size"]},
                "observed": {"content_sha256": subject["content_sha256"], "byte_size": subject["byte_size"]},
            },
        })
        review = create_review_item(ledger, case["case_id"], {
            "schema_version": 1, "review_kind": "cluster-decision",
            "subject": {"kind": "cluster-run", "handle": cluster["cluster_run_id"]},
            "reason": "The exact duplicate group needs an owner decision on retention.",
            "requested_action": "decide-cluster", "priority": "normal",
            "evidence": {"summary": "Inspection confirmed a stable exact duplicate.",
                         "handles": [{"kind": "inspection", "handle": inspection["inspection_attempt_id"]}]},
            "actor": "agent:fixture",
        })
        decision = decide_review_item(ledger, review["review_item_id"], {
            "schema_version": 1, "disposition": "resolved", "actor": "owner-fixture",
            "rationale": "Keep both copies pending a later explicit organization plan.",
            "outcome": {"summary": "No proposal, approval, or transaction was requested."},
        })
        set_case_status(ledger, case["case_id"], "completed", reason="review-only fixture complete")
        receipt = record_case_outcome(ledger, case["case_id"], {
            "schema_version": 1, "goal_status": "met",
            "summary": "The duplicate was reviewed and source files were left unchanged.",
            "actor": "agent:fixture",
            "work": [{"state": "completed", "subject": {"kind": "review-item", "handle": review["review_item_id"]}}],
            "source_changes": [{"state": "unchanged", "subject": {"kind": "root", "handle": scan["root_id"]}}],
            "impacts": [{"state": "current", "subject": {"kind": "cluster-run", "handle": cluster["cluster_run_id"]},
                         "reason": "No source or evidence identity changed.", "recompute": "none"}],
            "resource_savings": {"summary": "Reused the one immutable selection for review.", "reused_item_count": 3},
        })

        assert review_inbox(ledger, case["case_id"], include_terminal=True)["items"][0]["status"] == "resolved"
        assert case_outcomes(ledger, case["case_id"])["items"][0]["case_outcome_id"] == receipt["case_outcome_id"]
        assert case_summary(ledger, case["case_id"])["status"] == "completed"
        for table in ("proposals", "capability_approvals", "transactions", "operations"):
            assert ledger.connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
    assert _digest_tree(root) == before
