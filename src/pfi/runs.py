from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

from .contracts import validate_contract
from .cases import (
    PREVIEW_HARD_MAX_DEPTH,
    PREVIEW_HARD_MAX_ENTRIES,
    attach_run_to_case,
    link_case_object,
    preview_root,
    verify_case_for_run_spec,
)
from .db import Ledger
from .jobs import close_worker_runtimes, create_evidence_job, run_compatible_jobs, run_job
from .worker import PersistentJSONLWorker
from .pipeline import (
    _begin_step,
    _finish_step,
    _set_run_state,
    _set_step_handle,
    baseline_index,
    find_pipeline_release,
    list_pipeline_releases,
    pipeline_run_details,
    register_pipeline_release,
    set_pipeline_release_state,
)
from .search import create_selection
from .util import canonical_json, normalized_path, stable_hash, utc_now


def _load_spec(source: str | Path | dict[str, Any]) -> dict[str, Any]:
    if isinstance(source, dict):
        return source
    return json.loads(Path(source).expanduser().read_text(encoding="utf-8"))


def _resolved_roots(ledger: Ledger, roots: list[str]) -> list[dict[str, str]]:
    resolved: list[dict[str, str]] = []
    for value in roots:
        row = ledger.connection.execute(
            "SELECT root_id, path FROM roots WHERE root_id=?", (value,)
        ).fetchone()
        if row is not None:
            resolved.append(dict(row))
            continue
        path = normalized_path(value)
        resolved.append({"root_id": "", "path": str(path)})
    return resolved


def _create_run(ledger: Ledger, spec: dict[str, Any]) -> str:
    roots = _resolved_roots(ledger, spec["roots"])
    step_names: list[str] = []
    for root_index, _ in enumerate(roots):
        if spec.get("index_profile", "baseline") == "baseline":
            step_names.append(f"index:{root_index}")
        for workflow_index, _ in enumerate(spec.get("workflows", [])):
            step_names.append(f"workflow:{root_index}:{workflow_index}")
    run_id = str(uuid.uuid4())
    now = utc_now()
    with ledger.transaction() as connection:
        connection.execute(
            """
            INSERT INTO pipeline_runs(
                run_id, kind, schema_version, root_ids_json, spec_json, spec_hash,
                state, started_at, updated_at
            ) VALUES(?, 'agent-run-spec', 1, ?, ?, ?, 'pending', ?, ?)
            """,
            (
                run_id, canonical_json([root["root_id"] or root["path"] for root in roots]),
                canonical_json(spec), stable_hash(spec), now, now,
            ),
        )
        for ordinal, name in enumerate(step_names):
            connection.execute(
                """
                INSERT INTO pipeline_steps(step_id, run_id, ordinal, name, state, updated_at)
                VALUES(?, ?, ?, ?, 'pending', ?)
                """,
                (str(uuid.uuid4()), run_id, ordinal, name, now),
            )
    return run_id


def _root_after_index(ledger: Ledger, path: str) -> dict[str, Any]:
    row = ledger.connection.execute("SELECT * FROM roots WHERE path=?", (path,)).fetchone()
    if row is None:
        raise RuntimeError(f"baseline index did not register root: {path}")
    return dict(row)


def _enforce_root_limits(ledger: Ledger, root_id: str, limits: dict[str, int]) -> None:
    row = ledger.connection.execute(
        """
        SELECT COUNT(*) AS file_count, COALESCE(SUM(byte_size), 0) AS input_bytes
        FROM files WHERE root_id=? AND status='active'
        """,
        (root_id,),
    ).fetchone()
    if limits.get("max_files") is not None and row["file_count"] > limits["max_files"]:
        raise ValueError(f"root contains {row['file_count']} files, above RunSpec max_files")
    if limits.get("max_input_bytes") is not None and row["input_bytes"] > limits["max_input_bytes"]:
        raise ValueError(f"root contains {row['input_bytes']} bytes, above RunSpec max_input_bytes")


def _streaming_admission(path: str, limits: dict[str, int]) -> dict[str, Any]:
    """Bounded, read-only admission gate for future early provider release.

    A truncated or inaccessible preview is deliberately ineligible: the
    ordinary post-index RunSpec path remains available, but no provider work
    may begin early while the file or byte envelope is uncertain.
    """
    requested_file_limit = limits.get("max_files")
    entry_limit = PREVIEW_HARD_MAX_ENTRIES
    if requested_file_limit is not None:
        entry_limit = min(PREVIEW_HARD_MAX_ENTRIES, requested_file_limit + 1)
    preview = preview_root(
        path, max_entries=entry_limit, max_depth=PREVIEW_HARD_MAX_DEPTH,
    )
    reasons: list[str] = []
    if preview["truncated"]:
        reasons.append("root preview was truncated")
    if preview["inaccessible_count"]:
        reasons.append("root preview has inaccessible entries")
    if preview["placeholder_count"]:
        reasons.append("root preview has placeholder material")
    if requested_file_limit is not None and preview["file_count"] > requested_file_limit:
        reasons.append(
            f"root preview has {preview['file_count']} files above RunSpec max_files {requested_file_limit}"
        )
    requested_bytes = limits.get("max_input_bytes")
    if requested_bytes is not None and preview["total_bytes"] > requested_bytes:
        reasons.append(
            f"root preview has {preview['total_bytes']} bytes above RunSpec max_input_bytes {requested_bytes}"
        )
    return {
        "eligible": not reasons,
        "reasons": reasons,
        "preview": {
            key: preview[key] for key in (
                "file_count", "total_bytes", "truncated", "entry_limit", "max_depth",
                "inaccessible_count", "placeholder_count",
            )
        },
    }


def _release_result_state(job_state: str) -> str:
    if job_state == "completed":
        return "complete"
    if job_state == "failed":
        return "failed"
    if job_state == "cancelled":
        return "cancelled"
    return "partial"


def _compact_release_summary(ledger: Ledger, release: dict[str, Any]) -> dict[str, Any]:
    """Return a small, durable-job-backed executor receipt for one release."""
    job_id = release.get("job_id")
    job = (
        ledger.connection.execute("SELECT state FROM jobs WHERE job_id=?", (job_id,)).fetchone()
        if job_id else None
    )
    item_counts = {
        row["state"]: int(row["count"])
        for row in ledger.connection.execute(
            "SELECT state, COUNT(*) AS count FROM job_items WHERE job_id=? GROUP BY state",
            (job_id,),
        ).fetchall()
    } if job_id else {}
    attempt_counts = {
        row["state"]: int(row["count"])
        for row in ledger.connection.execute(
            """
            SELECT attempts.state, COUNT(*) AS count
            FROM job_attempts AS attempts
            JOIN job_items AS items ON items.item_id=attempts.item_id
            WHERE items.job_id=? GROUP BY attempts.state
            """,
            (job_id,),
        ).fetchall()
    } if job_id else {}
    return {
        "release_id": release["release_id"],
        "job_id": job_id,
        "selection_id": release["selection_id"],
        "release_state": release["state"],
        "job_state": job["state"] if job is not None else None,
        "item_states": item_counts,
        "attempt_states": attempt_counts,
    }


def _run_pipeline_release(
    ledger: Ledger,
    release: dict[str, Any],
    *,
    worker_id: str,
    resource_profile: str,
    limits: dict[str, int],
    worker_runtimes: dict[str, PersistentJSONLWorker],
) -> dict[str, Any]:
    """Run one already-persisted release without recreating its selection or job."""
    job_id = release["job_id"]
    if not job_id:
        raise ValueError(f"pipeline release {release['release_id']} has no durable job")
    set_pipeline_release_state(ledger, release["release_id"], "running")
    try:
        result = run_job(
            ledger, job_id, worker_id=worker_id, resource_profile=resource_profile,
            resource_limits={
                key: value for key, value in limits.items()
                if key in {"max_item_input_bytes", "max_declared_peak_bytes"}
            },
            worker_runtimes=worker_runtimes,
        )
    except Exception:
        set_pipeline_release_state(ledger, release["release_id"], "failed")
        raise
    state = _release_result_state(result["state"])
    updated = set_pipeline_release_state(ledger, release["release_id"], state)
    return {"release": updated, "job": result}


def _run_spec(
    ledger: Ledger,
    source: str | Path | dict[str, Any] | None = None,
    *,
    resume_run_id: str | None = None,
    worker_id: str = "pfi-runspec",
    worker_runtimes: dict[str, PersistentJSONLWorker],
) -> dict[str, Any]:
    if resume_run_id:
        parent = ledger.connection.execute(
            "SELECT * FROM pipeline_runs WHERE run_id=? AND kind='agent-run-spec'", (resume_run_id,)
        ).fetchone()
        if parent is None:
            raise ValueError(f"unknown RunSpec run: {resume_run_id}")
        spec = validate_contract("run-spec", json.loads(parent["spec_json"]))
        run_id = resume_run_id
    else:
        if source is None:
            raise ValueError("a RunSpec is required when not resuming")
        spec = validate_contract("run-spec", _load_spec(source))
        if spec.get("case_id"):
            verify_case_for_run_spec(ledger, spec["case_id"], spec)
        run_id = _create_run(ledger, spec)
        if spec.get("case_id"):
            attach_run_to_case(ledger, spec["case_id"], run_id)
    roots = _resolved_roots(ledger, spec["roots"])
    limits = {key: int(value) for key, value in spec.get("limits", {}).items()}
    failures: list[str] = []
    _set_run_state(ledger, run_id, "running")
    for root_index, root in enumerate(roots):
        root_path = root["path"]
        streaming_admission = (
            _streaming_admission(root_path, limits)
            if spec.get("index_profile", "baseline") == "baseline" and spec.get("workflows")
            else None
        )
        streaming_enabled = bool(streaming_admission and streaming_admission["eligible"])
        streaming_fallback_required = False
        streaming_pause_receipts: list[dict[str, Any]] = []

        def record_resource_pause(release: dict[str, Any], result: dict[str, Any]) -> None:
            pause = result.get("resource_pause")
            if pause is not None:
                streaming_pause_receipts.append({
                    "release_id": release["release_id"],
                    "step_id": release["step_id"],
                    "job_id": release["job_id"],
                    "pause": pause,
                })

        def release_catalog_checkpoint(checkpoint: dict[str, Any]) -> None:
            """Create immutable releases, then drain their compatible items together."""
            nonlocal streaming_fallback_required
            file_ids = list(checkpoint.get("hash_ready_file_ids", []))
            if set(file_ids) != set(checkpoint.get("file_ids", [])):
                # A stale, unreadable, or placeholder source stays on the
                # established whole-root path.  Do not call it completed just
                # because other members of this committed batch were ready.
                streaming_fallback_required = True
            if not file_ids:
                return
            checkpoint_releases: list[dict[str, Any]] = []
            for workflow_index, workflow in enumerate(spec.get("workflows", [])):
                workflow_name = f"workflow:{root_index}:{workflow_index}"
                workflow_step = ledger.connection.execute(
                    "SELECT * FROM pipeline_steps WHERE run_id=? AND name=?",
                    (run_id, workflow_name),
                ).fetchone()
                if workflow_step is None:
                    raise RuntimeError(f"RunSpec workflow step is missing: {workflow_name}")
                identity = {
                    "scan_id": checkpoint["scan_id"],
                    "file_ids": file_ids,
                    "workflow": workflow["name"],
                    "workflow_version": workflow.get("version"),
                    "policy": workflow["policy"],
                }
                release = find_pipeline_release(
                    ledger,
                    step_id=workflow_step["step_id"],
                    scan_id=checkpoint["scan_id"],
                    checkpoint_identity=identity,
                )
                if release is None:
                    selection = create_selection(
                        ledger,
                        file_ids=file_ids,
                        root_id=checkpoint["root_id"],
                        query={
                            "type": "runspec-stream-release",
                            "run_id": run_id,
                            "step_id": workflow_step["step_id"],
                            "checkpoint_hash": stable_hash(identity),
                        },
                    )
                    job = create_evidence_job(
                        ledger,
                        workflow=workflow["name"], workflow_version=workflow.get("version"),
                        policy=workflow["policy"], selection_id=selection["selection_id"],
                    )
                    release = register_pipeline_release(
                        ledger,
                        run_id=run_id,
                        step_id=workflow_step["step_id"],
                        scan_id=checkpoint["scan_id"],
                        checkpoint_identity=identity,
                        selection_id=selection["selection_id"],
                        job_id=job["job_id"],
                    )
                checkpoint_releases.append(release)
            runnable = [release for release in checkpoint_releases if release["state"] != "complete"]
            if not runnable:
                return
            if len(runnable) == 1:
                executed = _run_pipeline_release(
                    ledger, runnable[0], worker_id=worker_id,
                    resource_profile=spec["resource_profile"], limits=limits,
                    worker_runtimes=worker_runtimes,
                )
                record_resource_pause(runnable[0], executed["job"])
                return
            for release in runnable:
                set_pipeline_release_state(ledger, release["release_id"], "running")
            try:
                results = run_compatible_jobs(
                    ledger, [release["job_id"] for release in runnable if release["job_id"]],
                    worker_id=worker_id, resource_profile=spec["resource_profile"],
                    resource_limits={
                        key: value for key, value in limits.items()
                        if key in {"max_item_input_bytes", "max_declared_peak_bytes"}
                    },
                    worker_runtimes=worker_runtimes,
                )
            except Exception:
                for release in runnable:
                    set_pipeline_release_state(ledger, release["release_id"], "failed")
                raise
            for release in runnable:
                result = results[release["job_id"]]
                updated = set_pipeline_release_state(
                    ledger, release["release_id"], _release_result_state(result["state"])
                )
                record_resource_pause(updated, result)

        if spec.get("index_profile", "baseline") == "baseline":
            name = f"index:{root_index}"
            step = ledger.connection.execute(
                "SELECT * FROM pipeline_steps WHERE run_id=? AND name=?", (run_id, name)
            ).fetchone()
            if step["state"] != "complete":
                step, attempt_id = _begin_step(
                    ledger, run_id, name,
                    handle_type=step["handle_type"], handle_id=step["handle_id"],
                )
                try:
                    if step["handle_type"] == "pipeline-run" and step["handle_id"]:
                        result = baseline_index(
                            ledger, resume_run_id=step["handle_id"],
                            on_catalog_checkpoint=(
                                release_catalog_checkpoint if streaming_enabled else None
                            ),
                        )
                    else:
                        result = baseline_index(
                            ledger, root_path, worker_id=worker_id,
                            max_pairwise_comparisons=limits.get("max_pairwise_comparisons", 2_000_000),
                            max_media_items=limits.get("max_media_items", 5_000),
                            resource_profile=spec["resource_profile"],
                            on_catalog_checkpoint=(
                                release_catalog_checkpoint if streaming_enabled else None
                            ),
                        )
                        _set_step_handle(
                            ledger, step["step_id"], attempt_id,
                            handle_type="pipeline-run", handle_id=result["run"]["run_id"],
                        )
                    state = "complete" if result["run"]["state"] == "complete" else "partial"
                    _finish_step(
                        ledger, step["step_id"], attempt_id, state,
                        result={
                            "run_id": result["run"]["run_id"],
                            "state": result["run"]["state"],
                            "streaming_admission": streaming_admission,
                        },
                    )
                    if state != "complete":
                        failures.append(f"{name}: {result['run']['state']}")
                except Exception as exc:
                    _finish_step(ledger, step["step_id"], attempt_id, "failed", error=str(exc))
                    failures.append(f"{name}: {exc}")
                    if spec.get("failure_policy", "stop") == "stop":
                        _set_run_state(ledger, run_id, "failed", error=str(exc))
                        return pipeline_run_details(ledger, run_id)
        current_root = _root_after_index(ledger, root_path) if not root["root_id"] else root
        if spec.get("case_id") and not resume_run_id:
            link_case_object(
                ledger, spec["case_id"], link_type="root",
                target_id=current_root["root_id"], actor="pfi-runspec",
                note="runspec-root",
            )
        try:
            _enforce_root_limits(ledger, current_root["root_id"], limits)
        except ValueError as exc:
            failures.append(f"root:{root_index}: {exc}")
            if spec.get("failure_policy", "stop") == "stop":
                _set_run_state(ledger, run_id, "failed", error=str(exc))
                return pipeline_run_details(ledger, run_id)
            continue
        for workflow_index, workflow in enumerate(spec.get("workflows", [])):
            name = f"workflow:{root_index}:{workflow_index}"
            step = ledger.connection.execute(
                "SELECT * FROM pipeline_steps WHERE run_id=? AND name=?", (run_id, name)
            ).fetchone()
            if step["state"] == "complete":
                continue
            if streaming_enabled and not streaming_fallback_required:
                step, attempt_id = _begin_step(
                    ledger, run_id, name,
                    handle_type=step["handle_type"], handle_id=step["handle_id"],
                )
                try:
                    releases = [
                        release for release in list_pipeline_releases(ledger, run_id)
                        if release["step_id"] == step["step_id"]
                    ]
                    resource_pauses = [
                        receipt for receipt in streaming_pause_receipts
                        if receipt["step_id"] == step["step_id"]
                    ]
                    # A retryable resource pause is a deliberate backpressure
                    # boundary. Do not spin the same job again at the end of
                    # this executor session; a later RunSpec resume gets a new
                    # lease/attempt and preserves this receipt.
                    if not resource_pauses:
                        for release in releases:
                            if release["state"] != "complete":
                                executed = _run_pipeline_release(
                                    ledger, release, worker_id=worker_id,
                                    resource_profile=spec["resource_profile"], limits=limits,
                                    worker_runtimes=worker_runtimes,
                                )
                                record_resource_pause(release, executed["job"])
                        resource_pauses = [
                            receipt for receipt in streaming_pause_receipts
                            if receipt["step_id"] == step["step_id"]
                        ]
                    releases = [
                        release for release in list_pipeline_releases(ledger, run_id)
                        if release["step_id"] == step["step_id"]
                    ]
                    states: dict[str, int] = {}
                    for release in releases:
                        states[release["state"]] = states.get(release["state"], 0) + 1
                    state = "complete" if not releases or states == {"complete": len(releases)} else "partial"
                    if states.get("cancelled"):
                        state = "cancelled"
                    _set_step_handle(
                        ledger, step["step_id"], attempt_id,
                        handle_type="pipeline-release-registry", handle_id=run_id,
                    )
                    _finish_step(
                        ledger, step["step_id"], attempt_id, state,
                        result={
                            "release_count": len(releases),
                            "release_states": states,
                            "release_summaries": [
                                _compact_release_summary(ledger, release) for release in releases
                            ],
                            "resource_pauses": resource_pauses,
                            "streaming_admission": streaming_admission,
                        },
                    )
                    if resource_pauses:
                        failures.append(f"{name}: resource pause")
                        _set_run_state(ledger, run_id, "running", error=failures[-1])
                        return pipeline_run_details(ledger, run_id)
                    if state == "cancelled":
                        _set_run_state(ledger, run_id, "cancelled", error=f"{name}: cancelled")
                        return pipeline_run_details(ledger, run_id)
                    if state != "complete":
                        failures.append(f"{name}: streaming releases {states}")
                        if spec.get("failure_policy", "stop") == "stop":
                            _set_run_state(ledger, run_id, "failed", error=failures[-1])
                            return pipeline_run_details(ledger, run_id)
                except Exception as exc:
                    _finish_step(ledger, step["step_id"], attempt_id, "failed", error=str(exc))
                    failures.append(f"{name}: {exc}")
                    if spec.get("failure_policy", "stop") == "stop":
                        _set_run_state(ledger, run_id, "failed", error=str(exc))
                        return pipeline_run_details(ledger, run_id)
                continue
            step, attempt_id = _begin_step(
                ledger, run_id, name,
                handle_type=step["handle_type"], handle_id=step["handle_id"],
            )
            try:
                if step["handle_type"] == "job" and step["handle_id"]:
                    job_id = step["handle_id"]
                else:
                    job = create_evidence_job(
                        ledger, workflow=workflow["name"], workflow_version=workflow.get("version"),
                        policy=workflow["policy"], root_id=current_root["root_id"],
                    )
                    job_id = job["job_id"]
                    _set_step_handle(
                        ledger, step["step_id"], attempt_id, handle_type="job", handle_id=job_id
                    )
                result = run_job(
                    ledger, job_id, worker_id=worker_id, resource_profile=spec["resource_profile"],
                    resource_limits={
                        key: value for key, value in limits.items()
                        if key in {"max_item_input_bytes", "max_declared_peak_bytes"}
                    },
                    worker_runtimes=worker_runtimes,
                )
                state = "complete" if result["state"] == "completed" else "partial"
                _finish_step(
                    ledger, step["step_id"], attempt_id, state,
                    result={"job_id": job_id, "state": result["state"], "resource_pause": result["resource_pause"]},
                )
                if state != "complete":
                    failures.append(f"{name}: {result['state']}")
                    if result["resource_pause"] is not None:
                        _set_run_state(ledger, run_id, "running", error=failures[-1])
                        return pipeline_run_details(ledger, run_id)
            except Exception as exc:
                _finish_step(ledger, step["step_id"], attempt_id, "failed", error=str(exc))
                failures.append(f"{name}: {exc}")
                if spec.get("failure_policy", "stop") == "stop":
                    _set_run_state(ledger, run_id, "failed", error=str(exc))
                    return pipeline_run_details(ledger, run_id)
    _set_run_state(
        ledger, run_id, "partial" if failures else "complete",
        error="; ".join(failures[:20]) if failures else None,
    )
    return pipeline_run_details(ledger, run_id)


def run_spec(
    ledger: Ledger,
    source: str | Path | dict[str, Any] | None = None,
    *,
    resume_run_id: str | None = None,
    worker_id: str = "pfi-runspec",
) -> dict[str, Any]:
    """Run one bounded specification with one explicit persistent-worker session."""
    worker_runtimes: dict[str, PersistentJSONLWorker] = {}
    try:
        return _run_spec(
            ledger, source, resume_run_id=resume_run_id, worker_id=worker_id,
            worker_runtimes=worker_runtimes,
        )
    finally:
        close_worker_runtimes(worker_runtimes)
