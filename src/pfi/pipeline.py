from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .db import Ledger
from .jobs import create_evidence_job, register_policy, register_provider, run_job
from .knowledge import (
    build_exact_duplicate_relationships,
    build_near_duplicate_relationships,
    register_workflow,
)
from .scanner import (
    HYDRATION_POLICIES,
    hash_files,
    recover_expired_scans,
    register_root,
    scan_root,
)
from .search import create_selection
from .util import canonical_json, normalized_path, stable_hash, utc_now


BASELINE_SCHEMA_VERSION = 1
BASELINE_STEPS = (
    "catalog",
    "hash",
    "exact-duplicates",
    "media-fingerprints",
    "near-duplicates",
    "summary",
)
TERMINAL_RUN_STATES = {"complete", "partial", "failed", "cancelled"}
TERMINAL_JOB_STATES = {"completed", "partially_completed", "failed", "cancelled"}


def _json(value: str | None, fallback: Any) -> Any:
    if value is None:
        return fallback
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return fallback


def _validate_baseline_spec(spec: dict[str, Any]) -> None:
    if spec.get("schema_version") != BASELINE_SCHEMA_VERSION:
        raise ValueError("unsupported baseline-index specification version")
    if spec.get("hydration_policy") not in HYDRATION_POLICIES:
        raise ValueError(
            f"hydration_policy must be one of {sorted(HYDRATION_POLICIES)}"
        )
    if spec.get("resource_profile", "balanced") not in {"interactive", "balanced", "overnight"}:
        raise ValueError("resource_profile must be interactive, balanced, or overnight")
    if int(spec.get("audit_rehash_limit", -1)) < 0:
        raise ValueError("audit_rehash_limit must be non-negative")
    if not 1 <= int(spec.get("catalog_batch_size", 0)) <= 5000:
        raise ValueError("catalog_batch_size must be between 1 and 5000")
    if not 1 <= int(spec.get("hash_page_size", 0)) <= 5000:
        raise ValueError("hash_page_size must be between 1 and 5000")
    if not 1 <= int(spec.get("lease_seconds", 0)) <= 86_400:
        raise ValueError("lease_seconds must be between 1 and 86400")
    for field in ("phash_distance", "dhash_distance"):
        if not 0 <= int(spec.get(field, -1)) <= 64:
            raise ValueError(f"{field} must be between 0 and 64")
    if int(spec.get("max_near_files", 0)) < 1:
        raise ValueError("max_near_files must be positive")
    if int(spec.get("max_pairwise_comparisons", -1)) < 0:
        raise ValueError("max_pairwise_comparisons must be non-negative")
    if int(spec.get("max_media_items", -1)) < 0:
        raise ValueError("max_media_items must be non-negative")
def pipeline_run_details(
    ledger: Ledger, run_id: str, *, attempt_limit: int = 100
) -> dict[str, Any]:
    if attempt_limit < 1 or attempt_limit > 1000:
        raise ValueError("attempt_limit must be between 1 and 1000")
    run = ledger.connection.execute(
        "SELECT * FROM pipeline_runs WHERE run_id=?", (run_id,)
    ).fetchone()
    if run is None:
        raise ValueError(f"unknown pipeline run: {run_id}")
    steps = ledger.connection.execute(
        "SELECT * FROM pipeline_steps WHERE run_id=? ORDER BY ordinal", (run_id,)
    ).fetchall()
    attempts = ledger.connection.execute(
        """
        SELECT a.*, s.name AS step_name FROM pipeline_step_attempts a
        JOIN pipeline_steps s ON s.step_id=a.step_id
        WHERE s.run_id=? ORDER BY a.started_at DESC, a.step_attempt_id DESC LIMIT ?
        """,
        (run_id, attempt_limit + 1),
    ).fetchall()
    run_result = dict(run)
    run_result["root_ids"] = _json(run_result.pop("root_ids_json"), [])
    run_result["spec"] = _json(run_result.pop("spec_json"), {})
    step_results = []
    for row in steps:
        item = dict(row)
        item["result"] = _json(item.pop("result_json"), None)
        step_results.append(item)
    attempt_results = []
    for row in attempts[:attempt_limit]:
        item = dict(row)
        item["result"] = _json(item.pop("result_json"), None)
        attempt_results.append(item)
    return {
        "schema_version": 1,
        "run": run_result,
        "steps": step_results,
        "attempts": attempt_results,
        "attempts_truncated": len(attempts) > attempt_limit,
    }


def _create_baseline_run(ledger: Ledger, spec: dict[str, Any]) -> str:
    root = register_root(ledger, spec["root"])
    run_id = str(uuid.uuid4())
    now = utc_now()
    with ledger.transaction() as connection:
        connection.execute(
            """
            INSERT INTO pipeline_runs(
                run_id, kind, schema_version, root_ids_json, spec_json, spec_hash,
                state, started_at, updated_at
            ) VALUES(?, 'baseline-index', ?, ?, ?, ?, 'pending', ?, ?)
            """,
            (
                run_id,
                BASELINE_SCHEMA_VERSION,
                canonical_json([root["root_id"]]),
                canonical_json(spec),
                stable_hash(spec),
                now,
                now,
            ),
        )
        for ordinal, name in enumerate(BASELINE_STEPS):
            connection.execute(
                """
                INSERT INTO pipeline_steps(
                    step_id, run_id, ordinal, name, state, updated_at
                ) VALUES(?, ?, ?, ?, 'pending', ?)
                """,
                (str(uuid.uuid4()), run_id, ordinal, name, now),
            )
    return run_id


def _run_row(ledger: Ledger, run_id: str) -> Any:
    row = ledger.connection.execute(
        "SELECT * FROM pipeline_runs WHERE run_id=?", (run_id,)
    ).fetchone()
    if row is None:
        raise ValueError(f"unknown pipeline run: {run_id}")
    if row["kind"] != "baseline-index":
        raise ValueError(f"pipeline run is not a baseline index: {run_id}")
    return row


def _step_row(ledger: Ledger, run_id: str, name: str) -> Any:
    row = ledger.connection.execute(
        "SELECT * FROM pipeline_steps WHERE run_id=? AND name=?", (run_id, name)
    ).fetchone()
    if row is None:
        raise RuntimeError(f"pipeline step is missing: {name}")
    return row


def register_pipeline_release(
    ledger: Ledger,
    *,
    run_id: str,
    step_id: str,
    scan_id: str,
    checkpoint_identity: dict[str, Any],
    selection_id: str,
    job_id: str | None = None,
) -> dict[str, Any]:
    """Persist or reuse one immutable microbatch release owned by a pipeline step.

    The caller supplies only the committed checkpoint identity (normally scan id,
    ordered file ids, and counters).  Its canonical hash is the idempotency key;
    the registry deliberately does not retain provider request objects.
    """
    if not checkpoint_identity:
        raise ValueError("pipeline release requires a non-empty checkpoint identity")
    checkpoint_hash = stable_hash(checkpoint_identity)
    step = ledger.connection.execute(
        "SELECT run_id FROM pipeline_steps WHERE step_id=?", (step_id,)
    ).fetchone()
    if step is None or step["run_id"] != run_id:
        raise ValueError("pipeline release step does not belong to the requested run")
    scan = ledger.connection.execute(
        "SELECT root_id FROM scans WHERE scan_id=?", (scan_id,)
    ).fetchone()
    if scan is None:
        raise ValueError(f"unknown pipeline release scan: {scan_id}")
    selection = ledger.connection.execute(
        "SELECT root_id FROM selections WHERE selection_id=?", (selection_id,)
    ).fetchone()
    if selection is None:
        raise ValueError(f"unknown pipeline release selection: {selection_id}")
    if selection["root_id"] != scan["root_id"]:
        raise ValueError("pipeline release selection is outside the scan root")
    if job_id is not None and ledger.connection.execute(
        "SELECT 1 FROM jobs WHERE job_id=?", (job_id,)
    ).fetchone() is None:
        raise ValueError(f"unknown pipeline release job: {job_id}")

    now = utc_now()
    with ledger.transaction() as connection:
        existing = connection.execute(
            """
            SELECT * FROM pipeline_releases
            WHERE step_id=? AND scan_id=? AND checkpoint_hash=?
            """,
            (step_id, scan_id, checkpoint_hash),
        ).fetchone()
        if existing is not None:
            if existing["selection_id"] != selection_id or existing["job_id"] != job_id:
                raise ValueError("pipeline release identity is already bound to different durable objects")
            return dict(existing)
        release_id = str(uuid.uuid4())
        connection.execute(
            """
            INSERT INTO pipeline_releases(
                release_id, run_id, step_id, scan_id, checkpoint_hash, selection_id,
                job_id, state, created_at, updated_at
            ) VALUES(?, ?, ?, ?, ?, ?, ?, 'registered', ?, ?)
            """,
            (
                release_id, run_id, step_id, scan_id, checkpoint_hash, selection_id,
                job_id, now, now,
            ),
        )
    return {
        "release_id": release_id,
        "run_id": run_id,
        "step_id": step_id,
        "scan_id": scan_id,
        "checkpoint_hash": checkpoint_hash,
        "selection_id": selection_id,
        "job_id": job_id,
        "state": "registered",
        "created_at": now,
        "updated_at": now,
    }


def list_pipeline_releases(
    ledger: Ledger, run_id: str, *, limit: int = 100,
) -> list[dict[str, Any]]:
    """Return compact durable release records in creation order for one run."""
    if not 1 <= limit <= 1000:
        raise ValueError("pipeline release limit must be between 1 and 1000")
    return [
        dict(row) for row in ledger.connection.execute(
            """
            SELECT * FROM pipeline_releases WHERE run_id=?
            ORDER BY created_at, release_id LIMIT ?
            """,
            (run_id, limit),
        ).fetchall()
    ]


def find_pipeline_release(
    ledger: Ledger,
    *,
    step_id: str,
    scan_id: str,
    checkpoint_identity: dict[str, Any],
) -> dict[str, Any] | None:
    """Find one release by its immutable, canonical checkpoint identity."""
    if not checkpoint_identity:
        raise ValueError("pipeline release requires a non-empty checkpoint identity")
    row = ledger.connection.execute(
        """
        SELECT * FROM pipeline_releases
        WHERE step_id=? AND scan_id=? AND checkpoint_hash=?
        """,
        (step_id, scan_id, stable_hash(checkpoint_identity)),
    ).fetchone()
    return dict(row) if row is not None else None


def set_pipeline_release_state(
    ledger: Ledger, release_id: str, state: str,
) -> dict[str, Any]:
    """Advance the mutable execution receipt without changing release inputs."""
    if state not in {"registered", "dispatched", "running", "complete", "partial", "failed", "cancelled"}:
        raise ValueError(f"unsupported pipeline release state: {state}")
    with ledger.transaction() as connection:
        row = connection.execute(
            "SELECT * FROM pipeline_releases WHERE release_id=?", (release_id,)
        ).fetchone()
        if row is None:
            raise ValueError(f"unknown pipeline release: {release_id}")
        connection.execute(
            "UPDATE pipeline_releases SET state=?, updated_at=? WHERE release_id=?",
            (state, utc_now(), release_id),
        )
        updated = connection.execute(
            "SELECT * FROM pipeline_releases WHERE release_id=?", (release_id,)
        ).fetchone()
    return dict(updated)


def _set_run_state(
    ledger: Ledger, run_id: str, state: str, *, error: str | None = None
) -> None:
    now = utc_now()
    ledger.connection.execute(
        """
        UPDATE pipeline_runs SET state=?, updated_at=?, completed_at=?, error=?
        WHERE run_id=?
        """,
        (state, now, now if state in TERMINAL_RUN_STATES else None, error, run_id),
    )
    ledger.connection.commit()


def _reset_steps_from(ledger: Ledger, run_id: str, ordinal: int) -> None:
    now = utc_now()
    with ledger.transaction() as connection:
        connection.execute(
            """
            UPDATE pipeline_step_attempts
            SET state='abandoned', error=COALESCE(error, 'coordinator resumed this stage'),
                completed_at=?
            WHERE state='running' AND step_id IN (
                SELECT step_id FROM pipeline_steps WHERE run_id=? AND ordinal>=?
            )
            """,
            (now, run_id, ordinal),
        )
        connection.execute(
            """
            UPDATE pipeline_steps SET state='pending', handle_type=NULL, handle_id=NULL,
                result_json=NULL, error=NULL, started_at=NULL, completed_at=NULL, updated_at=?
            WHERE run_id=? AND ordinal>=? AND state<>'pending'
            """,
            (now, run_id, ordinal),
        )


def _prepare_resume(ledger: Ledger, run_id: str) -> None:
    rows = ledger.connection.execute(
        "SELECT * FROM pipeline_steps WHERE run_id=? ORDER BY ordinal", (run_id,)
    ).fetchall()
    restart_ordinal: int | None = None
    for row in rows:
        if row["state"] == "running" and row["handle_type"] not in {"scan", "job"}:
            restart_ordinal = int(row["ordinal"])
            break
        if row["state"] in {"partial", "failed", "cancelled"}:
            restart_ordinal = int(row["ordinal"])
            if row["name"] == "hash":
                result = _json(row["result_json"], {})
                if int(result.get("stale_input_count", 0)):
                    restart_ordinal = 0
            break
    if restart_ordinal is not None:
        _reset_steps_from(ledger, run_id, restart_ordinal)


def _begin_step(
    ledger: Ledger,
    run_id: str,
    name: str,
    *,
    handle_type: str | None = None,
    handle_id: str | None = None,
) -> tuple[Any, str]:
    row = _step_row(ledger, run_id, name)
    if row["state"] == "running":
        attempt = ledger.connection.execute(
            """
            SELECT step_attempt_id FROM pipeline_step_attempts
            WHERE step_id=? AND state='running' ORDER BY attempt_number DESC LIMIT 1
            """,
            (row["step_id"],),
        ).fetchone()
        if attempt is None:
            raise RuntimeError(f"running pipeline step lacks a running attempt: {name}")
        return row, attempt["step_attempt_id"]
    now = utc_now()
    attempt_number = int(row["attempt_count"]) + 1
    attempt_id = str(uuid.uuid4())
    with ledger.transaction() as connection:
        connection.execute(
            """
            UPDATE pipeline_steps SET state='running', attempt_count=?, handle_type=?,
                handle_id=?, result_json=NULL, error=NULL, started_at=?, updated_at=?,
                completed_at=NULL WHERE step_id=?
            """,
            (
                attempt_number,
                handle_type,
                handle_id,
                now,
                now,
                row["step_id"],
            ),
        )
        connection.execute(
            """
            INSERT INTO pipeline_step_attempts(
                step_attempt_id, step_id, attempt_number, state, handle_type,
                handle_id, started_at
            ) VALUES(?, ?, ?, 'running', ?, ?, ?)
            """,
            (
                attempt_id,
                row["step_id"],
                attempt_number,
                handle_type,
                handle_id,
                now,
            ),
        )
    return _step_row(ledger, run_id, name), attempt_id


def _set_step_handle(
    ledger: Ledger,
    step_id: str,
    attempt_id: str,
    *,
    handle_type: str,
    handle_id: str,
) -> None:
    now = utc_now()
    with ledger.transaction() as connection:
        connection.execute(
            """
            UPDATE pipeline_steps SET handle_type=?, handle_id=?, updated_at=?
            WHERE step_id=?
            """,
            (handle_type, handle_id, now, step_id),
        )
        connection.execute(
            """
            UPDATE pipeline_step_attempts SET handle_type=?, handle_id=?
            WHERE step_attempt_id=?
            """,
            (handle_type, handle_id, attempt_id),
        )


def _finish_step(
    ledger: Ledger,
    step_id: str,
    attempt_id: str,
    state: str,
    *,
    result: dict[str, Any] | None = None,
    error: str | None = None,
) -> None:
    now = utc_now()
    result_json = canonical_json(result) if result is not None else None
    with ledger.transaction() as connection:
        connection.execute(
            """
            UPDATE pipeline_steps SET state=?, result_json=?, error=?, updated_at=?,
                completed_at=? WHERE step_id=?
            """,
            (state, result_json, error, now, now, step_id),
        )
        connection.execute(
            """
            UPDATE pipeline_step_attempts SET state=?, result_json=?, error=?, completed_at=?
            WHERE step_attempt_id=?
            """,
            (state, result_json, error, now, attempt_id),
        )


def _scan_result(row: Any) -> dict[str, Any]:
    return {
        "schema_version": 2,
        "scan_id": row["scan_id"],
        "root_id": row["root_id"],
        "state": row["state"],
        "enumeration_complete": bool(row["enumeration_complete"]),
        "started_at": row["started_at"],
        "completed_at": row["completed_at"],
        "hydration_policy": row["hydration_policy"],
        "discovered_count": row["discovered_count"],
        "hashed_count": row["hashed_count"],
        "reused_hash_count": row["reused_hash_count"],
        "audit_rehash_count": row["audit_rehash_count"],
        "skipped_hydration_count": row["skipped_hydration_count"],
        "stale_input_count": row["stale_input_count"],
        "missing_count": row["missing_count"],
        "error_count": row["error_count"],
        "errors": _json(row["errors_json"], [])[:25],
    }


def _ensure_media_baseline(ledger: Ledger) -> None:
    repository = Path(__file__).resolve().parents[2]
    register_provider(ledger, repository / "config/providers/deterministic-media.json")
    register_policy(ledger, repository / "config/policies/personal-default.v2.json")
    register_workflow(ledger, repository / "config/workflows/media-fingerprints.json")


def _applicable_media_count(ledger: Ledger, root_id: str) -> int:
    return int(
        ledger.connection.execute(
            """
            SELECT COUNT(*) FROM files
            WHERE root_id=? AND status='active' AND mime_type LIKE 'image/%'
              AND materialization_state='local' AND content_sha256 IS NOT NULL
            """,
            (root_id,),
        ).fetchone()[0]
    )


def _baseline_summary(ledger: Ledger, root_id: str, run_id: str) -> dict[str, Any]:
    file_counts = {
        row["status"]: row["count"]
        for row in ledger.connection.execute(
            "SELECT status, COUNT(*) AS count FROM files WHERE root_id=? GROUP BY status",
            (root_id,),
        ).fetchall()
    }
    materialization = {
        row["materialization_state"]: row["count"]
        for row in ledger.connection.execute(
            """
            SELECT materialization_state, COUNT(*) AS count FROM files
            WHERE root_id=? AND status='active' GROUP BY materialization_state
            """,
            (root_id,),
        ).fetchall()
    }
    evidence = {
        row["kind"]: row["count"]
        for row in ledger.connection.execute(
            """
            SELECT a.kind, COUNT(*) AS count FROM artifacts a
            JOIN files f ON f.file_id=a.file_id
            WHERE f.root_id=? AND f.status='active' AND a.status='completed'
            GROUP BY a.kind ORDER BY a.kind
            """,
            (root_id,),
        ).fetchall()
    }
    relationships = {
        row["relation_type"]: row["count"]
        for row in ledger.connection.execute(
            """
            SELECT relation_type, COUNT(*) AS count FROM relationships r
            JOIN files f ON f.file_id=r.source_file_id
            WHERE f.root_id=? GROUP BY relation_type ORDER BY relation_type
            """,
            (root_id,),
        ).fetchall()
    }
    return {
        "root_id": root_id,
        "file_counts": file_counts,
        "materialization_counts": materialization,
        "hashed_active_files": ledger.connection.execute(
            """
            SELECT COUNT(*) FROM files
            WHERE root_id=? AND status='active' AND content_sha256 IS NOT NULL
            """,
            (root_id,),
        ).fetchone()[0],
        "evidence_counts": evidence,
        "relationship_counts": relationships,
        "run_id": run_id,
    }


def _stored_spec(ledger: Ledger, run_id: str, path: str | Path | None) -> dict[str, Any]:
    row = _run_row(ledger, run_id)
    spec = _json(row["spec_json"], {})
    if row["schema_version"] != BASELINE_SCHEMA_VERSION:
        raise ValueError(
            f"unsupported baseline run schema {row['schema_version']}; expected {BASELINE_SCHEMA_VERSION}"
        )
    if stable_hash(spec) != row["spec_hash"]:
        raise ValueError(f"pipeline run specification hash mismatch: {run_id}")
    _validate_baseline_spec(spec)
    if path is not None and str(normalized_path(path)) != spec["root"]:
        raise ValueError("resume path does not match the immutable pipeline run root")
    return spec


def baseline_index(
    ledger: Ledger,
    path: str | Path | None = None,
    *,
    resume_run_id: str | None = None,
    include_hidden: bool = False,
    hydration_policy: str = "local_only",
    audit_rehash_limit: int = 0,
    catalog_batch_size: int = 250,
    hash_page_size: int = 250,
    worker_id: str = "pfi-baseline",
    lease_seconds: int = 300,
    phash_distance: int = 10,
    dhash_distance: int = 10,
    max_near_files: int = 10_000,
    max_pairwise_comparisons: int = 2_000_000,
    max_media_items: int = 5_000,
    resource_profile: str = "balanced",
    on_catalog_checkpoint: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Run or resume the fixed, bounded baseline-index stage sequence."""
    if resume_run_id:
        run_id = resume_run_id
        spec = _stored_spec(ledger, run_id, path)
        if _run_row(ledger, run_id)["state"] == "complete":
            return pipeline_run_details(ledger, run_id)
        _prepare_resume(ledger, run_id)
    else:
        if path is None:
            raise ValueError("path is required when creating a baseline index run")
        spec = {
            "schema_version": BASELINE_SCHEMA_VERSION,
            "kind": "baseline-index",
            "root": str(normalized_path(path)),
            "include_hidden": bool(include_hidden),
            "hydration_policy": hydration_policy,
            "audit_rehash_limit": int(audit_rehash_limit),
            "catalog_batch_size": int(catalog_batch_size),
            "hash_page_size": int(hash_page_size),
            "lease_seconds": int(lease_seconds),
            "phash_distance": int(phash_distance),
            "dhash_distance": int(dhash_distance),
            "max_near_files": int(max_near_files),
            "max_pairwise_comparisons": int(max_pairwise_comparisons),
            "max_media_items": int(max_media_items),
            "resource_profile": resource_profile,
        }
        _validate_baseline_spec(spec)
        run_id = _create_baseline_run(ledger, spec)

    root = register_root(ledger, spec["root"])
    root_id = root["root_id"]
    _set_run_state(ledger, run_id, "running")
    partial = False

    # A running scan or job may be adopted after a caller crash. A live lease is
    # never stolen; the run simply remains running until the owner finishes or expires.
    step = _step_row(ledger, run_id, "catalog")
    if step["state"] != "complete":
        if step["state"] == "running" and step["handle_type"] == "scan":
            recover_expired_scans(ledger, root_id=root_id)
            scan = ledger.connection.execute(
                "SELECT * FROM scans WHERE scan_id=?", (step["handle_id"],)
            ).fetchone()
            if scan is not None and scan["state"] == "running":
                return pipeline_run_details(ledger, run_id)
            if scan is not None and scan["state"] == "complete":
                _, attempt_id = _begin_step(ledger, run_id, "catalog")
                _finish_step(
                    ledger, step["step_id"], attempt_id, "complete", result=_scan_result(scan)
                )
            else:
                _reset_steps_from(ledger, run_id, int(step["ordinal"]))
        if _step_row(ledger, run_id, "catalog")["state"] != "complete":
            scan_id = str(uuid.uuid4())
            step, attempt_id = _begin_step(
                ledger, run_id, "catalog", handle_type="scan", handle_id=scan_id
            )
            try:
                def release_catalog_checkpoint(checkpoint: dict[str, Any]) -> None:
                    """Hash a committed catalog batch before releasing downstream work."""
                    file_ids = list(checkpoint.get("file_ids", []))
                    if not file_ids or on_catalog_checkpoint is None:
                        return
                    hash_result = hash_files(
                        ledger,
                        root_id=root_id,
                        file_ids=file_ids,
                        hydration_policy=str(spec["hydration_policy"]),
                    )
                    hash_ready_file_ids = [
                        file_id for file_id in file_ids
                        if (row := ledger.connection.execute(
                            """
                            SELECT content_sha256 FROM files
                            WHERE file_id=? AND root_id=? AND status='active'
                            """,
                            (file_id, root_id),
                        ).fetchone()) is not None and row["content_sha256"] is not None
                    ]
                    on_catalog_checkpoint({
                        **checkpoint,
                        "hash": hash_result,
                        "hash_ready_file_ids": hash_ready_file_ids,
                    })

                result = scan_root(
                    ledger,
                    spec["root"],
                    hash_all=False,
                    include_hidden=bool(spec["include_hidden"]),
                    hydration_policy=str(spec["hydration_policy"]),
                    batch_size=int(spec["catalog_batch_size"]),
                    worker_id=worker_id,
                    lease_seconds=int(spec["lease_seconds"]),
                    scan_id=scan_id,
                    on_checkpoint=release_catalog_checkpoint if on_catalog_checkpoint else None,
                )
                state = "complete" if result["state"] == "complete" else "partial"
                _finish_step(ledger, step["step_id"], attempt_id, state, result=result)
                if state != "complete":
                    _set_run_state(ledger, run_id, "partial", error="catalog traversal was incomplete")
                    return pipeline_run_details(ledger, run_id)
            except KeyboardInterrupt:
                _finish_step(ledger, step["step_id"], attempt_id, "cancelled", error="interrupted")
                _set_run_state(ledger, run_id, "cancelled", error="interrupted")
                raise
            except Exception as exc:
                _finish_step(ledger, step["step_id"], attempt_id, "failed", error=str(exc))
                _set_run_state(ledger, run_id, "failed", error=f"catalog: {exc}")
                return pipeline_run_details(ledger, run_id)

    step = _step_row(ledger, run_id, "hash")
    if step["state"] != "complete":
        step, attempt_id = _begin_step(ledger, run_id, "hash")
        try:
            result = hash_files(
                ledger,
                root_id=root_id,
                page_size=int(spec["hash_page_size"]),
                hydration_policy=str(spec["hydration_policy"]),
                audit_rehash_limit=int(spec["audit_rehash_limit"]),
            )
            state = "partial" if result["error_count"] else "complete"
            partial = partial or state == "partial"
            _finish_step(ledger, step["step_id"], attempt_id, state, result=result)
        except Exception as exc:
            partial = True
            _finish_step(ledger, step["step_id"], attempt_id, "failed", error=str(exc))

    step = _step_row(ledger, run_id, "exact-duplicates")
    if step["state"] != "complete":
        step, attempt_id = _begin_step(ledger, run_id, "exact-duplicates")
        try:
            result = build_exact_duplicate_relationships(ledger, root_id)
            _finish_step(ledger, step["step_id"], attempt_id, "complete", result=result)
        except Exception as exc:
            partial = True
            _finish_step(ledger, step["step_id"], attempt_id, "failed", error=str(exc))

    step = _step_row(ledger, run_id, "media-fingerprints")
    if step["state"] != "complete":
        media_count = _applicable_media_count(ledger, root_id)
        if media_count > int(spec["max_media_items"]):
            step, attempt_id = _begin_step(ledger, run_id, "media-fingerprints")
            error = (
                f"{media_count} applicable media files exceed the explicit baseline limit "
                f"of {spec['max_media_items']}"
            )
            _finish_step(
                ledger,
                step["step_id"],
                attempt_id,
                "partial",
                result={"applicable_media_count": media_count, "refused": True},
                error=error,
            )
            partial = True
        else:
            if media_count == 0:
                step, attempt_id = _begin_step(ledger, run_id, "media-fingerprints")
                _finish_step(
                    ledger,
                    step["step_id"],
                    attempt_id,
                    "complete",
                    result={
                        "state": "completed",
                        "applicable_media_count": 0,
                        "processed": 0,
                    },
                )
            else:
                if step["state"] == "running" and step["handle_type"] == "job":
                    job_id = str(step["handle_id"])
                    step, attempt_id = _begin_step(ledger, run_id, "media-fingerprints")
                else:
                    job_id = str(uuid.uuid4())
                    step, attempt_id = _begin_step(
                        ledger,
                        run_id,
                        "media-fingerprints",
                        handle_type="job",
                        handle_id=job_id,
                    )
                try:
                    job = ledger.connection.execute(
                        "SELECT state FROM jobs WHERE job_id=?", (job_id,)
                    ).fetchone()
                    if job is None:
                        _ensure_media_baseline(ledger)
                        file_ids = [
                            row["file_id"]
                            for row in ledger.connection.execute(
                                """
                                SELECT file_id FROM files
                                WHERE root_id=? AND status='active' AND mime_type LIKE 'image/%'
                                  AND materialization_state='local' AND content_sha256 IS NOT NULL
                                ORDER BY relative_path
                                """,
                                (root_id,),
                            ).fetchall()
                        ]
                        selection = create_selection(
                            ledger,
                            file_ids=file_ids,
                            root_id=root_id,
                            query={
                                "type": "baseline-applicability",
                                "run_id": run_id,
                                "workflow": "media-fingerprints@1",
                            },
                        )
                        create_evidence_job(
                            ledger,
                            workflow="media-fingerprints",
                            workflow_version="1",
                            policy="personal-default@2",
                            selection_id=selection["selection_id"],
                            job_id=job_id,
                        )
                    result = run_job(
                        ledger,
                        job_id,
                        worker_id=worker_id,
                        lease_seconds=int(spec["lease_seconds"]),
                        resource_profile=str(spec.get("resource_profile", "balanced")),
                    )
                    if result["state"] == "completed":
                        state = "complete"
                    elif result["state"] in TERMINAL_JOB_STATES:
                        state = "partial"
                        partial = True
                    else:
                        _set_run_state(ledger, run_id, "running")
                        return pipeline_run_details(ledger, run_id)
                    _finish_step(ledger, step["step_id"], attempt_id, state, result=result)
                except Exception as exc:
                    partial = True
                    _finish_step(ledger, step["step_id"], attempt_id, "failed", error=str(exc))

    step = _step_row(ledger, run_id, "near-duplicates")
    if step["state"] != "complete":
        step, attempt_id = _begin_step(ledger, run_id, "near-duplicates")
        try:
            result = build_near_duplicate_relationships(
                ledger,
                root_id,
                phash_distance=int(spec["phash_distance"]),
                dhash_distance=int(spec["dhash_distance"]),
                max_files=int(spec["max_near_files"]),
                max_pairwise_comparisons=int(spec["max_pairwise_comparisons"]),
            )
            _finish_step(ledger, step["step_id"], attempt_id, "complete", result=result)
        except Exception as exc:
            partial = True
            _finish_step(ledger, step["step_id"], attempt_id, "partial", error=str(exc))

    step = _step_row(ledger, run_id, "summary")
    if step["state"] != "complete":
        step, attempt_id = _begin_step(ledger, run_id, "summary")
        try:
            result = _baseline_summary(ledger, root_id, run_id)
            _finish_step(ledger, step["step_id"], attempt_id, "complete", result=result)
        except Exception as exc:
            partial = True
            _finish_step(ledger, step["step_id"], attempt_id, "failed", error=str(exc))

    incomplete = ledger.connection.execute(
        """
        SELECT COUNT(*) FROM pipeline_steps
        WHERE run_id=? AND state<>'complete'
        """,
        (run_id,),
    ).fetchone()[0]
    final_state = "partial" if partial or incomplete else "complete"
    _set_run_state(
        ledger,
        run_id,
        final_state,
        error="one or more baseline stages require retry or narrower limits"
        if final_state == "partial"
        else None,
    )
    return pipeline_run_details(ledger, run_id)
