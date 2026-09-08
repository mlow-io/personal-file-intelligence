from __future__ import annotations

from array import array
import json
import sqlite3
import sys
import uuid
from pathlib import Path

import pytest

from pfi.clusters import (
    cluster_compare,
    cluster_selection,
    cluster_show,
    cluster_summary,
    import_cluster_interpretation,
    import_cluster_revision,
    run_cluster,
    validate_cluster_spec,
)
from pfi.cli import main as cli_main
from pfi.db import Ledger, SCHEMA_VERSION
from pfi.evaluation import register_model_release
from pfi.evidence import put_artifact
from pfi.jobs import register_provider
from pfi.knowledge import add_relationship
from pfi.maintenance import doctor, export_ledger
from pfi.scanner import scan_root
from pfi.search import create_selection
from pfi.specs import compile_organization_spec
from pfi.util import canonical_json, utc_now


def _register_vectors(ledger: Ledger, file_vectors: dict[str, list[float]]) -> dict:
    provider_config = {"command": [sys.executable, "-c", "raise SystemExit(0)"], "fixture": "cluster"}
    provider = register_provider(
        ledger,
        {"schema_version": 1, "provider_id": "cluster-fixture", "adapter": "command-json",
         "capabilities": [{"kind": "embedding.text"}], "config": provider_config},
    )
    release = register_model_release(
        ledger,
        {"provider_id": "cluster-fixture", "name": "cluster-fixture", "version": "1",
         "model_id": "cluster-fixture", "revision": "1", "config": {"dimensions": 2, "normalization": "l2"}},
    )
    for file_id, vector in file_vectors.items():
        artifact_id = put_artifact(
            ledger, file_id=file_id, kind="embedding.text", provider="cluster-fixture",
            provider_release_id=provider["provider_release_id"], model="cluster-fixture", version="1",
            payload={"dimensions": 2, "dtype": "float32", "normalization": "l2"},
            config=provider_config, content_scope=True, result_hash=f"cluster-vector:{file_id}:{vector}",
        )
        ledger.connection.execute(
            """INSERT INTO vector_artifacts(vector_id, artifact_id, dims, dtype, normalization, vector_blob, created_at)
               VALUES(?, ?, 2, 'float32', 'l2', ?, ?)""",
            (str(uuid.uuid4()), artifact_id, array("f", vector).tobytes(), utc_now()),
        )
    ledger.connection.commit()
    return release


def _register_segment_vectors(ledger: Ledger, file_segments: dict[str, list[list[float]]]) -> dict:
    provider_config = {"command": [sys.executable, "-c", "raise SystemExit(0)"], "fixture": "cluster-segments"}
    provider = register_provider(
        ledger,
        {"schema_version": 1, "provider_id": "cluster-segment-fixture", "adapter": "command-json",
         "capabilities": [{"kind": "embedding.text.segment"}], "config": provider_config},
    )
    release = register_model_release(
        ledger,
        {"provider_id": "cluster-segment-fixture", "name": "cluster-segment-fixture", "version": "1",
         "model_id": "cluster-segment-fixture", "revision": "1", "config": {"dimensions": 2, "normalization": "l2"}},
    )
    for file_id, segments in file_segments.items():
        artifact_id = put_artifact(
            ledger, file_id=file_id, kind="embedding.text.segment", provider="cluster-segment-fixture",
            provider_release_id=provider["provider_release_id"], model="cluster-segment-fixture", version="1",
            payload={"segment_count": len(segments), "dimensions": 2, "dtype": "float32", "normalization": "l2"},
            config=provider_config, content_scope=True, result_hash=f"cluster-segments:{file_id}:{segments}",
        )
        for ordinal, vector in enumerate(segments):
            ledger.connection.execute(
                """INSERT INTO segment_vector_artifacts(
                       segment_vector_id, artifact_id, job_id, ordinal, source_kind, character_start,
                       character_end, text_sha256, token_count, dims, dtype, normalization, vector_blob, created_at
                   ) VALUES(?, ?, NULL, ?, 'text.extract', ?, ?, ?, 1, ?, 'float32', 'l2', ?, ?)""",
                (str(uuid.uuid4()), artifact_id, ordinal, ordinal * 10, ordinal * 10 + 1,
                 f"{ordinal + 1:064x}", len(vector), array("f", vector).tobytes(), utc_now()),
            )
    ledger.connection.commit()
    return release


def _limits(**overrides: int) -> dict:
    limits = {"max_items": 20, "max_vector_bytes": 4096, "max_neighbors": 4,
              "max_comparisons": 100, "max_runtime_seconds": 10, "max_candidate_configurations": 3}
    limits.update(overrides)
    return limits


def _fixture(tmp_path: Path) -> tuple[Ledger, dict, list[dict]]:
    root = tmp_path / "documents"
    root.mkdir()
    (root / "receipt-a.txt").write_text("receipt", encoding="utf-8")
    (root / "receipt-b.txt").write_text("receipt", encoding="utf-8")
    (root / "tax-a.txt").write_text("tax", encoding="utf-8")
    (root / "tax-b.txt").write_text("tax other", encoding="utf-8")
    ledger = Ledger(tmp_path / "state" / "ledger.sqlite3")
    scan = scan_root(ledger, root, hash_all=True)
    rows = [dict(row) for row in ledger.connection.execute("SELECT * FROM files WHERE status='active' ORDER BY relative_path")]
    selection = create_selection(ledger, file_ids=[row["file_id"] for row in rows], query={"type": "fixture"}, root_id=scan["root_id"])
    return ledger, selection, rows


def test_cluster_exact_is_immutable_reused_and_exports_no_vectors(tmp_path: Path) -> None:
    ledger, selection, rows = _fixture(tmp_path)
    try:
        assert SCHEMA_VERSION == 20
        spec = {"schema_version": 1, "selection_id": selection["selection_id"], "algorithm": "exact_components",
                "signals": [{"kind": "exact-content"}], "limits": _limits()}
        first = run_cluster(ledger, spec)
        repeated = run_cluster(ledger, spec)
        assert repeated["reused"] is True
        assert first["summary"]["group_count"] == 1
        group = ledger.connection.execute("SELECT cluster_group_id FROM cluster_groups WHERE cluster_run_id=?", (first["cluster_run_id"],)).fetchone()["cluster_group_id"]
        selected = cluster_selection(ledger, first["cluster_run_id"], group_ids=[group])
        assert selected["selection"]["count"] == 2
        shadow = compile_organization_spec(
            ledger,
            {"schema_version": 1, "selection_id": selected["selection"]["selection_id"],
             "rules": [{"when": [], "action": "move", "destination_folder": "Cluster Review"}]},
            persist_proposal=False,
        )
        assert shadow["proposal"] is None and shadow["operation_count"] == 2
        bounded = cluster_summary(ledger, first["cluster_run_id"], limit=1, max_bytes=4096)
        assert bounded["items"][0]["group_kind"] == "exact"
        exported = tmp_path / "cluster-ledger.json"
        export_ledger(ledger, exported)
        payload = json.loads(exported.read_text(encoding="utf-8"))
        assert payload["tables"]["cluster_runs"]
        assert "vector_artifacts" not in payload["tables"]
        assert doctor(ledger, verify_paths=False)["ok"] is True
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            ledger.connection.execute("UPDATE cluster_runs SET state='failed' WHERE cluster_run_id=?", (first["cluster_run_id"],))
        ledger.connection.rollback()
        second = run_cluster(ledger, {**spec, "seed": 1})
        with pytest.raises(sqlite3.IntegrityError, match="group must belong"):
            ledger.connection.execute(
                """INSERT INTO cluster_memberships(cluster_membership_id, cluster_run_id, cluster_group_id, file_id,
                   state, confidence, signals_json, explanation_json, created_at)
                   VALUES(?, ?, ?, ?, 'member', 1.0, '{}', '{}', ?)""",
                (str(uuid.uuid4()), second["cluster_run_id"], group, rows[0]["file_id"], utc_now()),
            )
    finally:
        ledger.close()


def test_vector_compare_interpretation_and_revision_keep_base_history(tmp_path: Path) -> None:
    ledger, selection, rows = _fixture(tmp_path)
    try:
        vectors = {
            rows[0]["file_id"]: [1.0, 0.0], rows[1]["file_id"]: [1.0, 0.0],
            rows[2]["file_id"]: [0.0, 1.0], rows[3]["file_id"]: [0.0, 1.0],
        }
        release = _register_vectors(ledger, vectors)
        base = {"schema_version": 1, "selection_id": selection["selection_id"], "algorithm": "vector_communities",
                "signals": [{"kind": "vector", "release_id": release["release_id"], "vector_kind": "embedding.text"}],
                "parameters": {"cosine_threshold": 0.95, "min_cluster_size": 2}, "seed": 9, "limits": _limits()}
        result = run_cluster(ledger, base)
        assert result["summary"]["group_count"] == 2
        comparison = cluster_compare(ledger, {"candidates": [base, {**base, "parameters": {"cosine_threshold": 0.75, "min_cluster_size": 2}}]})
        assert comparison["candidate_count"] == 2
        assert [candidate["configuration_stability"]["value"] for candidate in comparison["candidates"]] == [1.0, 1.0]
        visual = register_model_release(
            ledger,
            {"provider_id": "cluster-fixture", "name": "cluster-visual", "version": "1",
             "model_id": "cluster-visual", "revision": "1", "config": {"dimensions": 2, "normalization": "l2"}},
        )
        provider_config = json.loads(ledger.connection.execute("SELECT config_json FROM providers WHERE provider_id='cluster-fixture'").fetchone()["config_json"])
        for row in rows:
            artifact_id = put_artifact(
                ledger, file_id=row["file_id"], kind="embedding.visual", provider="cluster-fixture",
                provider_release_id=visual["provider_release_id"], model="cluster-visual", version="1",
                payload={"dimensions": 2, "dtype": "float32", "normalization": "l2"}, config=provider_config,
                content_scope=True, result_hash=f"visual:{row['file_id']}",
            )
            ledger.connection.execute(
                """INSERT INTO vector_artifacts(vector_id, artifact_id, dims, dtype, normalization, vector_blob, created_at)
                   VALUES(?, ?, 2, 'float32', 'l2', ?, ?)""",
                (str(uuid.uuid4()), artifact_id, array("f", vectors[row["file_id"]]).tobytes(), utc_now()),
            )
        ledger.connection.commit()
        fused = run_cluster(
            ledger,
            {"schema_version": 1, "selection_id": selection["selection_id"], "algorithm": "late_fusion",
             "signals": [
                 {"kind": "vector", "release_id": release["release_id"], "vector_kind": "embedding.text", "weight": 0.5},
                 {"kind": "vector", "release_id": visual["release_id"], "vector_kind": "embedding.visual", "weight": 0.5},
             ], "parameters": {"cosine_threshold": 0.95, "fusion_threshold": 0.95}, "limits": _limits(max_comparisons=20)},
        )
        assert fused["summary"]["group_count"] == 2
        group_rows = ledger.connection.execute("SELECT cluster_group_id FROM cluster_groups WHERE cluster_run_id=? ORDER BY ordinal", (result["cluster_run_id"],)).fetchall()
        supporting_file_id = ledger.connection.execute(
            "SELECT file_id FROM cluster_memberships WHERE cluster_group_id=? ORDER BY file_id LIMIT 1",
            (group_rows[0]["cluster_group_id"],),
        ).fetchone()["file_id"]
        suggested = import_cluster_interpretation(
            ledger,
            {"schema_version": 1, "cluster_run_id": result["cluster_run_id"], "cluster_group_id": group_rows[0]["cluster_group_id"],
             "authority": "agent-suggested", "actor": "fixture-agent", "provider": "external-agent", "model": "fixture", "version": "1", "label": "receipts", "labelability": "supported", "organization_utility": "supported", "supporting_file_ids": [supporting_file_id]},
        )
        confirmed = import_cluster_interpretation(
            ledger,
            {"schema_version": 1, "cluster_run_id": result["cluster_run_id"], "cluster_group_id": group_rows[0]["cluster_group_id"],
             "authority": "owner-confirmed", "actor": "owner", "label": "Receipts", "supersedes_interpretation_id": suggested["cluster_interpretation_id"]},
        )
        assert confirmed["authority"] == "owner-confirmed"
        revised = import_cluster_revision(
            ledger,
            {"schema_version": 1, "base_cluster_run_id": result["cluster_run_id"], "authority": "owner-confirmed", "actor": "owner",
             "operations": [{"kind": "merge", "group_ids": [row["cluster_group_id"] for row in group_rows]}]},
        )
        assert revised["derived_cluster_run_id"] != result["cluster_run_id"]
        assert ledger.connection.execute("SELECT COUNT(*) FROM cluster_memberships WHERE cluster_run_id=?", (result["cluster_run_id"],)).fetchone()[0] == 4
        shown = cluster_show(ledger, result["cluster_run_id"], cluster_group_id=group_rows[0]["cluster_group_id"], max_bytes=4096)
        assert shown["interpretations"][0]["label"] == "Receipts"
        relabeled = import_cluster_revision(
            ledger,
            {"schema_version": 1, "base_cluster_run_id": result["cluster_run_id"], "authority": "owner-confirmed", "actor": "owner",
             "operations": [{"kind": "relabel", "group_id": group_rows[0]["cluster_group_id"], "label": "Paid receipts"}]},
        )
        summary = cluster_summary(ledger, relabeled["derived_cluster_run_id"], max_bytes=4096)
        assert summary["items"][0]["label"] == "Paid receipts"
        assert summary["items"][0]["cohesion"] is None
        assert summary["items"][0]["base_interpretations"][0]["label"] == "Receipts"
        assert summary["validation"]["cohesion"] == {"applicability": "inapplicable", "value": None}
        assert summary["measurements"]["similarity_computation"] == "not-run"
    finally:
        ledger.close()


def test_cluster_refuses_vector_budget_before_any_run_persists(tmp_path: Path) -> None:
    ledger, selection, rows = _fixture(tmp_path)
    try:
        release = _register_vectors(ledger, {row["file_id"]: [1.0, 0.0] for row in rows})
        spec = {"schema_version": 1, "selection_id": selection["selection_id"], "algorithm": "vector_communities",
                "signals": [{"kind": "vector", "release_id": release["release_id"], "vector_kind": "embedding.text"}], "limits": _limits(max_comparisons=1)}
        with pytest.raises(ValueError, match="comparisons"):
            run_cluster(ledger, spec)
        assert ledger.connection.execute("SELECT COUNT(*) FROM cluster_runs").fetchone()[0] == 0
    finally:
        ledger.close()


def test_cluster_spec_missing_or_malformed_limits_fail_as_contract_errors_without_a_run(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    ledger, selection, _ = _fixture(tmp_path)
    try:
        base = {"schema_version": 1, "selection_id": selection["selection_id"], "algorithm": "exact_components",
                "signals": [{"kind": "exact-content"}], "limits": _limits()}
        missing = {**base, "limits": {key: value for key, value in _limits().items() if key != "max_candidate_configurations"}}
        with pytest.raises(ValueError, match="cluster-spec contract invalid at limits: .*max_candidate_configurations"):
            validate_cluster_spec(missing)
        malformed = {**base, "limits": {**_limits(), "max_candidate_configurations": "three"}}
        with pytest.raises(ValueError, match="cluster-spec contract invalid at limits.max_candidate_configurations"):
            run_cluster(ledger, malformed)
        assert ledger.connection.execute("SELECT COUNT(*) FROM cluster_runs").fetchone()[0] == 0
        source = tmp_path / "malformed-cluster-spec.json"
        source.write_text(json.dumps(missing), encoding="utf-8")
        with pytest.raises(SystemExit) as exit_info:
            cli_main(["--state-dir", str(tmp_path / "cli-state"), "cluster-run", str(source)])
        assert exit_info.value.code == 2
        stderr = capsys.readouterr().err
        assert "Traceback" not in stderr
        assert json.loads(stderr)["error"].startswith("cluster-spec contract invalid at limits:")
    finally:
        ledger.close()


def test_cluster_spec_persists_owner_preferences_and_compare_honors_requested_granularity(tmp_path: Path) -> None:
    ledger, selection, rows = _fixture(tmp_path)
    try:
        release = _register_vectors(ledger, {row["file_id"]: [1.0, 0.0] if index < 2 else [0.0, 1.0] for index, row in enumerate(rows)})
        common = {"schema_version": 1, "selection_id": selection["selection_id"], "algorithm": "vector_communities",
                  "signals": [{"kind": "vector", "release_id": release["release_id"], "vector_kind": "embedding.text"}],
                  "objective": "prepare useful review groups", "signal_preferences": ["text", "metadata"],
                  "ambiguity_policy": "surface", "limits": _limits()}
        broad = {**common, "granularity": "broad", "parameters": {"cosine_threshold": 0.0}}
        balanced = {**common, "granularity_preference": "balanced", "parameters": {"cosine_threshold": 0.95}}
        comparison = cluster_compare(ledger, {"granularity_preference": "balanced", "candidates": [broad, balanced]})
        assert comparison["recommended_cluster_run_id"] == comparison["candidates"][1]["cluster_run_id"]
        assert comparison["candidates"][1]["granularity_match"] is True
        spec_json = json.loads(ledger.connection.execute(
            "SELECT spec_json FROM cluster_runs WHERE cluster_run_id=?", (comparison["candidates"][1]["cluster_run_id"],)
        ).fetchone()["spec_json"])
        assert spec_json["objective"] == "prepare useful review groups"
        assert spec_json["granularity_preference"] == "balanced"
        assert spec_json["signal_preferences"] == ["metadata", "text"]
        assert spec_json["ambiguity_preference"] == "surface"
    finally:
        ledger.close()


def test_cluster_aggregates_current_segment_vectors_without_persisting_centroids(tmp_path: Path) -> None:
    ledger, selection, rows = _fixture(tmp_path)
    try:
        segments = {
            rows[0]["file_id"]: [[1.0, 0.0], [1.0, 0.0]],
            rows[1]["file_id"]: [[1.0, 0.0], [1.0, 0.0]],
            rows[2]["file_id"]: [[0.0, 1.0], [0.0, 1.0]],
            rows[3]["file_id"]: [[0.0, 1.0], [0.0, 1.0]],
        }
        release = _register_segment_vectors(ledger, segments)
        spec = {
            "schema_version": 1, "selection_id": selection["selection_id"], "algorithm": "vector_communities",
            "signals": [{"kind": "vector", "release_id": release["release_id"], "vector_kind": "embedding.text.segment"}],
            "parameters": {"cosine_threshold": 0.95}, "limits": _limits(max_vector_bytes=64),
        }
        result = run_cluster(ledger, spec)
        assert result["summary"]["group_count"] == 2
        binding = json.loads(ledger.connection.execute(
            "SELECT signal_bindings_json FROM cluster_runs WHERE cluster_run_id=?", (result["cluster_run_id"],)
        ).fetchone()["signal_bindings_json"])["signals"][0]
        assert binding["aggregation"]["kind"] == "l2_normalized_mean_centroid"
        assert binding["segment_count"] == 8 and binding["vector_bytes"] == 64
        assert all(entry["artifact_id"] and len(entry["segment_inputs"]) == 2 for entry in binding["artifact_inputs"])
        assert "vector_blob" not in canonical_json(binding)
        assert result["summary"]["measurements"]["segment_vector_count"] == 8
        with pytest.raises(ValueError, match="vector bytes"):
            run_cluster(ledger, {**spec, "seed": 1, "limits": _limits(max_vector_bytes=63)})
        assert ledger.connection.execute("SELECT COUNT(*) FROM cluster_runs").fetchone()[0] == 1
    finally:
        ledger.close()


def test_cluster_compare_reports_changed_noise_in_membership_stability(tmp_path: Path) -> None:
    ledger, selection, rows = _fixture(tmp_path)
    try:
        release = _register_vectors(ledger, {
            rows[0]["file_id"]: [1.0, 0.0], rows[1]["file_id"]: [1.0, 0.0],
            rows[2]["file_id"]: [0.0, 1.0], rows[3]["file_id"]: [0.0, 1.0],
        })
        signal = [{"kind": "vector", "release_id": release["release_id"], "vector_kind": "embedding.text"}]
        comparison = cluster_compare(ledger, {"candidates": [
            {"schema_version": 1, "selection_id": selection["selection_id"], "algorithm": "vector_communities", "signals": signal, "parameters": {"cosine_threshold": 0.95}, "limits": _limits()},
            {"schema_version": 1, "selection_id": selection["selection_id"], "algorithm": "vector_density", "signals": signal, "parameters": {"cosine_threshold": 0.95, "min_cluster_size": 3}, "limits": _limits()},
        ]})
        stability = comparison["candidates"][0]["configuration_stability"]
        assert stability["applicability"] == "applicable"
        assert stability["value"] < 1.0
        assert stability["comparisons"][0]["details"]["state_agreement"] == 0.0
    finally:
        ledger.close()


def test_near_components_use_only_current_verified_perceptual_relationships(tmp_path: Path) -> None:
    ledger, selection, rows = _fixture(tmp_path)
    try:
        artifacts = []
        for row, value in ((rows[2], "0" * 16), (rows[3], "0" * 15 + "1")):
            artifacts.append(put_artifact(
                ledger, file_id=row["file_id"], kind="media.perceptual-hash", provider="pfi-perceptual-hash",
                model="dhash+phash", version="1", payload={"phash": value, "dhash": value}, content_scope=True,
            ))
        ledger.connection.commit()
        add_relationship(
            ledger, source_file_id=rows[3]["file_id"], target_file_id=rows[2]["file_id"],
            relation_type="near-visual-duplicate-of", authority="inferred", provider="pfi-perceptual-hash",
            model="dhash+phash", version="1", confidence=0.98, payload={
                "phash_distance": 1, "dhash_distance": 1, "thresholds": {"phash": 10, "dhash": 10},
                "source_artifact_id": artifacts[1], "target_artifact_id": artifacts[0],
            },
        )
        result = run_cluster(
            ledger,
            {"schema_version": 1, "selection_id": selection["selection_id"], "algorithm": "near_components",
             "signals": [{"kind": "near-visual"}], "limits": _limits()},
        )
        group = ledger.connection.execute("SELECT member_count FROM cluster_groups WHERE cluster_run_id=?", (result["cluster_run_id"],)).fetchone()
        assert group["member_count"] == 2
    finally:
        ledger.close()
