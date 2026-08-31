#!/usr/bin/env python3
"""Run the deliberately small, private-only M9 text-retrieval Gate 0.

This runner is intentionally not a general indexing command.  It accepts one
explicit, small root and one owner-authored manifest, refuses repository-backed
private artifacts, and produces redacted terminal output.  The durable ledger
and detailed report stay in user-selected private locations.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import stat
import subprocess
import sys
from pathlib import Path, PurePosixPath
from typing import Any


REPOSITORY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY / "src"))

from pfi.db import Ledger  # noqa: E402
from pfi.eval_manifests import import_retrieval_manifest  # noqa: E402
from pfi.evaluation import evaluation_report, register_model_release, run_evaluation  # noqa: E402
from pfi.jobs import create_evidence_job, register_policy, register_provider, run_job  # noqa: E402
from pfi.knowledge import register_taxonomy, register_workflow  # noqa: E402
from pfi.maintenance import doctor  # noqa: E402
from pfi.pipeline import baseline_index  # noqa: E402
from pfi.summaries import selection_summary  # noqa: E402


MAX_CANDIDATES = 12
REQUIRED_QUERIES = 8
MAX_CANDIDATE_BYTES = 50 * 1024 * 1024
MAX_ROOT_FILES = 500
MAX_ROOT_BYTES = 500 * 1024 * 1024
MAX_PRIVATE_MANIFEST_BYTES = 256 * 1024
MAX_QUERY_BYTES = 4 * 1024
MAX_TOTAL_QUERY_BYTES = 16 * 1024
SUPPORTED_TEXT_EXTENSIONS = {".txt", ".md", ".csv", ".json"}
REQUIRED_QUERY_FAMILIES = {
    "known-item", "paraphrase", "topical", "context-date", "distractor"
}

CANDIDATES = (
    {
        "name": "bge-small-en-v1.5",
        "workflow": "text-retrieval-bge-small",
        "policy": "local-text-bge-small",
        "profile": "interactive",
        "model_id": "BAAI/bge-small-en-v1.5",
        "revision": "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a",
    },
    {
        "name": "embeddinggemma-300m",
        "workflow": "text-retrieval-embeddinggemma",
        "policy": "local-text-embeddinggemma",
        "profile": "balanced",
        "model_id": "google/embeddinggemma-300m",
        "revision": "64614b0b8b64f0c6c1e52b07e4e9a4e8fe4d2da2",
    },
)


class GateError(ValueError):
    """A redaction-safe failure for the Gate-0 runner."""


def _inside(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def _private_path(value: str, *, label: str, must_exist: bool = False) -> Path:
    path = Path(value).expanduser().resolve(strict=must_exist)
    if _inside(path, REPOSITORY):
        raise GateError(f"{label} must be outside the repository")
    return path


def _relative_candidate(value: object) -> str:
    path = PurePosixPath(str(value))
    if path.is_absolute() or not path.parts or ".." in path.parts:
        raise GateError("manifest has a non-root-relative candidate")
    if any(part.startswith(".") for part in path.parts):
        raise GateError("manifest candidates cannot be hidden paths")
    return path.as_posix()


def _read_manifest(path: Path) -> dict[str, Any]:
    try:
        if path.stat().st_size > MAX_PRIVATE_MANIFEST_BYTES:
            raise GateError("private manifest exceeds the Gate-0 byte limit")
        raw_manifest = path.read_bytes()
        if len(raw_manifest) > MAX_PRIVATE_MANIFEST_BYTES:
            raise GateError("private manifest exceeds the Gate-0 byte limit")
        manifest = json.loads(raw_manifest)
    except (OSError, json.JSONDecodeError) as exc:
        raise GateError("private manifest is unreadable") from exc
    if not isinstance(manifest, dict):
        raise GateError("private manifest must be an object")
    if manifest.get("schema_version") != 1:
        raise GateError("private manifest schema version must be 1")
    if not str(manifest.get("name", "")).strip() or not str(manifest.get("version", "")).strip():
        raise GateError("private manifest requires a name and version")
    candidates = manifest.get("candidate_paths")
    queries = manifest.get("queries")
    if not isinstance(candidates, list) or not candidates or len(candidates) > MAX_CANDIDATES:
        raise GateError("private manifest candidate count is outside the Gate-0 limit")
    if not isinstance(queries, list) or len(queries) != REQUIRED_QUERIES:
        raise GateError("private manifest must contain exactly eight queries")
    hard_limits = {
        "max_candidates": MAX_CANDIDATES, "max_candidate_bytes": MAX_CANDIDATE_BYTES,
        "max_queries": REQUIRED_QUERIES, "max_query_bytes": MAX_QUERY_BYTES,
        "max_total_query_bytes": MAX_TOTAL_QUERY_BYTES, "max_k": MAX_CANDIDATES,
    }
    supplied_limits = manifest.get("limits", {})
    if supplied_limits is None:
        supplied_limits = {}
    if not isinstance(supplied_limits, dict) or set(supplied_limits) - set(hard_limits):
        raise GateError("private manifest limits are invalid")
    effective_limits = dict(hard_limits)
    for name, value in supplied_limits.items():
        if isinstance(value, bool) or not isinstance(value, int) or value < 1 or value > hard_limits[name]:
            raise GateError("private manifest limits are invalid")
        effective_limits[name] = value
    if len(candidates) > effective_limits["max_candidates"] or len(queries) > effective_limits["max_queries"]:
        raise GateError("private manifest exceeds its declared item limits")
    normalized = [_relative_candidate(value) for value in candidates]
    if len(normalized) != len(set(normalized)):
        raise GateError("private manifest candidates must be unique")
    candidate_set = set(normalized)
    query_bytes_total = 0
    families: set[str] = set()
    for query in queries:
        relevant = query.get("relevant_paths") if isinstance(query, dict) else None
        text = str(query.get("text", "")).strip() if isinstance(query, dict) else ""
        if not text:
            raise GateError("every private query requires text")
        query_bytes = len(text.encode("utf-8"))
        query_bytes_total += query_bytes
        if (
            query_bytes > effective_limits["max_query_bytes"]
            or query_bytes_total > effective_limits["max_total_query_bytes"]
        ):
            raise GateError("private query text exceeds the Gate-0 byte limit")
        family = str(query.get("family", "")).strip()
        if family not in REQUIRED_QUERY_FAMILIES:
            raise GateError("every private query requires a recognized Gate-0 family")
        families.add(family)
        if not isinstance(relevant, dict) or not 1 <= len(relevant) <= 3:
            raise GateError("every private query requires one to three graded relevant paths")
        for relevant_path, grade in relevant.items():
            if _relative_candidate(relevant_path) not in candidate_set:
                raise GateError("a private query references a non-candidate path")
            try:
                numeric = float(grade)
            except (TypeError, ValueError) as exc:
                raise GateError("private relevance grades must be 1, 2, or 3") from exc
            if not math.isfinite(numeric) or numeric not in {1.0, 2.0, 3.0}:
                raise GateError("private relevance grades must be 1, 2, or 3")
    if not REQUIRED_QUERY_FAMILIES.issubset(families):
        raise GateError("private queries do not cover every required Gate-0 family")
    k_values = manifest.get("k", [1, 3, 5])
    if (
        not isinstance(k_values, list) or not k_values
        or any(
            isinstance(value, bool) or not isinstance(value, int) or value < 1
            or value > effective_limits["max_k"] for value in k_values
        )
        or len(k_values) != len(set(k_values))
    ):
        raise GateError("private manifest k values are invalid")
    attestation = manifest.get("gate0_attestation")
    if not isinstance(attestation, dict) or not all(
        attestation.get(name) is True
        for name in ("queries_frozen_before_model_results", "text_rich_non_ocr_candidates")
    ):
        raise GateError("private manifest lacks the required Gate-0 freeze attestation")
    return {
        **manifest,
        "candidate_paths": normalized,
        "_gate0_manifest_sha256": hashlib.sha256(raw_manifest).hexdigest(),
        "_gate0_effective_limits": effective_limits,
    }


def _hash_candidate(path: Path) -> tuple[str, os.stat_result]:
    flags = os.O_RDONLY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    descriptor = os.open(path, flags)
    try:
        before = os.fstat(descriptor)
        if not stat.S_ISREG(before.st_mode):
            raise GateError("private manifest references a non-regular candidate")
        digest = hashlib.sha256()
        while chunk := os.read(descriptor, 1024 * 1024):
            digest.update(chunk)
        after = os.fstat(descriptor)
    finally:
        os.close(descriptor)
    identity_before = (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns)
    identity_after = (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns)
    if identity_before != identity_after:
        raise GateError("a private candidate changed while it was being verified")
    path_after = path.stat(follow_symlinks=False)
    if not stat.S_ISREG(path_after.st_mode) or (
        path_after.st_dev, path_after.st_ino, path_after.st_size, path_after.st_mtime_ns
    ) != identity_after:
        raise GateError("a private candidate changed while it was being verified")
    return digest.hexdigest(), after


def _candidate_snapshot(root: Path, candidates: list[str]) -> tuple[dict[str, dict[str, Any]], int]:
    snapshot: dict[str, dict[str, Any]] = {}
    total_bytes = 0
    hashes: set[str] = set()
    for relative in candidates:
        unresolved = root / relative
        if unresolved.is_symlink():
            raise GateError("private manifest candidates cannot be symbolic links")
        candidate = unresolved.resolve(strict=True)
        if not _inside(candidate, root) or not candidate.is_file():
            raise GateError("private manifest references an invalid candidate")
        if candidate.suffix.lower() not in SUPPORTED_TEXT_EXTENSIONS:
            raise GateError("private manifest contains a non-text Gate-0 candidate")
        digest, current = _hash_candidate(candidate)
        if digest in hashes:
            raise GateError("private manifest candidates contain exact duplicate content")
        hashes.add(digest)
        total_bytes += current.st_size
        snapshot[relative] = {
            "content_sha256": digest,
            "byte_size": current.st_size,
            "device": current.st_dev,
            "inode": current.st_ino,
            "mtime_ns": current.st_mtime_ns,
        }
    return snapshot, total_bytes


def _assert_candidate_snapshot(root: Path, expected: dict[str, dict[str, Any]]) -> None:
    current, _ = _candidate_snapshot(root, list(expected))
    if current != expected:
        raise GateError("a private candidate changed after the Gate-0 freeze")


def _root_inventory(root: Path) -> tuple[int, int]:
    """Bound the whole root because baseline indexing cannot select paths yet."""
    count = 0
    total_bytes = 0
    try:
        for directory, dirnames, filenames in os.walk(root, followlinks=False):
            dirnames[:] = [name for name in dirnames if not name.startswith(".")]
            for filename in filenames:
                if filename.startswith("."):
                    continue
                path = Path(directory) / filename
                try:
                    stat = path.stat(follow_symlinks=False)
                except OSError as exc:
                    raise GateError("root inventory could not stat an item") from exc
                if not path.is_file():
                    continue
                count += 1
                total_bytes += stat.st_size
                if count > MAX_ROOT_FILES or total_bytes > MAX_ROOT_BYTES:
                    raise GateError("explicit root exceeds the Gate-0 inventory limit")
    except OSError as exc:
        raise GateError("explicit root cannot be enumerated") from exc
    return count, total_bytes


def _validate_input_paths(args: argparse.Namespace) -> tuple[Path, Path, Path, Path, dict[str, Any]]:
    root = Path(args.root).expanduser().resolve(strict=True)
    if not root.is_dir() or root == Path(root.anchor) or root == Path.home():
        raise GateError("Gate-0 requires a specific bounded directory")
    if _inside(root, REPOSITORY):
        raise GateError("the private corpus root cannot be the repository")
    manifest_path = _private_path(args.manifest, label="private manifest", must_exist=True)
    state_dir = _private_path(args.state_dir, label="private state directory")
    report = _private_path(args.private_report, label="private report")
    if _inside(manifest_path, root) or _inside(state_dir, root) or _inside(report, root):
        raise GateError("private manifest, state, and report must not be inside the corpus root")
    if not report.parent.is_dir() or _inside(report.parent, REPOSITORY):
        raise GateError("private report parent must be an existing directory outside the repository")
    if report.exists():
        raise GateError("private report already exists; choose a new explicit path")
    manifest = _read_manifest(manifest_path)
    root_count, root_bytes = _root_inventory(root)
    snapshot, candidate_bytes = _candidate_snapshot(root, manifest["candidate_paths"])
    if candidate_bytes > manifest["_gate0_effective_limits"]["max_candidate_bytes"]:
        raise GateError("private manifest candidates exceed the Gate-0 byte limit")
    if state_dir.exists() and any(state_dir.iterdir()):
        if not args.verify_reuse:
            raise GateError("private state directory must be new or empty")
    elif args.verify_reuse and not state_dir.exists():
        raise GateError("reuse verification requires the existing private state directory")
    manifest["_gate0_root_file_count"] = root_count
    manifest["_gate0_root_bytes"] = root_bytes
    manifest["_gate0_candidate_bytes"] = candidate_bytes
    manifest["_gate0_candidate_snapshot"] = snapshot
    manifest["_gate0_candidate_snapshot_hash"] = hashlib.sha256(
        json.dumps(snapshot, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return root, manifest_path, state_dir, report, manifest


def _prepare_private_state(state_dir: Path, *, reuse: bool) -> None:
    if not state_dir.exists():
        if reuse:
            raise GateError("reuse verification requires the existing private state directory")
        state_dir.mkdir(parents=True, mode=0o700)
    state_dir.chmod(0o700)


def _secure_private_state(state_dir: Path) -> None:
    state_dir.chmod(0o700)
    for path in state_dir.iterdir():
        if path.is_symlink():
            raise GateError("private state contains an unexpected symbolic link")
        if path.is_dir():
            path.chmod(0o700)
        elif path.is_file():
            path.chmod(0o600)


def _safe_stage_metrics(value: object) -> object:
    if not isinstance(value, dict):
        return None
    safe: dict[str, Any] = {}
    allowed_fragments = (
        "count", "bytes", "processed", "state", "partial", "skipped", "failed",
        "relationship", "hashed", "duration", "total", "truncated", "stale",
    )
    for key, item in value.items():
        if not any(fragment in key.lower() for fragment in allowed_fragments):
            continue
        if isinstance(item, (str, int, float, bool)) or item is None:
            safe[key] = item
        elif isinstance(item, dict):
            nested = _safe_stage_metrics(item)
            if nested:
                safe[key] = nested
    return safe


def _private_baseline_record(baseline: dict[str, Any]) -> dict[str, Any]:
    run = baseline.get("run", {})
    return {
        "run": {
            "run_id": run.get("run_id"),
            "kind": run.get("kind"),
            "state": run.get("state"),
            "schema_version": run.get("schema_version"),
            "spec_hash": run.get("spec_hash"),
            "error_present": bool(run.get("error")),
        },
        "steps": [
            {
                "name": step.get("name"),
                "state": step.get("state"),
                "attempt_count": step.get("attempt_count"),
                "handle_type": step.get("handle_type"),
                "handle_id": step.get("handle_id"),
                "error_present": bool(step.get("error")),
                "metrics": _safe_stage_metrics(step.get("result")),
            }
            for step in baseline.get("steps", [])
        ],
        "attempts_truncated": baseline.get("attempts_truncated"),
    }


def _resume_transient_baseline(ledger: Ledger, baseline: dict[str, Any]) -> dict[str, Any]:
    """Resume once when the only incomplete baseline condition is stale content reads."""
    if baseline.get("run", {}).get("state") == "complete":
        return baseline
    hash_step = next(
        (step for step in baseline.get("steps", []) if step.get("name") == "hash"), None
    )
    result = hash_step.get("result", {}) if isinstance(hash_step, dict) else {}
    if (
        baseline.get("run", {}).get("state") == "partial"
        and isinstance(result, dict)
        and int(result.get("stale_input_count", 0)) > 0
        and int(result.get("error_count", 0)) == int(result.get("stale_input_count", 0))
    ):
        return baseline_index(ledger, resume_run_id=baseline["run"]["run_id"])
    return baseline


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


def _assert_cached_models() -> None:
    try:
        from huggingface_hub import snapshot_download
        for candidate in CANDIDATES:
            snapshot_download(
                repo_id=candidate["model_id"], revision=candidate["revision"], local_files_only=True
            )
    except Exception as exc:
        raise GateError("one or more pinned offline models are unavailable in the local cache") from exc


def _release(ledger: Ledger, candidate: dict[str, str]) -> dict[str, Any]:
    row = ledger.connection.execute(
        """
        SELECT * FROM model_releases
        WHERE name=? AND version='1' AND model_id=? AND revision=?
        """,
        (candidate["name"], candidate["model_id"], candidate["revision"]),
    ).fetchone()
    if row is None:
        raise GateError("the pinned offline model release is unavailable")
    return dict(row)


def _vector_coverage(
    ledger: Ledger, selection_id: str, release: dict[str, Any]
) -> dict[str, int]:
    release_config = json.loads(release["config_json"])
    provider_config_hash = release_config.get("provider_config_hash")
    if not isinstance(provider_config_hash, str):
        raise GateError("model release lacks its pinned provider configuration hash")
    row = ledger.connection.execute(
        """
        SELECT COUNT(DISTINCT si.file_id) AS selected_count,
               COUNT(DISTINCT CASE WHEN v.artifact_id IS NOT NULL THEN si.file_id END) AS vector_count
        FROM selection_items si
        JOIN files f ON f.file_id=si.file_id
        LEFT JOIN artifacts a
          ON a.file_id=si.file_id AND a.kind='embedding.text'
         AND a.provider=? AND a.provider_release_id=?
         AND a.model=? AND a.version=? AND a.config_hash=?
         AND a.input_hash=f.content_sha256 AND a.status='completed'
        LEFT JOIN vector_artifacts v ON v.artifact_id=a.artifact_id
        WHERE si.selection_id=?
        """,
        (
            release["provider_id"], release["provider_release_id"], release["model_id"],
            release["revision"], provider_config_hash, selection_id,
        ),
    ).fetchone()
    return {
        "selected_count": int(row["selected_count"] or 0),
        "vector_count": int(row["vector_count"] or 0),
    }


def _job_measurements(ledger: Ledger, job_id: str) -> dict[str, Any]:
    rows = ledger.connection.execute(
        """
        SELECT a.measurements_json FROM job_attempts a
        JOIN job_items i ON i.item_id=a.item_id
        WHERE i.job_id=? AND i.kind='embedding.text' AND a.state='completed'
        ORDER BY a.started_at, a.attempt_id
        """,
        (job_id,),
    ).fetchall()
    measurements = [json.loads(row["measurements_json"] or "{}") for row in rows]
    peaks = [
        max(
            int(value.get("worker_peak_memory_bytes") or 0),
            int(value.get("worker_observed_memory_bytes") or 0),
        )
        for value in measurements
    ]
    latency_total = sum(float(value.get("inference_latency_ms") or 0) for value in measurements)
    return {
        "embedding_attempts": len(measurements),
        "truncated_attempts": sum(bool(value.get("truncated")) for value in measurements),
        "input_tokens": sum(int(value.get("input_token_count") or 0) for value in measurements),
        "inference_latency_ms_total": latency_total,
        "inference_items_per_second": (
            len(measurements) / (latency_total / 1000) if latency_total > 0 else None
        ),
        "worker_peak_memory_bytes": max(peaks, default=0),
        "resource_admissions": [value.get("resource_admission") for value in measurements],
    }


def _vector_storage(ledger: Ledger, selection_id: str, release: dict[str, Any]) -> dict[str, int]:
    row = ledger.connection.execute(
        """
        SELECT COUNT(*) AS vector_count, COALESCE(SUM(LENGTH(v.vector_blob)), 0) AS vector_bytes,
               MIN(v.dims) AS min_dimensions, MAX(v.dims) AS max_dimensions
        FROM selection_items si
        JOIN artifacts a ON a.file_id=si.file_id AND a.kind='embedding.text'
        JOIN vector_artifacts v ON v.artifact_id=a.artifact_id
        WHERE si.selection_id=? AND a.provider_release_id=? AND a.status='completed'
        """,
        (selection_id, release["provider_release_id"]),
    ).fetchone()
    return {
        "vector_count": int(row["vector_count"] or 0),
        "vector_bytes": int(row["vector_bytes"] or 0),
        "min_dimensions": int(row["min_dimensions"] or 0),
        "max_dimensions": int(row["max_dimensions"] or 0),
    }


def _review_metrics(relevant: dict[str, float], ranked: list[str]) -> dict[str, float]:
    relevant_paths = set(relevant)
    first = next((index for index, path in enumerate(ranked, 1) if path in relevant_paths), None)
    metrics: dict[str, float] = {"reciprocal_rank": 1 / first if first else 0.0}
    for k in (1, 3, 5):
        metrics[f"recall_at_{k}"] = (
            len(set(ranked[:k]) & relevant_paths) / len(relevant_paths) if relevant_paths else 1.0
        )
        gains = [float(relevant.get(path, 0)) for path in ranked[:k]]
        dcg = sum((2 ** gain - 1) / math.log2(index + 2) for index, gain in enumerate(gains))
        ideal = sorted((float(value) for value in relevant.values()), reverse=True)[:k]
        idcg = sum((2 ** gain - 1) / math.log2(index + 2) for index, gain in enumerate(ideal))
        metrics[f"ndcg_at_{k}"] = dcg / idcg if idcg else 1.0
    return metrics


def _family_outcomes(review: list[dict[str, Any]]) -> dict[str, dict[str, float]]:
    grouped: dict[str, list[dict[str, float]]] = {}
    for item in review:
        grouped.setdefault(item["family"], []).append(item["metrics"])
    outcomes = {}
    for family, rows in grouped.items():
        outcomes[family] = {
            "query_count": len(rows),
            **{
                name: sum(row[name] for row in rows) / len(rows)
                for name in rows[0]
            },
        }
    return outcomes


def _private_top_five_review(
    ledger: Ledger, eval_run_id: str, query_families: list[str]
) -> list[dict[str, Any]]:
    rows = ledger.connection.execute(
        """
        SELECT i.ordinal, i.input_json, a.value_json, r.prediction_json
        FROM eval_results r
        JOIN eval_items i ON i.eval_item_id=r.eval_item_id
        JOIN eval_annotations a ON a.eval_item_id=i.eval_item_id AND a.state='active'
        WHERE r.eval_run_id=? AND r.state='completed'
        ORDER BY i.ordinal
        """,
        (eval_run_id,),
    ).fetchall()
    review = []
    for row in rows:
        request = json.loads(row["input_json"])
        expected = json.loads(row["value_json"])
        prediction = json.loads(row["prediction_json"])
        snapshot = request.get("candidate_snapshot", {})
        path_by_id = {
            file_id: value.get("relative_path") for file_id, value in snapshot.items()
        }
        relevant_paths = {
            path_by_id.get(file_id, file_id): float(grade)
            for file_id, grade in expected.get("relevant_file_ids", {}).items()
        }
        top_five = [
            path_by_id.get(file_id, file_id)
            for file_id in prediction.get("ranked_file_ids", [])[:5]
        ]
        review.append(
            {
                "ordinal": row["ordinal"],
                "family": query_families[int(row["ordinal"])],
                "query": request.get("text"),
                "relevant": relevant_paths,
                "top_five": top_five,
                "metrics": _review_metrics(relevant_paths, top_five),
                "owner_review": None,
            }
        )
    return review


def _run_candidate(
    ledger: Ledger, *, selection_id: str, eval_set_id: str, candidate_count: int,
    candidate: dict[str, str], root: Path, candidate_snapshot: dict[str, dict[str, Any]],
    query_families: list[str],
) -> dict[str, Any]:
    _assert_candidate_snapshot(root, candidate_snapshot)
    job = create_evidence_job(
        ledger,
        workflow=candidate["workflow"],
        policy=candidate["policy"],
        selection_id=selection_id,
    )
    job_result = run_job(
        ledger, job["job_id"], worker_id=f"m9-private-{candidate['name']}",
        resource_profile=candidate["profile"],
    )
    if job_result["state"] != "completed" or job_result["counts"].get("failed", 0):
        raise GateError("a local model enrichment job did not complete")
    _assert_candidate_snapshot(root, candidate_snapshot)
    release = _release(ledger, candidate)
    coverage = _vector_coverage(ledger, selection_id, release)
    if (
        coverage["selected_count"] != candidate_count
        or coverage["vector_count"] != coverage["selected_count"]
    ):
        raise GateError("complete vector coverage was not achieved")
    evaluation = run_evaluation(
        ledger, eval_set_id, release["release_id"], resource_profile=candidate["profile"]
    )
    if evaluation["state"] != "completed" or evaluation["metrics"]["failed_items"]:
        raise GateError("a local model evaluation did not complete")
    _assert_candidate_snapshot(root, candidate_snapshot)
    report = evaluation_report(ledger, evaluation["eval_run_id"])
    private_review = _private_top_five_review(
        ledger, evaluation["eval_run_id"], query_families
    )
    return {
        "name": candidate["name"],
        "profile": candidate["profile"],
        "job": job_result,
        "coverage": coverage,
        "measurements": _job_measurements(ledger, job["job_id"]),
        "vector_storage": _vector_storage(ledger, selection_id, release),
        "evaluation": report,
        "per_family_outcomes": _family_outcomes(private_review),
        "private_top_five_review": private_review,
    }


def _verify_reuse(ledger: Ledger, *, selection_id: str) -> dict[str, Any]:
    results = []
    for candidate in CANDIDATES:
        job = create_evidence_job(
            ledger,
            workflow=candidate["workflow"], policy=candidate["policy"], selection_id=selection_id,
        )
        result = run_job(
            ledger, job["job_id"], worker_id=f"m9-private-reuse-{candidate['name']}",
            resource_profile=candidate["profile"],
        )
        if job["item_count"] != 0 or result["processed"] != 0 or result["state"] != "completed":
            raise GateError("unchanged evidence reuse did not produce a zero-item run")
        results.append({"name": candidate["name"], "item_count": job["item_count"], "processed": result["processed"]})
    return {"verified": True, "models": results}


def _private_report(
    *, manifest: dict[str, Any], prepared_only: bool, candidates: list[dict[str, Any]],
    reuse: dict[str, Any] | None, diagnostics: dict[str, Any], baseline: dict[str, Any],
    selection: dict[str, Any],
) -> str:
    family_counts: dict[str, int] = {}
    for query in manifest["queries"]:
        family = query["family"]
        family_counts[family] = family_counts.get(family, 0) + 1
    body = {
        "schema_version": 1,
        "kind": "m9-private-text-qualification-gate-0",
        "limits": {
            "max_candidates": MAX_CANDIDATES,
            "required_queries": REQUIRED_QUERIES,
            "max_candidate_bytes": MAX_CANDIDATE_BYTES,
            "max_root_files": MAX_ROOT_FILES,
            "max_root_bytes": MAX_ROOT_BYTES,
            "max_private_manifest_bytes": MAX_PRIVATE_MANIFEST_BYTES,
        },
        "corpus": {
            "candidate_count": len(manifest["candidate_paths"]),
            "query_count": len(manifest["queries"]),
            "candidate_bytes": manifest["_gate0_candidate_bytes"],
            "root_file_count": manifest["_gate0_root_file_count"],
            "root_bytes": manifest["_gate0_root_bytes"],
            "manifest_sha256": manifest["_gate0_manifest_sha256"],
            "candidate_snapshot_hash": manifest["_gate0_candidate_snapshot_hash"],
            "query_family_counts": family_counts,
            "freeze_attestation": manifest["gate0_attestation"],
        },
        "prepared_only": prepared_only,
        "offline": {
            "huggingface_offline": True,
            "transformers_offline": True,
            "cloud_calls": 0,
            "bytes_uploaded": 0,
        },
        "baseline": _private_baseline_record(baseline),
        "agent_summary": {
            "selection_id": selection["selection_id"],
            "snapshot_hash": selection["snapshot_hash"],
            "row_count": selection["row_count"],
            "byte_count": selection["byte_count"],
            "truncated": selection["truncated"],
            "next_cursor": selection["next_cursor"],
        },
        "candidates": candidates,
        "fresh_process_reuse": reuse,
        "doctor": diagnostics,
        "selection_decision": "No model winner is selected by Gate 0.",
    }
    return "# M9 Private Text Qualification — Gate 0\n\n```json\n" + json.dumps(
        body, indent=2, sort_keys=True
    ) + "\n```\n"


def _redacted(value: dict[str, Any]) -> None:
    print(json.dumps(value, sort_keys=True, separators=(",", ":")), flush=True)


def _write_private_report(path: Path, content: str) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    descriptor = os.open(path, flags, 0o600)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            descriptor = -1
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
    finally:
        if descriptor >= 0:
            os.close(descriptor)


def _run(args: argparse.Namespace) -> None:
    previous_umask = os.umask(0o077)
    try:
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["TRANSFORMERS_OFFLINE"] = "1"
        root, manifest_path, state_dir, report_path, manifest = _validate_input_paths(args)
        _prepare_private_state(state_dir, reuse=args.verify_reuse)
        if not args.prepare_only and not args.verify_reuse:
            _assert_cached_models()
        ledger_path = state_dir / "ledger.sqlite3"
        with Ledger(ledger_path) as ledger:
            ledger_path.chmod(0o600)
            _bootstrap(ledger)
            baseline = baseline_index(
                ledger, root, hydration_policy="local_only", resource_profile="interactive",
            )
            baseline = _resume_transient_baseline(ledger, baseline)
            if baseline.get("run", {}).get("state") != "complete":
                raise GateError("the bounded local baseline did not complete")
            _assert_candidate_snapshot(root, manifest["_gate0_candidate_snapshot"])
            imported = import_retrieval_manifest(ledger, manifest, root=str(root))
            selection_id = imported.get("selection_id")
            if not isinstance(selection_id, str) or not selection_id:
                raise GateError("the manifest importer did not return its immutable selection handle")
            if imported.get("item_count") != REQUIRED_QUERIES:
                raise GateError("the imported evaluation set did not preserve eight queries")
            summary = selection_summary(ledger, selection_id, limit=5, max_bytes=4096)
            if args.verify_reuse:
                _assert_candidate_snapshot(root, manifest["_gate0_candidate_snapshot"])
                reuse = _verify_reuse(ledger, selection_id=selection_id)
                _redacted({"status": "reuse_verified", "models": len(reuse["models"])})
                return
            if args.prepare_only:
                diagnostics = doctor(ledger)
                if not diagnostics["ok"]:
                    raise GateError("doctor reported ledger errors after preparation")
                _write_private_report(
                    report_path,
                    _private_report(
                        manifest=manifest, prepared_only=True, candidates=[], reuse=None,
                        diagnostics=diagnostics, baseline=baseline, selection=summary,
                    ),
                )
                _redacted({"status": "prepared", "candidate_count": len(manifest["candidate_paths"]), "query_count": REQUIRED_QUERIES})
                return
            results = []
            for candidate in CANDIDATES:
                results.append(_run_candidate(
                    ledger,
                    selection_id=selection_id,
                    eval_set_id=imported["eval_set_id"],
                    candidate_count=int(imported["candidate_count"]),
                    candidate=candidate,
                    root=root,
                    candidate_snapshot=manifest["_gate0_candidate_snapshot"],
                    query_families=[query["family"] for query in manifest["queries"]],
                ))
            command = [
                sys.executable, str(Path(__file__).resolve()), "--root", str(root), "--manifest", str(manifest_path),
                "--state-dir", str(state_dir), "--private-report", str(report_path), "--verify-reuse",
            ]
            completed = subprocess.run(command, text=True, capture_output=True, env=os.environ.copy(), check=False)
            if completed.returncode != 0:
                raise GateError("fresh-process unchanged-evidence verification failed")
            try:
                reuse = json.loads(completed.stdout)
            except json.JSONDecodeError as exc:
                raise GateError("fresh-process reuse verification returned invalid output") from exc
            if reuse.get("status") != "reuse_verified":
                raise GateError("fresh-process unchanged-evidence verification was incomplete")
            diagnostics = doctor(ledger)
            if not diagnostics["ok"]:
                raise GateError("doctor reported ledger errors after qualification")
            _write_private_report(
                report_path,
                _private_report(
                    manifest=manifest, prepared_only=False, candidates=results, reuse=reuse,
                    diagnostics=diagnostics, baseline=baseline, selection=summary,
                ),
            )
        _redacted({"status": "completed", "candidate_count": len(manifest["candidate_paths"]), "query_count": REQUIRED_QUERIES, "models": len(CANDIDATES), "winner_selected": False})
    finally:
        try:
            if 'state_dir' in locals() and state_dir.exists():
                _secure_private_state(state_dir)
        finally:
            os.umask(previous_umask)


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the private M9 Gate-0 text qualification.")
    parser.add_argument("--root", required=True, help="Exact private corpus root; never inferred.")
    parser.add_argument("--manifest", required=True, help="Private root-relative manifest outside the repository.")
    parser.add_argument("--state-dir", required=True, help="New or empty private ledger directory outside the repository.")
    parser.add_argument("--private-report", required=True, help="New detailed report path outside the repository and corpus root.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--prepare-only", action="store_true", help="Validate/index/import without model work.")
    mode.add_argument("--verify-reuse", action="store_true", help=argparse.SUPPRESS)
    return parser.parse_args()


def main() -> None:
    try:
        _run(_arguments())
    except (GateError, OSError, ValueError, subprocess.SubprocessError):
        _redacted({"status": "failed", "reason": "gate_validation_or_execution_error"})
        raise SystemExit(2)


if __name__ == "__main__":
    main()
