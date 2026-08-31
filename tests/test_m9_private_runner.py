from __future__ import annotations

import json
import importlib.util
import os
import subprocess
from pathlib import Path

import pytest


REPOSITORY = Path(__file__).resolve().parents[1]
RUNNER = REPOSITORY / "scripts/m9_private_text_qualification.py"


def _manifest_payload(candidate_paths: list[str]) -> dict:
    return {
        "schema_version": 1,
        "name": "private-runner-fixture",
        "version": "1",
        "k": [1, 2],
        "candidate_paths": candidate_paths,
        "queries": [
            {
                "text": f"private query {index}",
                "relevant_paths": {candidate_paths[index % len(candidate_paths)]: 3},
                "family": [
                    "known-item", "paraphrase", "topical", "context-date",
                    "distractor", "known-item", "paraphrase", "topical",
                ][index],
            }
            for index in range(8)
        ],
        "gate0_attestation": {
            "queries_frozen_before_model_results": True,
            "text_rich_non_ocr_candidates": True,
        },
    }


def _run_prepare(root: Path, manifest: Path, state: Path, report: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            str(RUNNER), "--root", str(root), "--manifest", str(manifest),
            "--state-dir", str(state), "--private-report", str(report), "--prepare-only",
        ],
        cwd=REPOSITORY,
        env={**os.environ, "PFI_STATE_DIR": str(state)},
        capture_output=True,
        text=True,
        check=False,
    )


def _load_runner_module():
    spec = importlib.util.spec_from_file_location("m9_private_runner", RUNNER)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_prepare_only_is_bounded_private_and_redacted(tmp_path: Path) -> None:
    root = tmp_path / "private-corpus"
    root.mkdir()
    (root / "alpha.txt").write_text("alpha private fixture", encoding="utf-8")
    (root / "beta.txt").write_text("beta private fixture", encoding="utf-8")
    manifest = tmp_path / "private-manifest.json"
    manifest.write_text(json.dumps(_manifest_payload(["alpha.txt", "beta.txt"])), encoding="utf-8")
    state = tmp_path / "private-state"
    report = tmp_path / "private-report.md"
    completed = _run_prepare(root, manifest, state, report)
    completed.check_returncode()

    output = json.loads(completed.stdout)
    assert output == {"candidate_count": 2, "query_count": 8, "status": "prepared"}
    assert completed.stderr == ""
    assert report.stat().st_mode & 0o777 == 0o600
    assert state.stat().st_mode & 0o777 == 0o700
    assert (state / "ledger.sqlite3").stat().st_mode & 0o777 == 0o600
    report_text = report.read_text(encoding="utf-8")
    assert str(root) not in report_text
    assert "alpha.txt" not in report_text
    assert "private query" not in report_text
    assert (state / "ledger.sqlite3").is_file()
    report_payload = json.loads(report_text.split("```json\n", 1)[1].rsplit("\n```", 1)[0])
    assert report_payload["baseline"]["run"]["state"] == "complete"
    assert report_payload["corpus"]["candidate_snapshot_hash"]
    assert report_payload["corpus"]["freeze_attestation"]["queries_frozen_before_model_results"]
    assert report_payload["offline"]["bytes_uploaded"] == 0
    assert report_payload["agent_summary"]["selection_id"]
    assert report_payload["agent_summary"]["snapshot_hash"]
    assert "next_cursor" in report_payload["agent_summary"]


def test_static_manifest_failure_leaves_no_private_state(tmp_path: Path) -> None:
    root = tmp_path / "private-corpus"
    root.mkdir()
    (root / "alpha.txt").write_text("alpha", encoding="utf-8")
    manifest = tmp_path / "private-manifest.json"
    payload = _manifest_payload(["alpha.txt"])
    payload["queries"][0]["relevant_paths"] = {
        "alpha.txt": 3, "missing-a.txt": 2, "missing-b.txt": 1, "missing-c.txt": 1,
    }
    manifest.write_text(json.dumps(payload), encoding="utf-8")
    state = tmp_path / "private-state"
    completed = _run_prepare(root, manifest, state, tmp_path / "private-report.md")

    assert completed.returncode == 2
    assert json.loads(completed.stdout)["status"] == "failed"
    assert not state.exists()


def test_manifest_inside_corpus_is_rejected_before_indexing(tmp_path: Path) -> None:
    root = tmp_path / "private-corpus"
    root.mkdir()
    (root / "alpha.txt").write_text("alpha", encoding="utf-8")
    manifest = root / "private-manifest.json"
    manifest.write_text(json.dumps(_manifest_payload(["alpha.txt"])), encoding="utf-8")
    state = tmp_path / "private-state"
    completed = _run_prepare(root, manifest, state, tmp_path / "private-report.md")

    assert completed.returncode == 2
    assert not state.exists()


def test_tightened_manifest_limit_is_enforced_before_indexing(tmp_path: Path) -> None:
    root = tmp_path / "private-corpus"
    root.mkdir()
    (root / "alpha.txt").write_text("alpha", encoding="utf-8")
    (root / "beta.txt").write_text("beta", encoding="utf-8")
    manifest = tmp_path / "private-manifest.json"
    payload = _manifest_payload(["alpha.txt", "beta.txt"])
    payload["limits"] = {"max_candidates": 1}
    manifest.write_text(json.dumps(payload), encoding="utf-8")
    state = tmp_path / "private-state"
    completed = _run_prepare(root, manifest, state, tmp_path / "private-report.md")

    assert completed.returncode == 2
    assert not state.exists()


def test_duplicate_candidate_content_is_rejected_before_indexing(tmp_path: Path) -> None:
    root = tmp_path / "private-corpus"
    root.mkdir()
    (root / "alpha.txt").write_text("same", encoding="utf-8")
    (root / "beta.txt").write_text("same", encoding="utf-8")
    manifest = tmp_path / "private-manifest.json"
    manifest.write_text(json.dumps(_manifest_payload(["alpha.txt", "beta.txt"])), encoding="utf-8")
    state = tmp_path / "private-state"
    completed = _run_prepare(root, manifest, state, tmp_path / "private-report.md")

    assert completed.returncode == 2
    assert not state.exists()


def test_candidate_snapshot_detects_same_size_restored_mtime_change(tmp_path: Path) -> None:
    module = _load_runner_module()
    root = tmp_path / "private-corpus"
    root.mkdir()
    candidate = root / "alpha.txt"
    candidate.write_text("alpha", encoding="utf-8")
    snapshot, _ = module._candidate_snapshot(root, ["alpha.txt"])
    original = candidate.stat()
    candidate.write_text("omega", encoding="utf-8")
    os.utime(candidate, ns=(original.st_atime_ns, original.st_mtime_ns))

    with pytest.raises(module.GateError, match="changed after"):
        module._assert_candidate_snapshot(root, snapshot)


def test_private_review_aggregates_outcomes_by_query_family() -> None:
    module = _load_runner_module()
    relevant = {"a.txt": 3.0}
    review = [
        {
            "family": "known-item",
            "metrics": module._review_metrics(relevant, ["a.txt", "b.txt"]),
        },
        {
            "family": "known-item",
            "metrics": module._review_metrics(relevant, ["b.txt", "a.txt"]),
        },
        {
            "family": "topical",
            "metrics": module._review_metrics(relevant, ["a.txt"]),
        },
    ]

    outcomes = module._family_outcomes(review)

    assert outcomes["known-item"]["query_count"] == 2
    assert outcomes["known-item"]["reciprocal_rank"] == 0.75
    assert outcomes["topical"]["recall_at_1"] == 1.0


def test_transient_stale_baseline_resumes_once(monkeypatch: pytest.MonkeyPatch) -> None:
    module = _load_runner_module()
    partial = {
        "run": {"run_id": "run-1", "state": "partial"},
        "steps": [
            {
                "name": "hash",
                "state": "partial",
                "result": {"error_count": 2, "stale_input_count": 2},
            }
        ],
    }
    complete = {"run": {"run_id": "run-1", "state": "complete"}, "steps": []}
    calls = []

    def resume(_ledger, *, resume_run_id):
        calls.append(resume_run_id)
        return complete

    monkeypatch.setattr(module, "baseline_index", resume)

    assert module._resume_transient_baseline(object(), partial) == complete
    assert calls == ["run-1"]
