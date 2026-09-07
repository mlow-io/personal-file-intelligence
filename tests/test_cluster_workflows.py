"""Black-box M6 acceptance coverage for the safe agent clustering workflow.

These tests deliberately use only ``bin/pfi`` subprocesses for workflow
actions.  They create a tiny disposable root and state directory, so they do
not require a model, download, default ledger, or personal file.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any


REPOSITORY = Path(__file__).resolve().parents[1]
PFI = REPOSITORY / "bin" / "pfi"


def _write_json(path: Path, value: dict[str, Any]) -> Path:
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


def _pfi(state_dir: Path, *args: str, check: bool = True) -> dict[str, Any] | subprocess.CompletedProcess[str]:
    completed = subprocess.run(
        [str(PFI), "--state-dir", str(state_dir), *args],
        cwd=REPOSITORY,
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )
    if not check:
        return completed
    assert completed.returncode == 0, completed.stderr
    return json.loads(completed.stdout)


def _assert_refusal(result: subprocess.CompletedProcess[str], *phrases: str) -> None:
    assert result.returncode == 2
    assert "Traceback" not in result.stderr
    payload = json.loads(result.stderr)
    assert payload["ok"] is False
    assert all(phrase.lower() in payload["error"].lower() for phrase in phrases)


def _limits(**overrides: int) -> dict[str, int]:
    result = {
        "max_items": 8,
        "max_vector_bytes": 4096,
        "max_neighbors": 4,
        "max_comparisons": 24,
        "max_runtime_seconds": 10,
        "max_candidate_configurations": 3,
    }
    result.update(overrides)
    return result


def _bootstrap_disposable_catalog(tmp_path: Path) -> tuple[Path, Path, dict[str, Any]]:
    root = tmp_path / "source"
    root.mkdir()
    # One exact pair plus two ungrouped files exercises group and noise paths.
    (root / "receipt-copy-a.txt").write_text("same receipt bytes\n", encoding="utf-8")
    (root / "receipt-copy-b.txt").write_text("same receipt bytes\n", encoding="utf-8")
    (root / "notes.txt").write_text("independent notes\n", encoding="utf-8")
    (root / "todo.txt").write_text("independent todo\n", encoding="utf-8")
    state = tmp_path / "state"
    _pfi(state, "index", str(root))
    query = _write_json(
        tmp_path / "all-files.query.json",
        {"schema_version": 1, "root": str(root), "include": [], "exclude": [], "limit": 8},
    )
    selected = _pfi(state, "query-run", str(query))
    assert selected["count"] == 4
    assert selected["selection"]["count"] == 4
    return root, state, selected


def _exact_spec(selection_id: str, **overrides: Any) -> dict[str, Any]:
    spec: dict[str, Any] = {
        "schema_version": 1,
        "selection_id": selection_id,
        "objective": "Owner delegated duplicate-review grouping at a practical middle granularity.",
        "algorithm": "exact_components",
        "signals": [{"kind": "exact-content"}],
        "outlier_policy": "noise",
        "limits": _limits(),
    }
    spec.update(overrides)
    return spec


def test_delegated_cluster_workflow_stays_read_only_and_reuses(tmp_path: Path) -> None:
    root, state, selected = _bootstrap_disposable_catalog(tmp_path)
    source_before = {path.relative_to(root): path.read_bytes() for path in root.iterdir()}
    selection_id = selected["selection"]["selection_id"]
    broad = _exact_spec(selection_id, seed=1)
    balanced = _exact_spec(selection_id, seed=2)
    fine = _exact_spec(selection_id, seed=3, outlier_policy="singleton")
    comparison = _write_json(tmp_path / "delegated-comparison.json", {"candidates": [broad, balanced, fine]})

    compared = _pfi(state, "cluster-compare", str(comparison))
    assert compared["candidate_count"] == 3
    assert compared["selection_id"] == selection_id
    assert all(row["objective"] == broad["objective"] for row in compared["candidates"])

    spec_path = _write_json(tmp_path / "balanced.cluster.json", balanced)
    reused = _pfi(state, "cluster-run", str(spec_path))
    assert reused["reused"] is True
    run_id = reused["cluster_run_id"]
    assert reused["summary"]["group_count"] == 1
    assert reused["summary"]["noise_item_count"] == 2

    summary = _pfi(state, "cluster-summary", run_id, "--limit", "1", "--max-bytes", "4096")
    assert summary["item_count"] == 4
    assert len(summary["items"]) == 1
    group_id = summary["items"][0]["cluster_group_id"]
    group = _pfi(state, "cluster-show", run_id, "--group", group_id, "--max-bytes", "4096")
    supporting_file_id = group["items"][0]["file_id"]

    suggested = _write_json(
        tmp_path / "agent-label.json",
        {
            "schema_version": 1, "cluster_run_id": run_id, "cluster_group_id": group_id,
            "authority": "agent-suggested", "actor": "acceptance-agent",
            "provider": "external-agent", "model": "fixture-model", "version": "1",
            "label": "Exact receipt copies", "labelability": "supported",
            "organization_utility": "supported", "supporting_file_ids": [supporting_file_id],
        },
    )
    suggestion = _pfi(state, "cluster-interpretation-import", str(suggested))
    owner_label = _write_json(
        tmp_path / "owner-label.json",
        {
            "schema_version": 1, "cluster_run_id": run_id, "cluster_group_id": group_id,
            "authority": "owner-confirmed", "actor": "owner", "label": "Receipt copies",
            "supersedes_interpretation_id": suggestion["cluster_interpretation_id"],
        },
    )
    _pfi(state, "cluster-interpretation-import", str(owner_label))
    assert _pfi(state, "cluster-show", run_id, "--group", group_id)["interpretations"][0]["label"] == "Receipt copies"

    revision = _write_json(
        tmp_path / "relabel-revision.json",
        {
            "schema_version": 1, "base_cluster_run_id": run_id, "authority": "owner-confirmed",
            "actor": "owner", "operations": [{"kind": "relabel", "group_id": group_id, "label": "Reviewed receipt copies"}],
        },
    )
    revised = _pfi(state, "cluster-revision-import", str(revision))
    derived_summary = _pfi(state, "cluster-summary", revised["derived_cluster_run_id"])
    assert derived_summary["items"][0]["label"] == "Reviewed receipt copies"

    noise = _pfi(state, "cluster-selection", run_id, "--mode", "noise")
    assert noise["selection"]["count"] == 2
    cluster_backed = _pfi(state, "cluster-selection", run_id, "--group", group_id)
    assert cluster_backed["selection"]["count"] == 2
    shadow = _write_json(
        tmp_path / "cluster-shadow.json",
        {
            "schema_version": 1, "selection_id": cluster_backed["selection"]["selection_id"],
            "rules": [{"when": [], "action": "move", "destination_folder": "Cluster Review"}],
        },
    )
    shadow_result = _pfi(state, "organization-compile", str(shadow), "--shadow")
    assert shadow_result["proposal"] is None
    assert shadow_result["operation_count"] == 2
    assert _pfi(state, "approvals")["approvals"] == []
    assert _pfi(state, "transactions")["transactions"] == []
    assert {path.relative_to(root): path.read_bytes() for path in root.iterdir()} == source_before


def test_cluster_refusals_are_structured_and_leave_no_partial_run(tmp_path: Path) -> None:
    _root, state, selected = _bootstrap_disposable_catalog(tmp_path)
    selection_id = selected["selection"]["selection_id"]

    over_bound = _write_json(tmp_path / "over-bound.json", _exact_spec(selection_id, limits=_limits(max_items=1)))
    _assert_refusal(_pfi(state, "cluster-run", str(over_bound), check=False), "above explicit limit")

    missing_limit = _exact_spec(selection_id)
    del missing_limit["limits"]["max_candidate_configurations"]
    malformed = _write_json(tmp_path / "missing-limit.json", missing_limit)
    _assert_refusal(_pfi(state, "cluster-run", str(malformed), check=False), "max_candidate_configurations")

    valid = _write_json(tmp_path / "valid.json", _exact_spec(selection_id))
    first = _pfi(state, "cluster-run", str(valid))
    assert first["reused"] is False
    run_id = first["cluster_run_id"]
    group_id = _pfi(state, "cluster-summary", run_id)["items"][0]["cluster_group_id"]

    malformed_interpretation = _write_json(
        tmp_path / "bad-interpretation.json",
        {"schema_version": 1, "cluster_run_id": run_id, "cluster_group_id": group_id, "authority": "agent-suggested", "actor": "agent", "label": "ungrounded"},
    )
    _assert_refusal(_pfi(state, "cluster-interpretation-import", str(malformed_interpretation), check=False), "provider")
    assert _pfi(state, "cluster-show", run_id, "--group", group_id)["interpretations"] == []

    malformed_revision = _write_json(
        tmp_path / "bad-revision.json",
        {"schema_version": 1, "base_cluster_run_id": run_id, "authority": "owner-confirmed", "actor": "owner", "operations": [{"kind": "merge", "group_ids": [group_id]}]},
    )
    _assert_refusal(_pfi(state, "cluster-revision-import", str(malformed_revision), check=False), "merge", "two")
    assert _pfi(state, "cluster-run", str(valid))["reused"] is True
    assert _pfi(state, "approvals")["approvals"] == []
    assert _pfi(state, "transactions")["transactions"] == []


def test_cluster_compare_refuses_incompatible_selection_without_starting_candidates(tmp_path: Path) -> None:
    _root, state, selected = _bootstrap_disposable_catalog(tmp_path)
    first_selection_id = selected["selection"]["selection_id"]
    other_query = _write_json(
        tmp_path / "one-file.query.json",
        {"schema_version": 1, "include": [{"op": "path_glob", "pattern": "notes.txt"}], "exclude": [], "limit": 1},
    )
    other = _pfi(state, "query-run", str(other_query))
    incompatible = _write_json(
        tmp_path / "incompatible-comparison.json",
        {"candidates": [_exact_spec(first_selection_id), _exact_spec(other["selection"]["selection_id"])]},
    )
    _assert_refusal(_pfi(state, "cluster-compare", str(incompatible), check=False), "different immutable selections")
    # A first valid run cannot be a reuse if the comparison did not start any candidate.
    valid = _write_json(tmp_path / "valid-after-refusal.json", _exact_spec(first_selection_id))
    assert _pfi(state, "cluster-run", str(valid))["reused"] is False
