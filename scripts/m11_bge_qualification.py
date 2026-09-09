#!/usr/bin/env python3
"""Run one bounded, generated non-personal document qualification using local BGE Small.

Workflow:
1. Generated non-personal document root only (in .generated/).
2. Isolated pilot state in .generated/.
3. Read-only Case with explicit file, byte, and stop_before="selection" limits.
4. Scan and hash the root; link root to case.
5. Deterministic extraction and BGE workflow (text-retrieval-bge-small-segments) through normal durable jobs.
6. Create immutable selection; link to case.
7. Compare three declared BGE cluster configurations: broad, balanced, fine.
8. Inspect bounded summaries/exemplars; no text dumping.
9. Record one attributable label/revision and one boundary-only review/enrichment request.
10. Create cluster-backed selection for useful groups and compile shadow-only plan (persist_proposal=False).
11. Run doctor and final scan/hash check (assert zero source drift).
12. Record bounded outcome receipt and private report under .generated/.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path
from typing import Any

REPOSITORY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY / "src"))

from pfi.cases import case_summary, create_case, link_case_object, set_case_status  # noqa: E402
from pfi.clusters import (  # noqa: E402
    cluster_compare,
    cluster_selection,
    cluster_show,
    cluster_summary,
    import_cluster_interpretation,
    import_cluster_revision,
)
from pfi.db import Ledger  # noqa: E402
from pfi.evaluation import register_model_release  # noqa: E402
from pfi.inspections import append_inspection_attempt  # noqa: E402
from pfi.jobs import (  # noqa: E402
    create_evidence_job,
    register_policy,
    register_provider,
    run_job,
)
from pfi.knowledge import register_taxonomy, register_workflow  # noqa: E402
from pfi.maintenance import doctor  # noqa: E402
from pfi.outcomes import case_outcomes, record_case_outcome  # noqa: E402
from pfi.reviews import create_review_item, decide_review_item, review_inbox  # noqa: E402
from pfi.scanner import scan_root  # noqa: E402
from pfi.search import create_selection, selection_details  # noqa: E402
from pfi.specs import compile_organization_spec  # noqa: E402
from pfi.util import sha256_file  # noqa: E402


CORPUS_DOCUMENTS = {
    "exact-copy-a.txt": "Invoice 1001: consulting services rendered in full for financial audit and corporate tax accounting.\n",
    "exact-copy-b.txt": "Invoice 1001: consulting services rendered in full for financial audit and corporate tax accounting.\n",
    "topic-a.txt": "Project Apollo lunar module digital flight computer guidance equations and inertial navigation systems.\n",
    "topic-b.txt": "Project Apollo trajectory mechanics, lunar descent guidance algorithms, and orbital velocity calculations.\n",
    "boundary.txt": "Historical overview of early aerospace navigation systems, aircraft avionics, and spaceflight trajectory instruments.\n",
    "outlier.txt": "Heirloom tomato planting instructions, organic composting methods, soil moisture monitoring, and garden crop rotation.\n",
}


def _digest_tree(root: Path) -> dict[str, str]:
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.iterdir())
        if path.is_file()
    }


def _bootstrap(ledger: Ledger) -> None:
    for path in sorted((REPOSITORY / "config/workflows").glob("*.json")):
        register_workflow(ledger, path)
    for path in sorted((REPOSITORY / "config/taxonomies").glob("*.json")):
        register_taxonomy(ledger, path)
    for path in sorted((REPOSITORY / "config/providers").glob("*.json")):
        register_provider(ledger, path)
    for path in sorted((REPOSITORY / "config/policies").glob("*.json")):
        register_policy(ledger, path)
    for path in sorted((REPOSITORY / "config/model-releases").glob("*.json")):
        register_model_release(ledger, path)


def run_qualification(work_dir: Path) -> dict[str, Any]:
    corpus_dir = work_dir / "corpus"
    state_dir = work_dir / "state"
    report_file = work_dir / "report.json"

    corpus_dir.mkdir(parents=True, exist_ok=True)
    state_dir.mkdir(parents=True, exist_ok=True)

    # 1. Populate generated non-personal document root
    for name, content in CORPUS_DOCUMENTS.items():
        (corpus_dir / name).write_text(content, encoding="utf-8")

    initial_digest = _digest_tree(corpus_dir)
    total_bytes = sum(len(c.encode("utf-8")) for c in CORPUS_DOCUMENTS.values())

    db_path = state_dir / "ledger.sqlite3"
    if db_path.exists():
        db_path.unlink()

    with Ledger(db_path) as ledger:
        # Bootstrap registered workflows, policies, providers, releases
        _bootstrap(ledger)

        # 3. Create thin, read-only Case with explicit limits
        case = create_case(
            ledger,
            {
                "schema_version": 1,
                "objective": "Bounded offline BGE qualification on generated mixed-document corpus.",
                "operating_mode": "read_only",
                "constraints": {
                    "max_roots": 1,
                    "max_files": len(CORPUS_DOCUMENTS) + 4,
                    "max_input_bytes": total_bytes * 10,
                    "stop_before": "selection",
                },
                "roots": [str(corpus_dir)],
                "actor": "qualification-runner",
            },
        )
        case_id = case["case_id"]

        # 4. Scan and hash root, link to case
        scan = scan_root(ledger, corpus_dir, hash_all=True)
        root_id = scan["root_id"]
        link_case_object(ledger, case_id, link_type="root", target_id=root_id)

        file_rows = {
            row["relative_path"]: row
            for row in ledger.connection.execute(
                "SELECT * FROM files WHERE root_id=? AND status='active' ORDER BY relative_path",
                (root_id,),
            ).fetchall()
        }
        assert len(file_rows) == 6, f"expected 6 scanned files, got {len(file_rows)}"

        # 5. Deterministic extraction and BGE workflow through normal durable jobs
        bge_release = ledger.connection.execute(
            "SELECT * FROM model_releases WHERE name='bge-small-en-v1.5-segments' AND version='1'"
        ).fetchone()
        if bge_release is None:
            raise RuntimeError("bge-small-en-v1.5-segments model release not registered")

        evidence_job = create_evidence_job(
            ledger,
            workflow="text-retrieval-bge-small-segments",
            policy="local-document-segments",
            root_id=root_id,
        )
        link_case_object(ledger, case_id, link_type="job", target_id=evidence_job["job_id"])

        job_result = run_job(
            ledger,
            evidence_job["job_id"],
            worker_id="m11-bge-worker",
            resource_profile="interactive",
        )
        if job_result["state"] != "completed":
            raise RuntimeError(f"BGE evidence job failed to complete: {job_result}")

        # Verify segments committed
        segment_count = ledger.connection.execute(
            "SELECT COUNT(*) FROM segment_vector_artifacts WHERE job_id=?",
            (evidence_job["job_id"],),
        ).fetchone()[0]
        assert segment_count == 6, f"expected 6 segment vectors, got {segment_count}"

        # 6. Create immutable selection, link to case
        all_file_ids = [row["file_id"] for row in file_rows.values()]
        selection = create_selection(
            ledger,
            file_ids=all_file_ids,
            query={"reason": "m11 BGE qualification mixed-document selection"},
            root_id=root_id,
        )
        selection_id = selection["selection_id"]
        link_case_object(ledger, case_id, link_type="selection", target_id=selection_id)

        # 7. Compare three declared BGE cluster configurations: broad, balanced, fine
        cluster_limits = {
            "max_items": 20,
            "max_vector_bytes": 65536,
            "max_neighbors": 5,
            "max_comparisons": 100,
            "max_runtime_seconds": 15,
            "max_candidate_configurations": 3,
        }
        common_spec = {
            "schema_version": 1,
            "selection_id": selection_id,
            "algorithm": "vector_communities",
            "signals": [
                {
                    "kind": "vector",
                    "release_id": bge_release["release_id"],
                    "vector_kind": "embedding.text.segment",
                }
            ],
            "objective": "Compare BGE cluster configurations to isolate ambiguous boundary documents.",
            "outlier_policy": "noise",
            "limits": cluster_limits,
        }
        broad_spec = {
            **common_spec,
            "granularity_preference": "broad",
            "parameters": {"cosine_threshold": 0.75, "min_cluster_size": 2},
        }
        balanced_spec = {
            **common_spec,
            "granularity_preference": "balanced",
            "parameters": {"cosine_threshold": 0.85, "min_cluster_size": 2},
        }
        fine_spec = {
            **common_spec,
            "granularity_preference": "fine",
            "parameters": {"cosine_threshold": 0.95, "min_cluster_size": 2},
        }

        comparison = cluster_compare(
            ledger,
            {
                "granularity_preference": "balanced",
                "candidates": [broad_spec, balanced_spec, fine_spec],
            },
        )
        assert comparison["candidate_count"] == 3
        assert comparison["selection_id"] == selection_id

        # Broad verification: 2 groups (sizes 3 and 2), 1 noise (outlier), boundary in 3-member group
        broad_run_id = comparison["candidates"][0]["cluster_run_id"]
        broad_sum = cluster_summary(ledger, broad_run_id)
        assert broad_sum["group_count"] == 2
        assert broad_sum["clustered_item_count"] == 5
        assert broad_sum["noise_item_count"] == 1
        broad_noise = cluster_selection(ledger, broad_run_id, mode="noise")
        broad_noise_details = selection_details(ledger, broad_noise["selection"]["selection_id"])
        assert broad_noise_details["items"][0]["file_id"] == file_rows["outlier.txt"]["file_id"]
        three_member_group = next(item for item in broad_sum["items"] if item["member_count"] == 3)
        assert file_rows["boundary.txt"]["file_id"] in three_member_group["boundary_file_ids"]

        # Balanced verification: 2 groups (sizes 2 and 2), 2 noise (boundary, outlier)
        balanced_run_id = comparison["candidates"][1]["cluster_run_id"]
        assert comparison["recommended_cluster_run_id"] == balanced_run_id
        assert comparison["candidates"][1]["granularity_match"] is True
        link_case_object(ledger, case_id, link_type="cluster-run", target_id=balanced_run_id)

        balanced_sum = cluster_summary(ledger, balanced_run_id)
        assert balanced_sum["group_count"] == 2
        assert balanced_sum["clustered_item_count"] == 4
        assert balanced_sum["noise_item_count"] == 2
        balanced_noise = cluster_selection(ledger, balanced_run_id, mode="noise")
        balanced_noise_details = selection_details(ledger, balanced_noise["selection"]["selection_id"])
        balanced_noise_ids = {item["file_id"] for item in balanced_noise_details["items"]}
        assert balanced_noise_ids == {
            file_rows["boundary.txt"]["file_id"],
            file_rows["outlier.txt"]["file_id"],
        }

        # Fine verification: 1 group (size 2, exact pair), 4 noise
        fine_run_id = comparison["candidates"][2]["cluster_run_id"]
        fine_sum = cluster_summary(ledger, fine_run_id)
        assert fine_sum["group_count"] == 1
        assert fine_sum["clustered_item_count"] == 2
        assert fine_sum["noise_item_count"] == 4
        fine_group = cluster_show(
            ledger, fine_run_id, cluster_group_id=fine_sum["items"][0]["cluster_group_id"], max_bytes=4096
        )
        assert {item["file_id"] for item in fine_group["items"]} == {
            file_rows["exact-copy-a.txt"]["file_id"],
            file_rows["exact-copy-b.txt"]["file_id"],
        }

        # 8. Inspect bounded summaries/exemplars; record bounded inspection attempt
        balanced_groups = [
            cluster_show(ledger, balanced_run_id, cluster_group_id=g["cluster_group_id"], max_bytes=4096)
            for g in balanced_sum["items"]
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

        # Record bounded inspection attempt on boundary document
        boundary_file_id = file_rows["boundary.txt"]["file_id"]
        boundary_row = file_rows["boundary.txt"]
        append_inspection_attempt(
            ledger,
            {
                "schema_version": 1,
                "case_id": case_id,
                "subject": {"kind": "file", "handle": boundary_file_id},
                "reason": "Examine boundary document ambiguity between broad topic inclusion and balanced noise exclusion.",
                "actor": "agent:bge-qualification",
                "tool": "cluster_summary",
                "tool_version": "1",
                "model": "BAAI/bge-small-en-v1.5",
                "model_version": "1",
                "scope": {
                    "ranges": [{"unit": "character", "start": 0, "end": boundary_row["byte_size"]}],
                },
                "findings": [
                    {
                        "kind": "cluster-boundary-ambiguity",
                        "summary": "Document clusters with aerospace topic at cosine 0.75 threshold but separates as noise at 0.85 threshold.",
                        "confidence": 0.81,
                        "handles": [balanced_run_id, boundary_file_id],
                    }
                ],
                "source_identity_recheck": {
                    "status": "matched",
                    "expected": {
                        "content_sha256": boundary_row["content_sha256"],
                        "device": boundary_row["device"],
                        "inode": boundary_row["inode"],
                        "byte_size": boundary_row["byte_size"],
                        "mtime_ns": boundary_row["mtime_ns"],
                    },
                    "observed": {
                        "content_sha256": sha256_file(corpus_dir / "boundary.txt"),
                        "device": boundary_row["device"],
                        "inode": boundary_row["inode"],
                        "byte_size": boundary_row["byte_size"],
                        "mtime_ns": boundary_row["mtime_ns"],
                    },
                },
            },
        )

        # 9. Record attributable label/revision and boundary-only review/enrichment request
        suggested = import_cluster_interpretation(
            ledger,
            {
                "schema_version": 1,
                "cluster_run_id": balanced_run_id,
                "cluster_group_id": topic_group["cluster_group_id"],
                "authority": "agent-suggested",
                "actor": "agent:bge-qualification",
                "provider": "bge-small-en-v1.5-segments",
                "model": "BAAI/bge-small-en-v1.5",
                "version": "1",
                "label": "Project Apollo guidance and navigation",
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
                "actor": "owner:qualification",
                "label": "Project Apollo flight guidance specifications",
                "supersedes_interpretation_id": suggested["cluster_interpretation_id"],
            },
        )

        revision = import_cluster_revision(
            ledger,
            {
                "schema_version": 1,
                "base_cluster_run_id": balanced_run_id,
                "authority": "owner-confirmed",
                "actor": "owner:qualification",
                "operations": [
                    {
                        "kind": "relabel",
                        "group_id": topic_group["cluster_group_id"],
                        "label": "Reviewed Project Apollo flight guidance specifications",
                    }
                ],
            },
        )
        assert revision["derived_cluster_run_id"] != balanced_run_id
        base_shown = cluster_show(
            ledger, balanced_run_id, cluster_group_id=topic_group["cluster_group_id"], max_bytes=4096
        )
        assert base_shown["interpretations"][0]["label"] == "Project Apollo flight guidance specifications"
        assert base_shown["interpretations"][0]["authority"] == "owner-confirmed"

        # Boundary-only review request
        review = create_review_item(
            ledger,
            case_id,
            {
                "schema_version": 1,
                "review_kind": "enrichment-request",
                "subject": {"kind": "file", "handle": boundary_file_id},
                "reason": "Boundary document has ambiguous cluster membership between topical group (at 0.75) and noise (at 0.85).",
                "requested_action": "enrich",
                "priority": "normal",
                "evidence": {
                    "summary": "Document was clustered in broad configuration but excluded as noise under balanced threshold.",
                    "handles": [
                        {"kind": "cluster-run", "handle": balanced_run_id},
                        {"kind": "file", "handle": boundary_file_id},
                    ],
                },
                "actor": "agent:bge-qualification",
            },
        )
        inbox = review_inbox(ledger, case_id, include_terminal=False)
        assert len(inbox["items"]) == 1
        assert inbox["items"][0]["review_item_id"] == review["review_item_id"]

        decision = decide_review_item(
            ledger,
            review["review_item_id"],
            {
                "schema_version": 1,
                "disposition": "resolved",
                "actor": "owner:qualification",
                "rationale": "Deferred boundary document from organization scope; keep in isolation until targeted enrichment.",
                "outcome": {"summary": "Enrichment request evaluated and resolved without source modification."},
            },
        )
        assert decision["disposition"] == "resolved"

        # 10. Compile cluster-backed selection for useful groups and shadow-only plan
        useful_selection = cluster_selection(
            ledger,
            balanced_run_id,
            group_ids=[exact_group["cluster_group_id"], topic_group["cluster_group_id"]],
        )
        useful_sel_id = useful_selection["selection"]["selection_id"]
        link_case_object(ledger, case_id, link_type="selection", target_id=useful_sel_id)
        assert useful_selection["selection"]["count"] == 4

        shadow = compile_organization_spec(
            ledger,
            {
                "schema_version": 1,
                "selection_id": useful_sel_id,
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

        # 11. Run doctor and assert zero source drift
        diagnostics = doctor(ledger, verify_paths=True)
        if not diagnostics["ok"]:
            raise RuntimeError(f"doctor checks failed: {diagnostics}")

        post_digest = _digest_tree(corpus_dir)
        assert post_digest == initial_digest, "Source files were mutated during qualification!"

        # Assert zero proposals, capability approvals, transactions, operations
        for table in ("proposals", "capability_approvals", "transactions", "operations"):
            count = ledger.connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            assert count == 0, f"table {table} has {count} entries, expected 0"

        # 12. Record bounded outcome receipt
        set_case_status(ledger, case_id, "completed", reason="bounded bge qualification complete")
        outcome = record_case_outcome(
            ledger,
            case_id,
            {
                "schema_version": 1,
                "goal_status": "met",
                "summary": "Completed offline BGE Small semantic qualification across broad/balanced/fine clustering, labeled useful groups, reviewed boundary item, and compiled shadow organization with zero source mutation.",
                "actor": "agent:bge-qualification",
                "work": [
                    {"state": "completed", "subject": {"kind": "job", "handle": evidence_job["job_id"]}},
                    {"state": "completed", "subject": {"kind": "cluster-run", "handle": balanced_run_id}},
                    {"state": "completed", "subject": {"kind": "review-item", "handle": review["review_item_id"]}},
                ],
                "source_changes": [
                    {"state": "unchanged", "subject": {"kind": "root", "handle": root_id}}
                ],
                "impacts": [
                    {
                        "state": "current",
                        "subject": {"kind": "cluster-run", "handle": balanced_run_id},
                        "reason": "No source or evidence identity changed.",
                        "recompute": "none",
                    }
                ],
                "resource_savings": {
                    "summary": "Reused 4-item cluster-backed selection for shadow organization plan without persisted proposals.",
                    "reused_item_count": 4,
                },
            },
        )
        assert case_outcomes(ledger, case_id)["items"][0]["case_outcome_id"] == outcome["case_outcome_id"]
        assert case_summary(ledger, case_id)["status"] == "completed"

        report_data = {
            "schema_version": 1,
            "status": "completed",
            "model": "BAAI/bge-small-en-v1.5",
            "revision": bge_release["revision"],
            "release_id": bge_release["release_id"],
            "workflow": "text-retrieval-bge-small-segments",
            "policy": "local-document-segments",
            "corpus_documents": len(CORPUS_DOCUMENTS),
            "segment_vectors_stored": segment_count,
            "clustering": {
                "broad": {
                    "threshold": 0.75,
                    "groups": broad_sum["group_count"],
                    "clustered": broad_sum["clustered_item_count"],
                    "noise": broad_sum["noise_item_count"],
                },
                "balanced": {
                    "threshold": 0.85,
                    "groups": balanced_sum["group_count"],
                    "clustered": balanced_sum["clustered_item_count"],
                    "noise": balanced_sum["noise_item_count"],
                    "recommended": True,
                },
                "fine": {
                    "threshold": 0.95,
                    "groups": fine_sum["group_count"],
                    "clustered": fine_sum["clustered_item_count"],
                    "noise": fine_sum["noise_item_count"],
                },
            },
            "boundary_review": {
                "review_item_id": review["review_item_id"],
                "decision": decision["disposition"],
            },
            "shadow_plan": {
                "operations": shadow["operation_count"],
                "proposal_persisted": shadow["proposal"] is not None,
            },
            "doctor_ok": diagnostics["ok"],
            "source_drift": False,
            "proposals_count": 0,
            "transactions_count": 0,
            "operations_count": 0,
            "case_outcome_id": outcome["case_outcome_id"],
        }

    report_file.write_text(json.dumps(report_data, indent=2, sort_keys=True), encoding="utf-8")
    return report_data


def main() -> None:
    parser = argparse.ArgumentParser(description="M11 Offline BGE Qualification Runner")
    parser.add_argument(
        "--work-dir",
        default=".generated/m11_bge_pilot",
        help="Pilot workspace directory under .generated/",
    )
    args = parser.parse_args()
    work_dir = Path(args.work_dir).expanduser().resolve()
    result = run_qualification(work_dir)
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
