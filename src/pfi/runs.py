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
from .jobs import close_worker_runtimes, create_evidence_job, run_job
from .worker import PersistentJSONLWorker
from .pipeline import (
    _begin_step,
    _finish_step,
    _set_run_state,
    _set_step_handle,
    baseline_index,
    pipeline_run_details,
)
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
                        result = baseline_index(ledger, resume_run_id=step["handle_id"])
                    else:
                        result = baseline_index(
                            ledger, root_path, worker_id=worker_id,
                            max_pairwise_comparisons=limits.get("max_pairwise_comparisons", 2_000_000),
                            max_media_items=limits.get("max_media_items", 5_000),
                            resource_profile=spec["resource_profile"],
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
