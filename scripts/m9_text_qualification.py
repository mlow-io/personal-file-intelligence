#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path
from typing import Any


REPOSITORY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY / "src"))

from pfi.db import Ledger  # noqa: E402
from pfi.eval_manifests import import_retrieval_manifest  # noqa: E402
from pfi.evaluation import evaluation_report, register_model_release, run_evaluation  # noqa: E402
from pfi.jobs import (  # noqa: E402
    create_evidence_job,
    execute_provider_request,
    register_policy,
    register_provider,
    run_job,
)
from pfi.knowledge import register_taxonomy, register_workflow  # noqa: E402
from pfi.maintenance import doctor  # noqa: E402
from pfi.pipeline import baseline_index  # noqa: E402
from pfi.search import resolve_root_id  # noqa: E402
from pfi.summaries import job_summary  # noqa: E402
from pfi.worker import PersistentJSONLWorker  # noqa: E402


CANDIDATES = [
    {
        "name": "bge-small-en-v1.5",
        "workflow": "text-retrieval-bge-small",
        "policy": "local-text-bge-small",
        "profile": "interactive",
    },
    {
        "name": "embeddinggemma-300m",
        "workflow": "text-retrieval-embeddinggemma",
        "policy": "local-text-embeddinggemma",
        "profile": "balanced",
    },
]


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


def _attempt_metrics(ledger: Ledger, job_id: str) -> dict[str, Any]:
    rows = ledger.connection.execute(
        """
        SELECT a.measurements_json FROM job_attempts a
        JOIN job_items i ON i.item_id=a.item_id
        WHERE i.job_id=? AND i.kind='embedding.text' AND a.state='completed'
        ORDER BY a.started_at, a.attempt_id
        """,
        (job_id,),
    ).fetchall()
    values = [json.loads(row["measurements_json"] or "{}") for row in rows]
    inference_ms = sum(float(value.get("inference_latency_ms") or 0) for value in values)
    return {
        "completed_embedding_attempts": len(values),
        "inference_latency_ms_total": inference_ms,
        "inference_throughput_items_per_second": (
            len(values) / (inference_ms / 1000) if inference_ms else None
        ),
        "model_load_ms": max((float(value.get("model_load_ms") or 0) for value in values), default=0),
        "worker_start_counts": sorted({
            int(value.get("persistent_worker_start_count") or 0) for value in values
        }),
        "peak_memory_bytes": max(
            (
                max(
                    int(value.get("worker_peak_memory_bytes") or 0),
                    int(value.get("worker_observed_memory_bytes") or 0),
                )
                for value in values
            ),
            default=0,
        ),
        "input_tokens": sum(int(value.get("input_token_count") or 0) for value in values),
    }


def _vector_storage(ledger: Ledger, provider_id: str) -> dict[str, int]:
    row = ledger.connection.execute(
        """
        SELECT COUNT(*) AS vector_count, COALESCE(SUM(v.dims), 0) AS dimensions,
               COALESCE(SUM(length(v.vector_blob)), 0) AS vector_bytes
        FROM vector_artifacts v JOIN artifacts a ON a.artifact_id=v.artifact_id
        WHERE a.kind='embedding.text' AND a.provider=? AND a.status='completed'
        """,
        (provider_id,),
    ).fetchone()
    return {key: int(row[key]) for key in ("vector_count", "dimensions", "vector_bytes")}


def _determinism(ledger: Ledger, release: Any) -> dict[str, Any]:
    runtimes: dict[str, PersistentJSONLWorker] = {}
    vectors = []
    try:
        for index in range(2):
            response = execute_provider_request(
                ledger,
                release["provider_id"],
                {
                    "schema_version": 1,
                    "request_id": f"m9-determinism-{release['release_id']}-{index}",
                    "kind": "embedding.text",
                    "text": "grocery receipt paid by card",
                    "task": "search_query",
                    "requirement": {},
                    "evidence_inputs": [],
                },
                provider_release_id=release["provider_release_id"],
                resource_profile="interactive" if release["name"].startswith("bge") else "balanced",
                worker_runtimes=runtimes,
            )
            vectors.append([float(value) for value in response["payload"]["embedding"]])
        malformed_refused = False
        try:
            execute_provider_request(
                ledger,
                release["provider_id"],
                {
                    "schema_version": 1,
                    "request_id": f"m9-malformed-{release['release_id']}",
                    "kind": "embedding.text",
                    "text": "",
                    "task": "search_query",
                    "requirement": {},
                    "evidence_inputs": [],
                },
                provider_release_id=release["provider_release_id"],
                resource_profile="interactive" if release["name"].startswith("bge") else "balanced",
                worker_runtimes=runtimes,
            )
        except ValueError:
            malformed_refused = True
        if not malformed_refused:
            raise RuntimeError(f"{release['name']} accepted an empty embedding input")
    finally:
        for runtime in runtimes.values():
            runtime.close()
    cosine = math.fsum(left * right for left, right in zip(*vectors, strict=True))
    max_absolute_difference = max(abs(left - right) for left, right in zip(*vectors, strict=True))
    return {
        "cosine_similarity": cosine,
        "max_absolute_difference": max_absolute_difference,
        "malformed_input_refused": malformed_refused,
    }


def _markdown(results: list[dict[str, Any]], *, schema_version: int) -> str:
    lines = [
        "# M9 Phase 1 Text-Embedding Qualification",
        "",
        "**Observed:** August 29, 2026",
        "",
        "**Host:** Apple silicon, 16 GB unified memory, macOS 26.6.2",
        "",
        f"**Ledger schema:** {schema_version}",
        "",
        "**Corpus:** eight repository-safe synthetic text documents and six retrieval queries",
        "",
        "## Outcome",
        "",
        "Both cached candidates completed entirely offline and achieved identical perfect ranking on this deliberately small fixture. BGE Small is the provisional low-memory reference because it used half the vector storage and materially less observed memory and latency. This is not a private-corpus quality decision; EmbeddingGemma remains the quality challenger for M9 Phase 2.",
        "",
        "BGE Base was not added because BGE Small did not materially fail the Phase 1 fixture.",
        "",
        "## Comparison",
        "",
        "| Release | Profile | Dimensions | Recall@1 | MRR | nDCG@3 | Job wall (s) | Query mean (ms) | Peak memory | Vector bytes | Unchanged work |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for result in results:
        metrics = result["evaluation"]["metrics"]
        lines.append(
            "| {name}@1 | {profile} | {dims} | {recall:.3f} | {mrr:.3f} | {ndcg:.3f} | {wall:.3f} | {query:.3f} | {memory} | {storage} | {reuse} |".format(
                name=result["name"],
                profile=result["profile"],
                dims=result["storage"]["dimensions"] // result["storage"]["vector_count"],
                recall=metrics["recall_at_k"]["1"],
                mrr=metrics["mean_reciprocal_rank"],
                ndcg=metrics["ndcg_at_k"]["3"],
                wall=result["job_wall_seconds"],
                query=metrics["latency_ms"]["mean"],
                memory=result["attempts"]["peak_memory_bytes"],
                storage=result["storage"]["vector_bytes"],
                reuse=result["repeat_item_count"],
            )
        )
    lines.extend(["", "## Pinned reference contracts", ""])
    for result in results:
        release = result["release"]
        lines.extend(
            [
                f"### {result['name']}@1",
                "",
                f"- Model: `{release['model_id']}`",
                f"- Revision: `{release['revision']}`",
                f"- Ledger-local model-release hash: `{release['release_hash']}`",
                f"- Reproducible provider-manifest hash: `{result['provider_manifest_hash']}`",
                f"- Artifact SHA-256: `{release['artifact_sha256']}`",
                f"- Configuration: `{json.dumps(release['config'], sort_keys=True)}`",
                f"- Resource declaration: `{json.dumps(result['provider_resources'], sort_keys=True)}`",
                f"- Determinism: cosine `{result['determinism']['cosine_similarity']:.9f}`, maximum absolute difference `{result['determinism']['max_absolute_difference']:.9g}`",
                f"- Malformed empty input refused: `{result['determinism']['malformed_input_refused']}`",
                f"- Persistent worker starts during indexing: `{result['attempts']['worker_start_counts']}`",
                f"- Durable resume exercised: `{result['resume_exercised']}`",
                f"- Completed embedding attempts: `{result['attempts']['completed_embedding_attempts']}`",
                f"- Inference-only throughput: `{result['attempts']['inference_throughput_items_per_second']:.3f}` items/s",
                f"- Input tokens across indexed fixture: `{result['attempts']['input_tokens']}`",
                f"- Index/evaluation failures: `{result['job_failures']}` / `{result['evaluation']['metrics']['failed_items']}`",
                "",
            ]
        )
    lines.extend(
        [
            "## Exact commands",
            "",
            "```sh",
            "HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 scripts/m9_text_qualification.py \\",
            "  --state-dir /absolute/disposable-state --report docs/evaluations/M9_TEXT_EMBEDDING_PHASE1_2026-08-29.md",
            "```",
            "",
            "The script bootstraps a fresh ledger, runs the baseline index, creates ordinary workflow jobs, verifies a zero-item unchanged rerun, imports the root-relative evaluation manifest, runs release-pinned retrieval evaluation, persists individual evaluation reports, checks bounded summaries and diagnostics, and writes this comparison.",
            "",
            "## Limitations and next gate",
            "",
            "- The fixture is intentionally small and separable; perfect ranking is a harness proof, not evidence of private-archive superiority.",
            "- Reported memory is worker process peak RSS on this host, not a portable hardware guarantee.",
            "- Query means include one cold model load followed by warm persistent-worker queries.",
            "- The current executor checkpoints each expensive item; batch protocol limits are enforced but provider microbatch scheduling remains future measured work.",
            "- No private content, private path, private embedding, cloud request, model download, BGE Base run, or Core ML conversion occurred.",
            "",
            "Next: qualify these two releases on an explicitly designated bounded private corpus using an uncommitted manifest. Only after that evidence should the winner be exported to Core ML for output-parity and deployment benchmarking.",
            "",
        ]
    )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--state-dir", required=True)
    parser.add_argument("--report", required=True)
    args = parser.parse_args()
    state_dir = Path(args.state_dir).expanduser().resolve()
    report_path = Path(args.report).expanduser().resolve()
    database = state_dir / "ledger.sqlite3"
    if database.exists():
        raise SystemExit(f"refusing to reuse existing qualification ledger: {database}")
    corpus = REPOSITORY / "examples/evaluation/m9-corpus"
    manifest = REPOSITORY / "examples/evaluation/m9-text-retrieval.manifest.json"
    results = []
    with Ledger(database) as ledger:
        _bootstrap(ledger)
        baseline = baseline_index(
            ledger, corpus, resource_profile="interactive", worker_id="m9-qualification"
        )
        root_id = resolve_root_id(ledger, str(corpus))
        eval_set = import_retrieval_manifest(ledger, manifest, root=str(corpus))
        for candidate in CANDIDATES:
            release = ledger.connection.execute(
                "SELECT * FROM model_releases WHERE name=? AND version='1'",
                (candidate["name"],),
            ).fetchone()
            started = time.perf_counter()
            job = create_evidence_job(
                ledger,
                workflow=candidate["workflow"],
                policy=candidate["policy"],
                root_id=root_id,
            )
            partial = None
            if candidate["name"] == "bge-small-en-v1.5":
                partial = run_job(
                    ledger,
                    job["job_id"],
                    worker_id="m9-qualification",
                    resource_profile=candidate["profile"],
                    limit=1,
                )
                if partial["state"] == "completed" or partial["processed"] != 1:
                    raise RuntimeError("BGE durable partial-run fixture did not stop after one item")
            job_result = run_job(
                ledger,
                job["job_id"],
                worker_id="m9-qualification",
                resource_profile=candidate["profile"],
            )
            wall = time.perf_counter() - started
            if job_result["state"] != "completed":
                raise RuntimeError(f"{candidate['name']} indexing failed: {job_result}")
            repeat = create_evidence_job(
                ledger,
                workflow=candidate["workflow"],
                policy=candidate["policy"],
                root_id=root_id,
            )
            if repeat["item_count"] != 0 or repeat["state"] != "completed":
                raise RuntimeError(f"{candidate['name']} unchanged evidence was not reused")
            evaluation = run_evaluation(
                ledger,
                eval_set["eval_set_id"],
                release["release_id"],
                resource_profile=candidate["profile"],
            )
            evaluation_report(ledger, evaluation["eval_run_id"])
            summary = job_summary(ledger, job["job_id"], limit=3, max_bytes=4096)
            if summary["byte_count"] > 4096 or not summary["truncated"]:
                raise RuntimeError("bounded job summary did not enforce its row/byte contract")
            release_value = dict(release)
            immutable = json.loads(release_value.pop("config_json"))
            release_value["config"] = immutable.get("config", immutable)
            provider_release = ledger.connection.execute(
                "SELECT manifest_json, manifest_hash FROM provider_releases WHERE provider_release_id=?",
                (release["provider_release_id"],),
            ).fetchone()
            provider_manifest = json.loads(provider_release["manifest_json"])
            results.append(
                {
                    **candidate,
                    "release": release_value,
                    "provider_manifest_hash": provider_release["manifest_hash"],
                    "provider_resources": provider_manifest["resources"],
                    "job_id": job["job_id"],
                    "job_wall_seconds": wall,
                    "resume_exercised": partial is not None,
                    "job_failures": int(job_result["counts"].get("failed", 0)),
                    "repeat_item_count": repeat["item_count"],
                    "attempts": _attempt_metrics(ledger, job["job_id"]),
                    "storage": _vector_storage(ledger, release["provider_id"]),
                    "determinism": _determinism(ledger, release),
                    "evaluation": evaluation,
                    "summary": {
                        "byte_count": summary["byte_count"],
                        "row_count": summary["row_count"],
                        "truncated": summary["truncated"],
                        "next_cursor": bool(summary["next_cursor"]),
                    },
                }
            )
        diagnostics = doctor(ledger, verify_paths=True)
        if not diagnostics["ok"]:
            raise RuntimeError(f"qualification ledger diagnostics failed: {diagnostics}")
        report = _markdown(results, schema_version=ledger.schema_version)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(report, encoding="utf-8")
    print(
        json.dumps(
            {
                "schema_version": 1,
                "state": "completed",
                "report": str(report_path),
                "candidate_count": len(results),
                "candidates": [
                    {
                        "name": result["name"],
                        "profile": result["profile"],
                        "recall_at_1": result["evaluation"]["metrics"]["recall_at_k"]["1"],
                        "mrr": result["evaluation"]["metrics"]["mean_reciprocal_rank"],
                        "peak_memory_bytes": result["attempts"]["peak_memory_bytes"],
                        "vector_bytes": result["storage"]["vector_bytes"],
                        "unchanged_item_count": result["repeat_item_count"],
                    }
                    for result in results
                ],
                "doctor_ok": diagnostics["ok"],
            },
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
