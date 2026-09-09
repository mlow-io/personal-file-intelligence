"""Disposable end-to-end Case/review acceptance with no filesystem authority."""

from __future__ import annotations

from array import array
import hashlib
from pathlib import Path
import sys
import uuid

from pfi.cases import case_summary, create_case, link_case_object, set_case_status
from pfi.clusters import (
    cluster_compare,
    cluster_selection,
    cluster_show,
    cluster_summary,
    import_cluster_interpretation,
    import_cluster_revision,
    run_cluster,
)
from pfi.db import Ledger
from pfi.evaluation import register_model_release
from pfi.evidence import put_artifact
from pfi.inspections import append_inspection_attempt
from pfi.jobs import register_provider
from pfi.outcomes import case_outcomes, record_case_outcome
from pfi.reviews import create_review_item, decide_review_item, review_inbox
from pfi.scanner import scan_root
from pfi.search import create_selection, selection_details
from pfi.specs import compile_organization_spec
from pfi.util import utc_now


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


def _register_text_vectors(ledger: Ledger, file_vectors: dict[str, list[float]]) -> dict:
    dims = len(next(iter(file_vectors.values())))
    provider_config = {"command": [sys.executable, "-c", "raise SystemExit(0)"], "fixture": "cluster"}
    provider = register_provider(
        ledger,
        {
            "schema_version": 1,
            "provider_id": "cluster-fixture",
            "adapter": "command-json",
            "capabilities": [{"kind": "embedding.text"}],
            "config": provider_config,
        },
    )
    release = register_model_release(
        ledger,
        {
            "provider_id": "cluster-fixture",
            "name": "cluster-fixture",
            "version": "1",
            "model_id": "cluster-fixture",
            "revision": "1",
            "config": {"dimensions": dims, "normalization": "l2"},
        },
    )
    for file_id, vector in file_vectors.items():
        artifact_id = put_artifact(
            ledger,
            file_id=file_id,
            kind="embedding.text",
            provider="cluster-fixture",
            provider_release_id=provider["provider_release_id"],
            model="cluster-fixture",
            version="1",
            payload={"dimensions": dims, "dtype": "float32", "normalization": "l2"},
            config=provider_config,
            content_scope=True,
            result_hash=f"cluster-vector:{file_id}:{vector}",
        )
        ledger.connection.execute(
            """
            INSERT INTO vector_artifacts(vector_id, artifact_id, dims, dtype, normalization, vector_blob, created_at)
            VALUES(?, ?, ?, 'float32', 'l2', ?, ?)
            """,
            (str(uuid.uuid4()), artifact_id, dims, array("f", vector).tobytes(), utc_now()),
        )
    ledger.connection.commit()
    return release


def test_deterministic_mixed_document_case_review_cluster_acceptance(tmp_path: Path) -> None:
    root = tmp_path / "mixed-source"
    root.mkdir()
    # 1. Exact duplicate document pair
    (root / "exact-copy-a.txt").write_text("Invoice 1001: consulting services rendered in full\n", encoding="utf-8")
    (root / "exact-copy-b.txt").write_text("Invoice 1001: consulting services rendered in full\n", encoding="utf-8")
    # 2. Topical pair represented through deterministic pinned text vectors
    (root / "topic-a.txt").write_text("Project Apollo lunar module guidance computer specification\n", encoding="utf-8")
    (root / "topic-b.txt").write_text("Project Apollo descent trajectory control dynamics\n", encoding="utf-8")
    # 3. Deliberately ambiguous boundary document
    (root / "boundary.txt").write_text("General flight guidance overview notes and mission observations\n", encoding="utf-8")
    # 4. Unrelated outlier
    (root / "outlier.txt").write_text("Heirloom tomato planting and composting guide\n", encoding="utf-8")

    before = _digest_tree(root)

    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        case = create_case(
            ledger,
            {
                "schema_version": 1,
                "objective": "Review mixed-document groups, isolate ambiguous boundary files, and plan shadow organization without mutation.",
                "operating_mode": "read_only",
                "constraints": {"max_roots": 1, "stop_before": "proposal"},
                "roots": [str(root)],
                "actor": "owner-fixture",
            },
        )
        scan = scan_root(ledger, root, hash_all=True)
        link_case_object(ledger, case["case_id"], link_type="root", target_id=scan["root_id"])

        file_rows = {
            row["relative_path"]: row
            for row in ledger.connection.execute(
                "SELECT * FROM files WHERE root_id=? AND status='active' ORDER BY relative_path",
                (scan["root_id"],),
            ).fetchall()
        }
        assert len(file_rows) == 6
        assert file_rows["exact-copy-a.txt"]["content_sha256"] == file_rows["exact-copy-b.txt"]["content_sha256"]
        assert file_rows["topic-a.txt"]["content_sha256"] != file_rows["topic-b.txt"]["content_sha256"]
        assert len({file_rows[p]["content_sha256"] for p in file_rows}) == 5

        selection = create_selection(
            ledger,
            file_ids=[row["file_id"] for row in file_rows.values()],
            query={"reason": "mixed-document case review"},
            root_id=scan["root_id"],
        )
        link_case_object(ledger, case["case_id"], link_type="selection", target_id=selection["selection_id"])

        # Pinned 5D unit text vectors:
        # - exact pair share unit vector along dimension 2 (cosine = 1.0)
        # - topic pair have cosine = 0.92
        # - boundary has cosine = 0.72 with topic-a and 0.6624 with topic-b (0.0 with exact & outlier)
        # - outlier is orthogonal unit vector along dimension 3 (cosine = 0.0 with all)
        vectors = {
            file_rows["exact-copy-a.txt"]["file_id"]: [0.0, 0.0, 1.0, 0.0, 0.0],
            file_rows["exact-copy-b.txt"]["file_id"]: [0.0, 0.0, 1.0, 0.0, 0.0],
            file_rows["topic-a.txt"]["file_id"]: [1.0, 0.0, 0.0, 0.0, 0.0],
            file_rows["topic-b.txt"]["file_id"]: [0.92, 0.39191835884530846, 0.0, 0.0, 0.0],
            file_rows["boundary.txt"]["file_id"]: [0.72, 0.0, 0.0, 0.0, 0.693974062916198],
            file_rows["outlier.txt"]["file_id"]: [0.0, 0.0, 0.0, 1.0, 0.0],
        }
        release = _register_text_vectors(ledger, vectors)

        limits = {
            "max_items": 20,
            "max_vector_bytes": 4096,
            "max_neighbors": 5,
            "max_comparisons": 100,
            "max_runtime_seconds": 10,
            "max_candidate_configurations": 3,
        }
        common_spec = {
            "schema_version": 1,
            "selection_id": selection["selection_id"],
            "algorithm": "vector_communities",
            "signals": [{"kind": "vector", "release_id": release["release_id"], "vector_kind": "embedding.text"}],
            "objective": "Compare mixed-document cluster configurations to isolate ambiguous boundary items.",
            "outlier_policy": "noise",
            "limits": limits,
        }
        broad_spec = {
            **common_spec,
            "granularity_preference": "broad",
            "parameters": {"cosine_threshold": 0.65, "min_cluster_size": 2},
        }
        balanced_spec = {
            **common_spec,
            "granularity_preference": "balanced",
            "parameters": {"cosine_threshold": 0.75, "min_cluster_size": 2},
        }
        fine_spec = {
            **common_spec,
            "granularity_preference": "fine",
            "parameters": {"cosine_threshold": 0.95, "min_cluster_size": 2},
        }

        # Compare exactly three declared configurations: broad, balanced, and fine
        comparison = cluster_compare(
            ledger,
            {
                "granularity_preference": "balanced",
                "candidates": [broad_spec, balanced_spec, fine_spec],
            },
        )
        assert comparison["candidate_count"] == 3
        assert comparison["selection_id"] == selection["selection_id"]
        assert comparison["recommended_cluster_run_id"] == comparison["candidates"][1]["cluster_run_id"]
        assert comparison["candidates"][1]["granularity_match"] is True

        # Prove expected memberships/noise and boundary ambiguity deterministically:
        # Broad: threshold 0.65 includes boundary with topical pair (size 3) + exact pair (size 2); outlier is noise
        broad_run_id = comparison["candidates"][0]["cluster_run_id"]
        broad_summary = cluster_summary(ledger, broad_run_id)
        assert broad_summary["group_count"] == 2
        assert broad_summary["clustered_item_count"] == 5
        assert broad_summary["noise_item_count"] == 1
        broad_noise = cluster_selection(ledger, broad_run_id, mode="noise")
        assert broad_noise["selection"]["count"] == 1
        broad_noise_details = selection_details(ledger, broad_noise["selection"]["selection_id"])
        assert broad_noise_details["items"][0]["file_id"] == file_rows["outlier.txt"]["file_id"]
        three_member_summary = next(item for item in broad_summary["items"] if item["member_count"] == 3)
        assert file_rows["boundary.txt"]["file_id"] in three_member_summary["boundary_file_ids"]

        # Balanced: threshold 0.75 clusters exact pair (size 2) and topic pair (size 2); leaves boundary and outlier as noise
        balanced_run_id = comparison["candidates"][1]["cluster_run_id"]
        link_case_object(ledger, case["case_id"], link_type="cluster-run", target_id=balanced_run_id)
        balanced_summary = cluster_summary(ledger, balanced_run_id)
        assert balanced_summary["group_count"] == 2
        assert balanced_summary["clustered_item_count"] == 4
        assert balanced_summary["noise_item_count"] == 2
        balanced_noise = cluster_selection(ledger, balanced_run_id, mode="noise")
        assert balanced_noise["selection"]["count"] == 2
        balanced_noise_details = selection_details(ledger, balanced_noise["selection"]["selection_id"])
        balanced_noise_ids = {item["file_id"] for item in balanced_noise_details["items"]}
        assert balanced_noise_ids == {
            file_rows["boundary.txt"]["file_id"],
            file_rows["outlier.txt"]["file_id"],
        }

        # Fine: threshold 0.95 clusters only exact pair (size 2); topic pair, boundary, and outlier are all noise (4)
        fine_run_id = comparison["candidates"][2]["cluster_run_id"]
        fine_summary = cluster_summary(ledger, fine_run_id)
        assert fine_summary["group_count"] == 1
        assert fine_summary["clustered_item_count"] == 2
        assert fine_summary["noise_item_count"] == 4
        fine_group = cluster_show(
            ledger, fine_run_id, cluster_group_id=fine_summary["items"][0]["cluster_group_id"], max_bytes=4096
        )
        assert {item["file_id"] for item in fine_group["items"]} == {
            file_rows["exact-copy-a.txt"]["file_id"],
            file_rows["exact-copy-b.txt"]["file_id"],
        }

        # Identify balanced groups
        balanced_groups = [
            cluster_show(ledger, balanced_run_id, cluster_group_id=g["cluster_group_id"], max_bytes=4096)
            for g in balanced_summary["items"]
        ]
        exact_group = next(
            g for g in balanced_groups
            if {item["file_id"] for item in g["items"]} == {
                file_rows["exact-copy-a.txt"]["file_id"],
                file_rows["exact-copy-b.txt"]["file_id"],
            }
        )
        topic_group = next(
            g for g in balanced_groups
            if {item["file_id"] for item in g["items"]} == {
                file_rows["topic-a.txt"]["file_id"],
                file_rows["topic-b.txt"]["file_id"],
            }
        )

        # Persist agent-suggested label, then owner-confirmed label, then an immutable revision
        suggested = import_cluster_interpretation(
            ledger,
            {
                "schema_version": 1,
                "cluster_run_id": balanced_run_id,
                "cluster_group_id": topic_group["cluster_group_id"],
                "authority": "agent-suggested",
                "actor": "agent:fixture",
                "provider": "external-agent",
                "model": "fixture-model",
                "version": "1",
                "label": "Apollo flight control",
                "labelability": "supported",
                "organization_utility": "supported",
                "supporting_file_ids": [file_rows["topic-a.txt"]["file_id"]],
            },
        )
        confirmed = import_cluster_interpretation(
            ledger,
            {
                "schema_version": 1,
                "cluster_run_id": balanced_run_id,
                "cluster_group_id": topic_group["cluster_group_id"],
                "authority": "owner-confirmed",
                "actor": "owner-fixture",
                "label": "Project Apollo flight documentation",
                "supersedes_interpretation_id": suggested["cluster_interpretation_id"],
            },
        )
        revision = import_cluster_revision(
            ledger,
            {
                "schema_version": 1,
                "base_cluster_run_id": balanced_run_id,
                "authority": "owner-confirmed",
                "actor": "owner-fixture",
                "operations": [
                    {
                        "kind": "relabel",
                        "group_id": topic_group["cluster_group_id"],
                        "label": "Reviewed Project Apollo flight documentation",
                    }
                ],
            },
        )
        # Base cluster run is never altered
        assert revision["derived_cluster_run_id"] != balanced_run_id
        base_shown = cluster_show(ledger, balanced_run_id, cluster_group_id=topic_group["cluster_group_id"], max_bytes=4096)
        assert base_shown["interpretations"][0]["label"] == "Project Apollo flight documentation"
        assert base_shown["interpretations"][0]["authority"] == "owner-confirmed"
        derived_summary = cluster_summary(ledger, revision["derived_cluster_run_id"], max_bytes=4096)
        assert any(item["label"] == "Reviewed Project Apollo flight documentation" for item in derived_summary["items"])

        # Create one bounded enrichment-request review item only for the boundary document
        review = create_review_item(
            ledger,
            case["case_id"],
            {
                "schema_version": 1,
                "review_kind": "enrichment-request",
                "subject": {"kind": "file", "handle": file_rows["boundary.txt"]["file_id"]},
                "reason": "Boundary document has ambiguous cluster membership between topical group and noise.",
                "requested_action": "enrich",
                "priority": "normal",
                "evidence": {
                    "summary": "Document was clustered in broad configuration but excluded as noise under balanced threshold.",
                    "handles": [
                        {"kind": "cluster-run", "handle": balanced_run_id},
                        {"kind": "file", "handle": file_rows["boundary.txt"]["file_id"]},
                    ],
                },
                "actor": "agent:fixture",
            },
        )
        inbox = review_inbox(ledger, case["case_id"], include_terminal=False)
        assert len(inbox["items"]) == 1
        assert inbox["items"][0]["review_item_id"] == review["review_item_id"]
        assert inbox["items"][0]["review_kind"] == "enrichment-request"
        assert inbox["items"][0]["subject"]["handle"] == file_rows["boundary.txt"]["file_id"]

        decision = decide_review_item(
            ledger,
            review["review_item_id"],
            {
                "schema_version": 1,
                "disposition": "resolved",
                "actor": "owner-fixture",
                "rationale": "Queue boundary document for targeted sub-agent review before any organization.",
                "outcome": {"summary": "Enrichment request queued; no source mutation authorized."},
            },
        )
        assert decision["disposition"] == "resolved"

        # Compile a cluster-backed immutable selection for useful groups (exact pair + topical pair)
        useful_selection = cluster_selection(
            ledger,
            balanced_run_id,
            group_ids=[exact_group["cluster_group_id"], topic_group["cluster_group_id"]],
        )
        link_case_object(
            ledger,
            case["case_id"],
            link_type="selection",
            target_id=useful_selection["selection"]["selection_id"],
        )
        assert useful_selection["selection"]["count"] == 4
        useful_details = selection_details(ledger, useful_selection["selection"]["selection_id"])
        useful_file_ids = {item["file_id"] for item in useful_details["items"]}
        assert useful_file_ids == {
            file_rows["exact-copy-a.txt"]["file_id"],
            file_rows["exact-copy-b.txt"]["file_id"],
            file_rows["topic-a.txt"]["file_id"],
            file_rows["topic-b.txt"]["file_id"],
        }

        # Compile a shadow-only organization plan
        shadow = compile_organization_spec(
            ledger,
            {
                "schema_version": 1,
                "selection_id": useful_selection["selection"]["selection_id"],
                "rules": [
                    {
                        "when": [],
                        "action": "move",
                        "destination_folder": "Organized Documents",
                    }
                ],
            },
            persist_proposal=False,
        )
        assert shadow["proposal"] is None
        assert shadow["operation_count"] == 4
        assert len(shadow["operations"]) == 4

        # Record case outcome receipt
        set_case_status(ledger, case["case_id"], "completed", reason="mixed-document review acceptance complete")
        outcome = record_case_outcome(
            ledger,
            case["case_id"],
            {
                "schema_version": 1,
                "goal_status": "met",
                "summary": "Compared broad/balanced/fine clustering, labeled useful groups, requested enrichment for boundary document, and planned shadow organization with zero source mutation.",
                "actor": "agent:fixture",
                "work": [
                    {"state": "completed", "subject": {"kind": "review-item", "handle": review["review_item_id"]}},
                    {"state": "completed", "subject": {"kind": "cluster-run", "handle": balanced_run_id}},
                ],
                "source_changes": [{"state": "unchanged", "subject": {"kind": "root", "handle": scan["root_id"]}}],
                "impacts": [
                    {
                        "state": "current",
                        "subject": {"kind": "cluster-run", "handle": balanced_run_id},
                        "reason": "No source or evidence identity changed.",
                        "recompute": "none",
                    },
                ],
                "resource_savings": {
                    "summary": "Reused 4-item cluster-backed selection for shadow planning.",
                    "reused_item_count": 4,
                },
            },
        )
        assert case_outcomes(ledger, case["case_id"])["items"][0]["case_outcome_id"] == outcome["case_outcome_id"]
        assert case_summary(ledger, case["case_id"])["status"] == "completed"

        # Assert zero approvals, transactions, operations, and source mutation
        for table in ("proposals", "capability_approvals", "transactions", "operations"):
            assert ledger.connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0

    assert _digest_tree(root) == before
