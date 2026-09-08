from __future__ import annotations

from pathlib import Path

import pytest

import pfi.pipeline as pipeline_module
from pfi.db import Ledger
from pfi.evidence import put_artifact
from pfi.knowledge import build_near_duplicate_relationships
from pfi.pipeline import (
    baseline_index,
    list_pipeline_releases,
    pipeline_run_details,
    register_pipeline_release,
)
from pfi.search import create_selection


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


def test_baseline_releases_only_hash_ready_committed_catalog_microbatches(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "one.txt").write_text("one", encoding="utf-8")
    (root / "two.txt").write_text("two", encoding="utf-8")
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        checkpoints: list[dict] = []

        def observe(checkpoint: dict) -> None:
            assert checkpoint["enumeration_complete"] is False
            assert len(checkpoint["file_ids"]) == 1
            assert checkpoint["hash_ready_file_ids"] == checkpoint["file_ids"]
            row = ledger.connection.execute(
                "SELECT content_sha256 FROM files WHERE file_id=?",
                (checkpoint["file_ids"][0],),
            ).fetchone()
            assert row is not None and row["content_sha256"] is not None
            checkpoints.append(checkpoint)

        result = baseline_index(
            ledger, root, catalog_batch_size=1, on_catalog_checkpoint=observe
        )
        assert result["run"]["state"] == "complete"
        assert len(checkpoints) == 2
        assert _steps(result)["hash"]["result"]["hashed_count"] == 0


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
            put_artifact(
                ledger,
                file_id=row["file_id"],
                kind="media.perceptual-hash",
                provider="fixture",
                model="fixture",
                version="1",
                confidence=1.0,
                payload={"phash": "0000000000000000", "dhash": "0000000000000000"},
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
        assert {
            "pipeline_runs", "pipeline_steps", "pipeline_step_attempts", "pipeline_releases"
        } <= tables


def test_pipeline_microbatch_release_registry_is_idempotent_and_distinct(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "one.txt").write_text("one", encoding="utf-8")
    (root / "two.txt").write_text("two", encoding="utf-8")
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        run = baseline_index(ledger, root)
        run_id = run["run"]["run_id"]
        catalog = _steps(run)["catalog"]
        root_id = run["run"]["root_ids"][0]
        file_ids = [
            row["file_id"] for row in ledger.connection.execute(
                "SELECT file_id FROM files WHERE root_id=? ORDER BY relative_path", (root_id,)
            ).fetchall()
        ]
        first_selection = create_selection(
            ledger, file_ids=[file_ids[0]], root_id=root_id,
            query={"type": "stream-release-fixture", "batch": 1},
        )
        checkpoint = {"scan_id": catalog["handle_id"], "file_ids": [file_ids[0]]}
        first = register_pipeline_release(
            ledger, run_id=run_id, step_id=catalog["step_id"], scan_id=catalog["handle_id"],
            checkpoint_identity=checkpoint, selection_id=first_selection["selection_id"],
        )
        reused = register_pipeline_release(
            ledger, run_id=run_id, step_id=catalog["step_id"], scan_id=catalog["handle_id"],
            checkpoint_identity=checkpoint, selection_id=first_selection["selection_id"],
        )
        second_selection = create_selection(
            ledger, file_ids=[file_ids[1]], root_id=root_id,
            query={"type": "stream-release-fixture", "batch": 2},
        )
        second = register_pipeline_release(
            ledger, run_id=run_id, step_id=catalog["step_id"], scan_id=catalog["handle_id"],
            checkpoint_identity={"scan_id": catalog["handle_id"], "file_ids": [file_ids[1]]},
            selection_id=second_selection["selection_id"],
        )
        assert reused["release_id"] == first["release_id"]
        assert second["release_id"] != first["release_id"]
        assert {release["release_id"] for release in list_pipeline_releases(ledger, run_id)} == {
            first["release_id"], second["release_id"],
        }
