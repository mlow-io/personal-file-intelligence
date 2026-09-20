"""Files that only now satisfy a stored QuerySpec must invalidate its snapshots.

``impact_report`` historically anchored staleness exclusively to previously
persisted state, so a file that was absent when a reproducible selection (or
saved rule) ran never flagged it.  These tests pin the newly-eligible path.
"""

from __future__ import annotations

from pathlib import Path

from pfi.clusters import run_cluster
from pfi.db import Ledger
from pfi.invalidation import impact_report, recompute_impact
from pfi.scanner import scan_root
from pfi.specs import run_query_spec, save_rule, shadow_rule


def _limits() -> dict[str, int]:
    return {"max_items": 20, "max_vector_bytes": 4096, "max_neighbors": 4,
            "max_comparisons": 100, "max_runtime_seconds": 10,
            "max_candidate_configurations": 3}


def _states(report: dict) -> dict[tuple[str, str], dict]:
    return {(item["subject"]["kind"], item["subject"]["handle"]): item for item in report["items"]}


def test_new_file_satisfying_query_spec_flags_selection_and_dependents_stale(tmp_path: Path) -> None:
    root = tmp_path / "source"
    root.mkdir()
    (root / "one.txt").write_text("one", encoding="utf-8")
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        scan_root(ledger, root, hash_all=True)
        spec = {"schema_version": 1, "root": str(root),
                "include": [{"op": "extension_in", "values": [".txt"]}]}
        selection = run_query_spec(ledger, spec)["selection"]
        assert selection["count"] == 1
        cluster = run_cluster(ledger, {"schema_version": 1,
                                       "selection_id": selection["selection_id"],
                                       "algorithm": "exact_components",
                                       "signals": [{"kind": "exact-content"}],
                                       "limits": _limits()})
        rule = save_rule(ledger, {"name": "text-eligibility", "version": "1", "query_spec": spec,
                                  "organization_spec": {"schema_version": 1, "rules": [
                                      {"when": [], "action": "move", "destination_folder": "Reviewed"}
                                  ]}})
        shadow_rule(ledger, "text-eligibility@1")

        (root / "three.txt").write_text("three", encoding="utf-8")
        scan_root(ledger, root, hash_all=True)
        three_file_id = ledger.connection.execute(
            "SELECT file_id FROM files WHERE relative_path='three.txt' AND status='active'"
        ).fetchone()["file_id"]

        report = impact_report(ledger, file_ids=[three_file_id])
        states = _states(report)

        selection_item = states[("selection", selection["selection_id"])]
        assert selection_item["state"] == "stale"
        assert selection_item["recompute"] == "refresh-selection"
        assert f"source file {three_file_id} now satisfies this QuerySpec" in selection_item["reason"]

        # Cluster runs inherit through their pinned selection, with no parallel logic.
        cluster_item = states[("cluster-run", cluster["cluster_run_id"])]
        assert cluster_item["state"] == "stale"
        assert cluster_item["recompute"] == "rerun-cluster"

        rule_item = states[("rule", rule["rule_id"])]
        assert rule_item["state"] == "stale"
        assert rule_item["recompute"] == "rerun-workflow"

        refreshed = recompute_impact(ledger, kind="selection",
                                     handle=selection["selection_id"])["result"]
        assert refreshed["count"] == 2


def test_extension_change_to_matching_type_flags_selection_stale(tmp_path: Path) -> None:
    root = tmp_path / "renames"
    root.mkdir()
    (root / "keep.txt").write_text("keep", encoding="utf-8")
    (root / "notes.md").write_text("notes", encoding="utf-8")
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        scan_root(ledger, root, hash_all=True)
        spec = {"schema_version": 1, "root": str(root),
                "include": [{"op": "extension_in", "values": [".txt"]}]}
        selection = run_query_spec(ledger, spec)["selection"]
        assert selection["count"] == 1

        (root / "notes.md").rename(root / "notes.txt")
        scan_root(ledger, root, hash_all=True)
        notes_file_id = ledger.connection.execute(
            "SELECT file_id FROM files WHERE relative_path='notes.txt' AND status='active'"
        ).fetchone()["file_id"]

        report = impact_report(ledger, file_ids=[notes_file_id])
        states = _states(report)
        selection_item = states[("selection", selection["selection_id"])]
        assert selection_item["state"] == "stale"
        assert selection_item["recompute"] == "refresh-selection"
        assert f"source file {notes_file_id} now satisfies this QuerySpec" in selection_item["reason"]

        refreshed = recompute_impact(ledger, kind="selection",
                                     handle=selection["selection_id"])["result"]
        assert refreshed["count"] == 2
