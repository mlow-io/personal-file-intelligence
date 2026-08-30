#!/usr/bin/env python3
"""Run the deliberately small, private-only M9 text-retrieval Gate 0.

This runner is intentionally not a general indexing command.  It accepts one
explicit, small root and one owner-authored manifest, refuses repository-backed
private artifacts, and produces redacted terminal output.  The durable ledger
and detailed report stay in user-selected private locations.
"""
from __future__ import annotations

import argparse
import json
import math
import os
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


MAX_CANDIDATES = 12
REQUIRED_QUERIES = 8
MAX_CANDIDATE_BYTES = 50 * 1024 * 1024
MAX_ROOT_FILES = 500
MAX_ROOT_BYTES = 500 * 1024 * 1024
MAX_PRIVATE_MANIFEST_BYTES = 256 * 1024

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
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise GateError("private manifest is unreadable") from exc
    if not isinstance(manifest, dict):
        raise GateError("private manifest must be an object")
    candidates = manifest.get("candidate_paths")
    queries = manifest.get("queries")
    if not isinstance(candidates, list) or not candidates or len(candidates) > MAX_CANDIDATES:
        raise GateError("private manifest candidate count is outside the Gate-0 limit")
    if not isinstance(queries, list) or len(queries) != REQUIRED_QUERIES:
        raise GateError("private manifest must contain exactly eight queries")
    for query in queries:
        relevant = query.get("relevant_paths") if isinstance(query, dict) else None
        if not isinstance(relevant, dict) or not relevant:
            raise GateError("every private query requires graded relevant paths")
        for grade in relevant.values():
            try:
                numeric = float(grade)
            except (TypeError, ValueError) as exc:
                raise GateError("private relevance grades must be 1, 2, or 3") from exc
            if not math.isfinite(numeric) or numeric not in {1.0, 2.0, 3.0}:
                raise GateError("private relevance grades must be 1, 2, or 3")
    normalized = [_relative_candidate(value) for value in candidates]
    if len(normalized) != len(set(normalized)):
        raise GateError("private manifest candidates must be unique")
    return {**manifest, "candidate_paths": normalized}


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
    if _inside(state_dir, root) or _inside(report, root):
        raise GateError("private state and report must not be written into the corpus root")
    if not report.parent.is_dir() or _inside(report.parent, REPOSITORY):
        raise GateError("private report parent must be an existing directory outside the repository")
    if report.exists():
        raise GateError("private report already exists; choose a new explicit path")
    if state_dir.exists() and any(state_dir.iterdir()):
        if not args.verify_reuse:
            raise GateError("private state directory must be new or empty")
    elif not state_dir.exists() and not args.verify_reuse:
        state_dir.mkdir(parents=True, mode=0o700)
    elif args.verify_reuse and not state_dir.exists():
        raise GateError("reuse verification requires the existing private state directory")
    manifest = _read_manifest(manifest_path)
    root_count, root_bytes = _root_inventory(root)
    candidate_bytes = 0
    for relative in manifest["candidate_paths"]:
        unresolved = root / relative
        if unresolved.is_symlink():
            raise GateError("private manifest candidates cannot be symbolic links")
        candidate = unresolved.resolve(strict=True)
        if not _inside(candidate, root) or not candidate.is_file():
            raise GateError("private manifest references an invalid candidate")
        candidate_bytes += candidate.stat().st_size
    if candidate_bytes > MAX_CANDIDATE_BYTES:
        raise GateError("private manifest candidates exceed the Gate-0 byte limit")
    manifest["_gate0_root_file_count"] = root_count
    manifest["_gate0_root_bytes"] = root_bytes
    manifest["_gate0_candidate_bytes"] = candidate_bytes
    return root, manifest_path, state_dir, report, manifest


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
    return {
        "embedding_attempts": len(measurements),
        "truncated_attempts": sum(bool(value.get("truncated")) for value in measurements),
        "input_tokens": sum(int(value.get("input_token_count") or 0) for value in measurements),
        "inference_latency_ms_total": sum(float(value.get("inference_latency_ms") or 0) for value in measurements),
        "worker_peak_memory_bytes": max(peaks, default=0),
        "resource_admissions": [value.get("resource_admission") for value in measurements],
    }


def _run_candidate(
    ledger: Ledger, *, selection_id: str, eval_set_id: str, candidate_count: int,
    candidate: dict[str, str],
) -> dict[str, Any]:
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
    report = evaluation_report(ledger, evaluation["eval_run_id"])
    return {
        "name": candidate["name"],
        "profile": candidate["profile"],
        "job": job_result,
        "coverage": coverage,
        "measurements": _job_measurements(ledger, job["job_id"]),
        "evaluation": report,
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
    reuse: dict[str, Any] | None, diagnostics: dict[str, Any],
) -> str:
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
        },
        "prepared_only": prepared_only,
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
    path.write_text(content, encoding="utf-8")
    path.chmod(0o600)


def _run(args: argparse.Namespace) -> None:
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    root, manifest_path, state_dir, report_path, manifest = _validate_input_paths(args)
    if not args.prepare_only and not args.verify_reuse:
        _assert_cached_models()
    ledger_path = state_dir / "ledger.sqlite3"
    with Ledger(ledger_path) as ledger:
        _bootstrap(ledger)
        baseline = baseline_index(
            ledger, root, hydration_policy="local_only", resource_profile="interactive",
        )
        if baseline.get("run", {}).get("state") != "complete":
            raise GateError("the bounded local baseline did not complete")
        imported = import_retrieval_manifest(ledger, manifest, root=str(root))
        selection_id = imported.get("selection_id")
        if not isinstance(selection_id, str) or not selection_id:
            raise GateError("the manifest importer did not return its immutable selection handle")
        if imported.get("item_count") != REQUIRED_QUERIES:
            raise GateError("the imported evaluation set did not preserve eight queries")
        if args.verify_reuse:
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
                    diagnostics=diagnostics,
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
                diagnostics=diagnostics,
            ),
        )
    _redacted({"status": "completed", "candidate_count": len(manifest["candidate_paths"]), "query_count": REQUIRED_QUERIES, "models": len(CANDIDATES), "winner_selected": False})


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
