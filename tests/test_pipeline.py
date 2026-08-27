from __future__ import annotations

from pathlib import Path

import pytest

import pfi.pipeline as pipeline_module
from pfi.db import Ledger
from pfi.knowledge import build_near_duplicate_relationships
from pfi.pipeline import baseline_index, pipeline_run_details


def _steps(result: dict) -> dict[str, dict]:
    return {step["name"]: step for step in result["steps"]}


def test_baseline_index_is_durable_and_reuses_unchanged_work(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "one.txt").write_text("same", encoding="utf-8")
    (root / "two.txt").write_text("same", encoding="utf-8")

    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        first = baseline_index(ledger, root)
        assert first["run"]["state"] == "complete"
        first_steps = _steps(first)
        assert all(step["state"] == "complete" for step in first_steps.values())
        assert first_steps["hash"]["result"]["hashed_count"] == 2
        assert first_steps["exact-duplicates"]["result"]["relationship_count"] == 1
        assert first_steps["media-fingerprints"]["result"]["processed"] == 0

        repeated = baseline_index(ledger, root)
        repeated_steps = _steps(repeated)
        assert repeated["run"]["state"] == "complete"
        assert repeated_steps["hash"]["result"]["hashed_count"] == 0
        assert repeated_steps["exact-duplicates"]["result"]["relationship_count"] == 1
        assert ledger.connection.execute(
            "SELECT COUNT(*) FROM relationships WHERE relation_type='exact-content-duplicate-of'"
        ).fetchone()[0] == 1


def test_baseline_resume_retries_only_incomplete_stage_and_downstream(
    tmp_path: Path, monkeypatch
) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "item.txt").write_text("retry me", encoding="utf-8")
    real_hash_files = pipeline_module.hash_files

    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        with monkeypatch.context() as context:
            context.setattr(
                pipeline_module,
                "hash_files",
                lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("fixture failure")),
            )
            interrupted = baseline_index(ledger, root)

        assert interrupted["run"]["state"] == "partial"
        interrupted_steps = _steps(interrupted)
        assert interrupted_steps["catalog"]["state"] == "complete"
        assert interrupted_steps["hash"]["state"] == "failed"
        run_id = interrupted["run"]["run_id"]

        monkeypatch.setattr(pipeline_module, "hash_files", real_hash_files)
        resumed = baseline_index(ledger, resume_run_id=run_id)
        resumed_steps = _steps(resumed)
        assert resumed["run"]["state"] == "complete"
        assert resumed_steps["catalog"]["attempt_count"] == 1
        assert resumed_steps["hash"]["attempt_count"] == 2
        assert resumed_steps["hash"]["result"]["hashed_count"] == 1
        assert len([a for a in resumed["attempts"] if a["step_name"] == "hash"]) == 2
        assert pipeline_run_details(ledger, run_id)["run"]["spec_hash"] == resumed["run"]["spec_hash"]


def test_baseline_media_fingerprints_are_included_and_reused(tmp_path: Path) -> None:
    Image = pytest.importorskip("PIL.Image")
    root = tmp_path / "root"
    root.mkdir()
    Image.new("RGB", (32, 32), "purple").save(root / "image.png")

    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        first = baseline_index(ledger, root)
        assert first["run"]["state"] == "complete"
        assert _steps(first)["media-fingerprints"]["result"]["processed"] == 2
        assert ledger.connection.execute(
            "SELECT COUNT(*) FROM artifacts WHERE kind LIKE 'media.%'"
        ).fetchone()[0] == 2

        repeated = baseline_index(ledger, root)
        assert repeated["run"]["state"] == "complete"
        assert _steps(repeated)["media-fingerprints"]["result"]["processed"] == 0
        assert ledger.connection.execute(
            "SELECT COUNT(*) FROM artifacts WHERE kind LIKE 'media.%'"
        ).fetchone()[0] == 2


def test_near_duplicate_pairwise_work_refuses_above_budget(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    for index in range(3):
        (root / f"{index}.bin").write_bytes(bytes([index]))

    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        baseline = baseline_index(ledger, root)
        root_id = baseline["run"]["root_ids"][0]
        rows = ledger.connection.execute(
            "SELECT file_id, content_sha256 FROM files ORDER BY file_id"
        ).fetchall()
        for index, row in enumerate(rows):
            ledger.connection.execute(
                """
                INSERT INTO artifacts(
                    artifact_id, file_id, content_sha256, kind, provider, model, version,
                    config_hash, input_hash, status, confidence, payload_json, created_at
                ) VALUES(?, ?, ?, 'media.perceptual-hash', 'fixture', 'fixture', '1',
                    'config', ?, 'completed', 1.0, ?, '2026-01-01T00:00:00+00:00')
                """,
                (
                    f"artifact-{index}",
                    row["file_id"],
                    row["content_sha256"],
                    row["content_sha256"],
                    '{"phash":"0000000000000000","dhash":"0000000000000000"}',
                ),
            )
        ledger.connection.commit()
        with pytest.raises(ValueError, match="3 comparisons"):
            build_near_duplicate_relationships(
                ledger, root_id, max_pairwise_comparisons=2
            )


def test_pipeline_schema_has_run_step_and_attempt_history(tmp_path: Path) -> None:
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        tables = {
            row["name"]
            for row in ledger.connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        assert {"pipeline_runs", "pipeline_steps", "pipeline_step_attempts"} <= tables
