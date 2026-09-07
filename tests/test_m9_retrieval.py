from __future__ import annotations

from array import array
import json
import sys
import uuid
from pathlib import Path

import pytest

from pfi.db import Ledger, SCHEMA_VERSION
from pfi.evidence import put_artifact
from pfi.eval_manifests import MAX_MANIFEST_BYTES, import_retrieval_manifest
from pfi.evaluation import create_eval_set, register_model_release, run_evaluation
from pfi.jobs import create_evidence_job, register_policy, register_provider, run_job
from pfi.knowledge import register_workflow
from pfi.scanner import scan_root
from pfi.summaries import job_summary
from pfi.util import utc_now
from pfi.vectors import rank_vector


def _manifest(root: Path) -> dict:
    return {
        "schema_version": 1,
        "name": "retrieval-fixture",
        "version": "1",
        "candidate_paths": ["receipt.txt", "tax.txt"],
        "queries": [
            {"text": "receipt", "relevant_paths": {"receipt.txt": 2}},
            {"text": "tax", "relevant_paths": {"tax.txt": 2}},
        ],
    }


def _store_vector(
    ledger: Ledger,
    *,
    file_id: str,
    provider_release_id: str,
    provider_config: dict,
    vector: list[float],
) -> None:
    artifact_id = put_artifact(
        ledger,
        file_id=file_id,
        kind="embedding.text",
        provider="pinned-provider",
        provider_release_id=provider_release_id,
        model="shared-model",
        version="shared-revision",
        payload={"dimensions": len(vector), "dtype": "float32", "normalization": "l2"},
        config=provider_config,
        content_scope=True,
        result_hash=f"vector:{provider_release_id}:{file_id}:{vector}",
    )
    ledger.connection.execute(
        """
        INSERT INTO vector_artifacts(
            vector_id, artifact_id, dims, dtype, normalization, vector_blob, created_at
        ) VALUES(?, ?, ?, 'float32', 'l2', ?, ?)
        """,
        (str(uuid.uuid4()), artifact_id, len(vector), array("f", vector).tobytes(), utc_now()),
    )
    ledger.connection.commit()


def _register_pinned_release(ledger: Ledger, *, tag: str, name: str) -> tuple[dict, dict]:
    provider_config = {
        "command": [sys.executable, "-c", "raise SystemExit(0)"],
        "preprocessing_tag": tag,
    }
    provider = register_provider(
        ledger,
        {
            "schema_version": 1,
            "provider_id": "pinned-provider",
            "adapter": "command-json",
            "capabilities": [{"kind": "embedding.text"}],
            "config": provider_config,
        },
    )
    release = register_model_release(
        ledger,
        {
            "provider_id": "pinned-provider",
            "name": name,
            "version": "1",
            "model_id": "shared-model",
            "revision": "shared-revision",
            "config": {"dimensions": 2, "normalization": "l2"},
        },
    )
    return provider, release


def test_manifest_drives_canonical_vectors_and_persisted_retrieval_metrics(tmp_path: Path) -> None:
    root = tmp_path / "corpus"
    root.mkdir()
    (root / "receipt.txt").write_text("receipt for groceries", encoding="utf-8")
    (root / "tax.txt").write_text("tax return form", encoding="utf-8")
    provider = Path(__file__).parents[1] / "examples/providers/retrieval_embedding.py"
    with Ledger(tmp_path / "state/ledger.sqlite3") as ledger:
        assert SCHEMA_VERSION == 17
        scan = scan_root(ledger, root, hash_all=True)
        register_workflow(
            ledger,
            {
                "schema_version": 1,
                "name": "retrieval-fixture",
                "version": "1",
                "requirements": [
                    {"kind": "text.extract", "config": {"evidence_scope": "content"}},
                    {
                        "kind": "embedding.text",
                        "provider": "retrieval-fixture",
                        "config": {"input_evidence": ["text.extract"], "evidence_scope": "content"},
                    },
                ],
            },
        )
        register_provider(
            ledger,
            {
                "schema_version": 1,
                "provider_id": "native",
                "adapter": "builtin-text",
                "capabilities": [{"kind": "text.extract"}],
                "config": {},
            },
        )
        register_provider(
            ledger,
            {
                "schema_version": 1,
                "provider_id": "retrieval-fixture",
                "adapter": "command-json",
                "capabilities": [{"kind": "embedding.text"}],
                "config": {"command": [sys.executable, str(provider)]},
                "resources": {"estimated_model_bytes": 1, "estimated_peak_item_bytes": 1},
            },
        )
        register_policy(
            ledger,
            {
                "name": "retrieval-fixture",
                "version": "1",
                "tiers": [
                    {"provider": "native", "kinds": ["text.extract"]},
                    {"provider": "retrieval-fixture", "kinds": ["embedding.text"]},
                ],
            },
        )
        release = register_model_release(
            ledger,
            {
                "provider_id": "retrieval-fixture",
                "name": "retrieval-fixture",
                "version": "1",
                "model_id": "retrieval-fixture",
                "revision": "1",
                "config": {"dimensions": 6, "normalization": "l2"},
            },
        )
        job = create_evidence_job(
            ledger,
            workflow="retrieval-fixture",
            policy="retrieval-fixture",
            root_id=scan["root_id"],
        )
        completed = run_job(
            ledger, job["job_id"], worker_id="pytest", resource_profile="interactive"
        )
        assert completed["state"] == "completed"
        assert ledger.connection.execute("SELECT COUNT(*) FROM vector_artifacts").fetchone()[0] == 2
        repeat = create_evidence_job(
            ledger,
            workflow="retrieval-fixture",
            policy="retrieval-fixture",
            root_id=scan["root_id"],
        )
        assert repeat["state"] == "completed"
        assert repeat["item_count"] == 0
        bounded = job_summary(ledger, job["job_id"], limit=1, max_bytes=4096)
        assert bounded["truncated"] is True
        assert bounded["next_cursor"]

        eval_set = import_retrieval_manifest(ledger, _manifest(root), root=str(root))
        stored_input = json.loads(
            ledger.connection.execute(
                "SELECT input_json FROM eval_items ORDER BY ordinal LIMIT 1"
            ).fetchone()["input_json"]
        )
        assert set(stored_input["candidate_snapshot"]) == set(stored_input["candidate_file_ids"])
        expected_snapshot = {
            row["file_id"]: {"content_sha256": row["content_sha256"], "relative_path": row["relative_path"]}
            for row in ledger.connection.execute(
                "SELECT file_id, content_sha256, relative_path FROM files ORDER BY relative_path"
            )
        }
        assert stored_input["candidate_snapshot"] == expected_snapshot
        result = run_evaluation(
            ledger,
            eval_set["eval_set_id"],
            release["release_id"],
            resource_profile="interactive",
        )
        assert result["state"] == "completed"
        assert result["metrics"]["recall_at_k"]["1"] == 1.0
        assert result["metrics"]["mean_reciprocal_rank"] == 1.0
        rows = ledger.connection.execute(
            "SELECT measurements_json FROM eval_results ORDER BY eval_item_id"
        ).fetchall()
        measurements = [json.loads(row["measurements_json"]) for row in rows]
        assert all(item["retrieval_scan"]["candidate_count"] == 2 for item in measurements)
        assert all(item["retrieval_scan"]["vector_bytes_read"] == 48 for item in measurements)
        request = json.loads(
            ledger.connection.execute("SELECT request_json FROM eval_runs").fetchone()["request_json"]
        )
        assert request["resource_profile"] == "interactive"


def test_private_manifest_rejects_absolute_and_unhashed_paths(tmp_path: Path) -> None:
    root = tmp_path / "corpus"
    root.mkdir()
    (root / "note.txt").write_text("note", encoding="utf-8")
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        scan_root(ledger, root, hash_all=False)
        with pytest.raises(ValueError, match="root-relative"):
            import_retrieval_manifest(
                ledger,
                {
                    "schema_version": 1,
                    "name": "bad",
                    "version": "1",
                    "candidate_paths": [str(root / "note.txt")],
                    "queries": [{"text": "note", "relevant_paths": {"note.txt": 1}}],
                },
                root=str(root),
            )
        with pytest.raises(ValueError, match="SHA-256 pinned"):
            import_retrieval_manifest(
                ledger,
                {
                    "schema_version": 1,
                    "name": "unhashed",
                    "version": "1",
                    "candidate_paths": ["note.txt"],
                    "queries": [{"text": "note", "relevant_paths": {"note.txt": 1}}],
                },
                root=str(root),
            )


def test_manifest_candidate_selection_excludes_extra_root_files(tmp_path: Path) -> None:
    root = tmp_path / "corpus"
    root.mkdir()
    (root / "receipt.txt").write_text("receipt", encoding="utf-8")
    (root / "tax.txt").write_text("tax", encoding="utf-8")
    (root / "unrelated.txt").write_text("unrelated", encoding="utf-8")
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        scan_root(ledger, root, hash_all=True)
        imported = import_retrieval_manifest(
            ledger,
            {
                "schema_version": 1,
                "name": "candidate-selection",
                "version": "1",
                "candidate_paths": ["receipt.txt", "tax.txt"],
                "queries": [{"text": "receipt", "relevant_paths": {"receipt.txt": 3}}],
            },
            root=str(root),
        )
        selected_paths = [
            row["relative_path"]
            for row in ledger.connection.execute(
                "SELECT relative_path FROM selection_items WHERE selection_id=? ORDER BY ordinal",
                (imported["selection_id"],),
            )
        ]
        assert selected_paths == ["receipt.txt", "tax.txt"]
        assert imported["candidate_count"] == 2
        assert imported["candidate_source_bytes"] == len(b"receipt") + len(b"tax")
        eval_input = json.loads(
            ledger.connection.execute("SELECT input_json FROM eval_items").fetchone()["input_json"]
        )
        assert eval_input["selection_id"] == imported["selection_id"]


@pytest.mark.parametrize(
    ("name", "change", "error"),
    [
        (
            "candidate-count",
            lambda manifest: manifest.update({"candidate_paths": ["receipt.txt", "tax.txt"], "limits": {"max_candidates": 1}}),
            "candidate count",
        ),
        (
            "candidate-bytes",
            lambda manifest: manifest.update({"limits": {"max_candidate_bytes": 1}}),
            "candidate source bytes",
        ),
        (
            "query-count",
            lambda manifest: manifest.update({"queries": manifest["queries"] * 2, "limits": {"max_queries": 1}}),
            "query count",
        ),
        (
            "query-bytes",
            lambda manifest: manifest.update({"queries": [{"text": "too long", "relevant_paths": {"receipt.txt": 1}}], "limits": {"max_query_bytes": 1}}),
            "query 0 exceeds",
        ),
        (
            "invalid-k",
            lambda manifest: manifest.update({"k": [0]}),
            "k must be a positive integer",
        ),
        (
            "nonfinite-grade",
            lambda manifest: manifest.update({"queries": [{"text": "receipt", "relevant_paths": {"receipt.txt": float("nan")}}]}),
            "finite and positive",
        ),
        (
            "relaxed-hard-limit",
            lambda manifest: manifest.update({"limits": {"max_candidates": 13}}),
            "hard maximum",
        ),
    ],
)
def test_manifest_limits_refuse_before_selection_or_evaluation_rows(
    tmp_path: Path, name: str, change, error: str
) -> None:  # type: ignore[no-untyped-def]
    root = tmp_path / "corpus"
    root.mkdir()
    (root / "receipt.txt").write_text("receipt", encoding="utf-8")
    (root / "tax.txt").write_text("tax", encoding="utf-8")
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        scan_root(ledger, root, hash_all=True)
        manifest = {
            "schema_version": 1,
            "name": f"limit-{name}",
            "version": "1",
            "candidate_paths": ["receipt.txt"],
            "queries": [{"text": "receipt", "relevant_paths": {"receipt.txt": 1}}],
        }
        change(manifest)
        with pytest.raises(ValueError, match=error):
            import_retrieval_manifest(ledger, manifest, root=str(root))
        assert ledger.connection.execute("SELECT COUNT(*) FROM selections").fetchone()[0] == 0
        assert ledger.connection.execute("SELECT COUNT(*) FROM eval_sets").fetchone()[0] == 0


def test_oversize_manifest_file_refuses_before_selection_or_evaluation_rows(tmp_path: Path) -> None:
    root = tmp_path / "corpus"
    root.mkdir()
    manifest = tmp_path / "oversize.json"
    manifest.write_bytes(b" " * (MAX_MANIFEST_BYTES + 1))
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        with pytest.raises(ValueError, match="manifest exceeds"):
            import_retrieval_manifest(ledger, manifest, root=str(root))
        assert ledger.connection.execute("SELECT COUNT(*) FROM selections").fetchone()[0] == 0
        assert ledger.connection.execute("SELECT COUNT(*) FROM eval_sets").fetchone()[0] == 0


@pytest.mark.parametrize("changed_path", ["receipt.txt", "tax.txt"])
def test_private_manifest_refuses_changed_relevant_and_nonrelevant_candidates(
    tmp_path: Path, changed_path: str
) -> None:
    root = tmp_path / "corpus"
    root.mkdir()
    (root / "receipt.txt").write_text("receipt", encoding="utf-8")
    (root / "tax.txt").write_text("tax", encoding="utf-8")
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        scan_root(ledger, root, hash_all=True)
        _, release = _register_pinned_release(ledger, tag="a", name="candidate-drift")
        imported = import_retrieval_manifest(
            ledger,
            {
                "schema_version": 1,
                "name": f"candidate-drift-{changed_path}",
                "version": "1",
                "candidate_paths": ["receipt.txt", "tax.txt"],
                "queries": [
                    {"text": "receipt", "relevant_paths": {"receipt.txt": 2}},
                ],
            },
            root=str(root),
        )
        (root / changed_path).write_text(f"changed {changed_path}", encoding="utf-8")
        scan_root(ledger, root, hash_all=True)

        with pytest.raises(ValueError, match="changed since manifest import"):
            run_evaluation(ledger, imported["eval_set_id"], release["release_id"])
        assert ledger.connection.execute("SELECT COUNT(*) FROM eval_runs").fetchone()[0] == 0


def test_rank_vector_requires_exact_pinned_provider_release_and_current_content(tmp_path: Path) -> None:
    root = tmp_path / "corpus"
    root.mkdir()
    (root / "receipt.txt").write_text("receipt", encoding="utf-8")
    (root / "tax.txt").write_text("tax", encoding="utf-8")
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        scan_root(ledger, root, hash_all=True)
        files = {
            row["relative_path"]: row["file_id"]
            for row in ledger.connection.execute("SELECT file_id, relative_path FROM files")
        }
        first_provider, first_release = _register_pinned_release(
            ledger, tag="first", name="pinned-first"
        )
        _store_vector(
            ledger,
            file_id=files["receipt.txt"],
            provider_release_id=first_provider["provider_release_id"],
            provider_config={
                "command": [sys.executable, "-c", "raise SystemExit(0)"],
                "preprocessing_tag": "first",
            },
            vector=[1.0, 0.0],
        )
        _store_vector(
            ledger,
            file_id=files["tax.txt"],
            provider_release_id=first_provider["provider_release_id"],
            provider_config={
                "command": [sys.executable, "-c", "raise SystemExit(0)"],
                "preprocessing_tag": "first",
            },
            vector=[0.0, 1.0],
        )
        second_provider, second_release = _register_pinned_release(
            ledger, tag="second", name="pinned-second"
        )
        _store_vector(
            ledger,
            file_id=files["receipt.txt"],
            provider_release_id=second_provider["provider_release_id"],
            provider_config={
                "command": [sys.executable, "-c", "raise SystemExit(0)"],
                "preprocessing_tag": "second",
            },
            vector=[0.0, 1.0],
        )
        _store_vector(
            ledger,
            file_id=files["tax.txt"],
            provider_release_id=second_provider["provider_release_id"],
            provider_config={
                "command": [sys.executable, "-c", "raise SystemExit(0)"],
                "preprocessing_tag": "second",
            },
            vector=[1.0, 0.0],
        )

        first_ranked = rank_vector(
            ledger,
            query_vector=[1.0, 0.0],
            release=ledger.connection.execute(
                "SELECT * FROM model_releases WHERE release_id=?", (first_release["release_id"],)
            ).fetchone(),
            kind="embedding.text",
            limit=2,
        )
        second_ranked = rank_vector(
            ledger,
            query_vector=[1.0, 0.0],
            release=ledger.connection.execute(
                "SELECT * FROM model_releases WHERE release_id=?", (second_release["release_id"],)
            ).fetchone(),
            kind="embedding.text",
            limit=2,
        )
        assert first_ranked["items"][0]["file_id"] == files["receipt.txt"]
        assert second_ranked["items"][0]["file_id"] == files["tax.txt"]

        (root / "receipt.txt").write_text("changed receipt", encoding="utf-8")
        scan_root(ledger, root, hash_all=True)
        stale_ranked = rank_vector(
            ledger,
            query_vector=[1.0, 0.0],
            release=ledger.connection.execute(
                "SELECT * FROM model_releases WHERE release_id=?", (first_release["release_id"],)
            ).fetchone(),
            kind="embedding.text",
            candidate_file_ids=[files["receipt.txt"]],
            limit=1,
        )
        assert stale_ranked["items"] == []
        assert stale_ranked["scan_metrics"]["candidate_count"] == 0


def test_evaluation_closes_persistent_worker_after_provider_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "corpus"
    root.mkdir()
    (root / "note.txt").write_text("note", encoding="utf-8")
    closed: list[bool] = []

    class FakeRuntime:
        def close(self) -> None:
            closed.append(True)

    def failing_provider(*args, worker_runtimes, **kwargs):  # type: ignore[no-untyped-def]
        worker_runtimes["fake"] = FakeRuntime()
        raise RuntimeError("simulated provider failure")

    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        scan_root(ledger, root, hash_all=True)
        _, release = _register_pinned_release(ledger, tag="cleanup", name="cleanup")
        file_id = ledger.connection.execute("SELECT file_id FROM files").fetchone()["file_id"]
        eval_set = create_eval_set(
            ledger,
            {
                "name": "cleanup", "version": "1", "task": "classification",
                "evidence_kind": "embedding.text",
                "items": [{"file_id": file_id, "annotation": {"label": "fixture"}}],
            },
        )
        monkeypatch.setattr("pfi.evaluation.execute_provider_request", failing_provider)
        result = run_evaluation(ledger, eval_set["eval_set_id"], release["release_id"])
        assert result["state"] == "failed"
        assert closed == [True]


def test_evaluation_marks_terminal_and_closes_worker_on_baseexception(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "corpus"
    root.mkdir()
    (root / "note.txt").write_text("note", encoding="utf-8")
    closed: list[bool] = []

    class FakeRuntime:
        def close(self) -> None:
            closed.append(True)

    def interrupted_provider(*args, worker_runtimes, **kwargs):  # type: ignore[no-untyped-def]
        worker_runtimes["fake"] = FakeRuntime()
        raise KeyboardInterrupt("simulated interrupt")

    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        scan_root(ledger, root, hash_all=True)
        _, release = _register_pinned_release(ledger, tag="interrupt", name="interrupt")
        file_id = ledger.connection.execute("SELECT file_id FROM files").fetchone()["file_id"]
        eval_set = create_eval_set(
            ledger,
            {
                "name": "interrupt", "version": "1", "task": "classification",
                "evidence_kind": "embedding.text",
                "items": [{"file_id": file_id, "annotation": {"label": "fixture"}}],
            },
        )
        monkeypatch.setattr("pfi.evaluation.execute_provider_request", interrupted_provider)
        with pytest.raises(KeyboardInterrupt, match="simulated interrupt"):
            run_evaluation(ledger, eval_set["eval_set_id"], release["release_id"])
        run = ledger.connection.execute(
            "SELECT state, error, completed_at FROM eval_runs"
        ).fetchone()
        assert run["state"] == "failed"
        assert "KeyboardInterrupt" in run["error"]
        assert run["completed_at"] is not None
        assert closed == [True]
