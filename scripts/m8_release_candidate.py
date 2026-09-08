#!/usr/bin/env python3
"""Run one disposable, offline M8 streaming-executor release candidate.

This runner deliberately creates its own non-personal text corpus below an
empty caller-supplied work directory.  It never accepts an existing root or
ledger, never enables network access, and leaves the run directory intact for
inspection.  The report is a compact receipt, not a benchmark selection.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any


REPOSITORY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY / "src"))

from pfi.db import Ledger  # noqa: E402
from pfi.jobs import register_policy, register_provider  # noqa: E402
from pfi.knowledge import register_workflow  # noqa: E402
from pfi.maintenance import doctor  # noqa: E402
import pfi.runs as runs_module  # noqa: E402


FILE_COUNT_MINIMUM = 251
FILE_COUNT_MAXIMUM = 300
WORKFLOW = "text-retrieval-bge-small-segments"
POLICY = "local-document-segments"
EMBEDDING_KIND = "embedding.text.segment"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _source_manifest(root: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for path in sorted(item for item in root.rglob("*") if item.is_file()):
        stat = path.stat()
        rows.append({
            "relative_path": str(path.relative_to(root)),
            "sha256": _sha256(path),
            "byte_size": stat.st_size,
            "mtime_ns": stat.st_mtime_ns,
        })
    return rows


def _materialize_corpus(root: Path, *, file_count: int) -> None:
    subjects = (
        "garden planning and native prairie restoration",
        "municipal budget meeting and transit timetable",
        "open source software release notes and regression testing",
        "museum exhibit catalog and historical correspondence",
        "public health survey methods and privacy safeguards",
        "weather observation archive and watershed measurements",
    )
    for index in range(file_count):
        directory = root / ("alpha" if index % 2 else "beta") / f"set-{index % 7:02d}"
        directory.mkdir(parents=True, exist_ok=True)
        subject = subjects[index % len(subjects)]
        body = (
            f"Disposable release-candidate document {index}.\n\n"
            f"This non-personal fixture concerns {subject}. "
            "It exists only to exercise bounded local extraction, segment embedding, "
            "durable batch receipts, and resume behavior.\n"
        )
        (directory / f"record-{index:03d}.txt").write_text(body, encoding="utf-8")


def _bootstrap(ledger: Ledger) -> None:
    register_workflow(ledger, REPOSITORY / "config/workflows/text-retrieval-bge-small-segments.json")
    register_provider(ledger, REPOSITORY / "config/providers/native-text.json")
    register_provider(ledger, REPOSITORY / "config/providers/bge-small-en-v1.5-segments.json")
    register_policy(ledger, REPOSITORY / "config/policies/local-document-segments.v1.json")


def _rows(ledger: Ledger, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    return [dict(row) for row in ledger.connection.execute(sql, params).fetchall()]


def _assert(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def _release_rows(ledger: Ledger, run_id: str) -> list[dict[str, Any]]:
    rows = _rows(
        ledger,
        """
        SELECT release_id, selection_id, job_id, state
        FROM pipeline_releases WHERE run_id=? ORDER BY created_at, release_id
        """,
        (run_id,),
    )
    for row in rows:
        selection = ledger.connection.execute(
            "SELECT item_count FROM selections WHERE selection_id=?", (row["selection_id"],)
        ).fetchone()
        row["selection_item_count"] = int(selection["item_count"])
    return rows


def _attempt_measurements(ledger: Ledger, job_ids: list[str]) -> list[dict[str, Any]]:
    placeholders = ", ".join("?" for _ in job_ids)
    return _rows(
        ledger,
        f"""
        SELECT attempts.item_id, attempts.attempt_number, attempts.state,
               attempts.measurements_json, attempts.result_json
        FROM job_attempts AS attempts
        JOIN job_items AS items ON items.item_id=attempts.item_id
        WHERE items.job_id IN ({placeholders}) AND items.kind=?
        ORDER BY attempts.started_at, attempts.attempt_id
        """,
        (*job_ids, EMBEDDING_KIND),
    )


def _summarize_measurements(rows: list[dict[str, Any]]) -> dict[str, Any]:
    measurements = [json.loads(row["measurements_json"] or "{}") for row in rows]
    results = [json.loads(row["result_json"] or "{}") for row in rows]
    for value in measurements:
        _assert(1 <= int(value["batch_item_count"]) <= 4, "persistent batch count is outside provider bounds")
        _assert(
            0 <= int(value["batch_source_bytes"]) <= 4_194_304,
            "persistent batch source bytes are outside provider bounds",
        )
        _assert(int(value["persistent_worker_start_count"]) >= 1, "missing persistent worker receipt")
        _assert(int(value["worker_peak_memory_bytes"]) > 0, "missing peak worker RSS")
        _assert(float(value["inference_latency_ms"]) >= 0, "negative inference latency")
        _assert(
            1 <= int(value["max_segment_embedding_batch_items"]) <= 4,
            "segment worker batch count is outside provider bounds",
        )
    for value in results:
        _assert(value.get("privacy", {}).get("bytes_uploaded") == 0, "local provider reported upload")
    return {
        "attempt_count": len(rows),
        "persistent_worker_start_counts": sorted({
            int(value["persistent_worker_start_count"]) for value in measurements
        }),
        "batch_item_counts": sorted({int(value["batch_item_count"]) for value in measurements}),
        "segment_worker_batch_item_counts": sorted({
            int(value["max_segment_embedding_batch_items"]) for value in measurements
        }),
        "max_batch_source_bytes": max(int(value["batch_source_bytes"]) for value in measurements),
        "peak_worker_rss_bytes": max(int(value["worker_peak_memory_bytes"]) for value in measurements),
        "ready_worker_rss_bytes": max(int(value["worker_observed_memory_bytes"]) for value in measurements),
        "model_load_ms": max(float(value["model_load_ms"]) for value in measurements),
        "inference_latency_ms_total": sum(float(value["inference_latency_ms"]) for value in measurements),
        "input_token_count": sum(int(value["input_token_count"]) for value in measurements),
        "bytes_uploaded": sum(int(value.get("privacy", {}).get("bytes_uploaded", 0)) for value in results),
    }


def _spec(root: Path, *, file_count: int) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "roots": [str(root)],
        "index_profile": "baseline",
        "workflows": [{"name": WORKFLOW, "version": "1", "policy": POLICY}],
        "resource_profile": "balanced",
        "limits": {
            # Preview counts directory entries as well as files. Keep this
            # bounded RC root below its declared 300-file envelope so its
            # harmless directory fan-out cannot force the safe fallback path.
            "max_files": FILE_COUNT_MAXIMUM,
            "max_input_bytes": 4_194_304,
            "max_pairwise_comparisons": 10,
            "max_media_items": 1,
            "max_item_input_bytes": 4_194_304,
            "max_declared_peak_bytes": 8_589_934_592,
        },
        "failure_policy": "stop",
        "stop_before": "approval",
    }


def run(work_dir: Path, *, file_count: int) -> dict[str, Any]:
    _assert(work_dir.is_dir(), "work directory must already exist")
    _assert(not any(work_dir.iterdir()), "work directory must be empty")
    _assert(FILE_COUNT_MINIMUM <= file_count <= FILE_COUNT_MAXIMUM, "file count must cross one catalog boundary")
    corpus = work_dir / "corpus"
    state = work_dir / "state"
    corpus.mkdir()
    state.mkdir()
    _materialize_corpus(corpus, file_count=file_count)
    before = _source_manifest(corpus)
    observed_scan_states: list[str] = []
    original_release = runs_module._run_pipeline_release

    def observe_release(*args: Any, **kwargs: Any) -> dict[str, Any]:
        states = [row["state"] for row in args[0].connection.execute("SELECT state FROM scans").fetchall()]
        observed_scan_states.extend(states)
        return original_release(*args, **kwargs)

    with Ledger(state / "ledger.sqlite3") as ledger:
        _bootstrap(ledger)
        runs_module._run_pipeline_release = observe_release
        try:
            first = runs_module.run_spec(ledger, _spec(corpus, file_count=file_count), worker_id="m8-release-candidate")
        finally:
            runs_module._run_pipeline_release = original_release
        _assert(first["run"]["state"] == "complete", f"initial RunSpec did not complete: {first['run']['state']}")
        releases = _release_rows(ledger, first["run"]["run_id"])
        _assert(len(releases) == 2, "catalog did not create two durable release records")
        _assert({row["selection_item_count"] for row in releases} == {250, file_count - 250}, "unexpected release sizes")
        _assert(all(row["state"] == "complete" for row in releases), "a durable release did not complete")
        _assert(observed_scan_states == ["running", "running"], "release work did not begin during scan")
        job_ids = [str(row["job_id"]) for row in releases]
        attempts = _attempt_measurements(ledger, job_ids)
        _assert(len(attempts) == file_count, "not every generated file has one segment attempt")
        _assert({row["state"] for row in attempts} == {"completed"}, "segment attempt did not complete")
        metrics = _summarize_measurements(attempts)
        _assert(metrics["persistent_worker_start_counts"] == [1], "worker reloaded during one executor session")
        _assert(max(metrics["batch_item_counts"]) > 1, "executor did not execute a multi-item persistent batch")
        _assert(
            max(metrics["segment_worker_batch_item_counts"]) > 1,
            "segment worker did not execute a multi-item model batch",
        )
        before_resume = {
            "release_ids": [row["release_id"] for row in releases],
            "selection_ids": [row["selection_id"] for row in releases],
            "job_ids": job_ids,
            "attempt_count": len(attempts),
            "artifact_count": ledger.connection.execute("SELECT COUNT(*) FROM artifacts").fetchone()[0],
        }
        resumed = runs_module.run_spec(
            ledger, resume_run_id=first["run"]["run_id"], worker_id="m8-release-candidate-resume"
        )
        _assert(resumed["run"]["state"] == "complete", "completed RunSpec did not resume cleanly")
        after_releases = _release_rows(ledger, first["run"]["run_id"])
        after_attempts = _attempt_measurements(ledger, job_ids)
        after_resume = {
            "release_ids": [row["release_id"] for row in after_releases],
            "selection_ids": [row["selection_id"] for row in after_releases],
            "job_ids": [row["job_id"] for row in after_releases],
            "attempt_count": len(after_attempts),
            "artifact_count": ledger.connection.execute("SELECT COUNT(*) FROM artifacts").fetchone()[0],
        }
        _assert(after_resume == before_resume, "completed work changed during no-op resume")
        mutations = {
            table: int(ledger.connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
            for table in ("proposals", "capability_approvals", "transactions", "operations")
        }
        _assert(not any(mutations.values()), "release candidate created mutation authority or operations")
        diagnostics = doctor(ledger, verify_paths=True)
        _assert(not diagnostics["issues"], f"doctor reported issues: {diagnostics['issues']}")
    after = _source_manifest(corpus)
    _assert(before == after, "release candidate mutated its source corpus")
    return {
        "schema_version": 1,
        "kind": "m8-release-candidate",
        "root_file_count": file_count,
        "source_manifest_unchanged": True,
        "release_sizes": sorted(row["selection_item_count"] for row in releases),
        "release_states": [row["state"] for row in releases],
        "release_observed_scan_states": observed_scan_states,
        "measurements": metrics,
        "resume_identity_preserved": True,
        "mutation_counts": mutations,
        "doctor_issue_count": len(diagnostics["issues"]),
        "run_id": first["run"]["run_id"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work-dir", required=True, help="empty disposable directory; never removed by this script")
    parser.add_argument("--file-count", type=int, default=253)
    args = parser.parse_args()
    work_dir = Path(args.work_dir).expanduser().resolve(strict=True)
    report = run(work_dir, file_count=args.file_count)
    report_path = work_dir / "m8-release-candidate-report.json"
    report_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"report": str(report_path), **report}, sort_keys=True))


if __name__ == "__main__":
    main()
