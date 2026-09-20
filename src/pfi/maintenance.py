from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import uuid
from pathlib import Path
from typing import Any

from .db import Ledger, SCHEMA_VERSION
from .cases import LINK_TARGET_COLUMNS, LINK_TARGET_TABLES
from .util import canonical_json, utc_now


EXPORT_TABLES = (
    "meta",
    "schema_migrations",
    "roots",
    "scans",
    "content_objects",
    "content_evidence",
    "files",
    "artifacts",
    "artifact_inputs",
    "evidence_requirements",
    "workflow_releases",
    "user_corrections",
    "taxonomies",
    "relationships",
    "jobs",
    "providers",
    "provider_releases",
    "escalation_policies",
    "job_items",
    "job_attempts",
    "model_releases",
    "eval_sets",
    "eval_items",
    "eval_annotations",
    "eval_runs",
    "eval_results",
    "eval_reports",
    "selections",
    "selection_items",
    "selection_refreshes",
    "saved_rules",
    "rule_runs",
    "proposals",
    "transactions",
    "operations",
    "capability_approvals",
    "root_locks",
    "quarantine_entries",
    "audit_events",
    "ledger_backups",
    "maintenance_runs",
    "pipeline_runs",
    "pipeline_steps",
    "pipeline_step_attempts",
    "cluster_runs",
    "cluster_groups",
    "cluster_memberships",
    "cluster_validations",
    "cluster_interpretations",
    "cluster_revisions",
    "cases",
    "case_roots",
    "case_links",
    "case_events",
    "review_items",
    "review_decisions",
    "case_outcomes",
)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _issue(kind: str, severity: str, message: str, **details: Any) -> dict[str, Any]:
    return {"kind": kind, "severity": severity, "message": message, "details": details}


def doctor(ledger: Ledger, *, verify_paths: bool = True) -> dict[str, Any]:
    issues: list[dict[str, Any]] = []
    integrity_rows = ledger.connection.execute("PRAGMA integrity_check").fetchall()
    integrity = [row[0] for row in integrity_rows]
    if integrity != ["ok"]:
        issues.append(_issue("sqliteIntegrity", "error", "SQLite integrity check failed", results=integrity))

    foreign_keys = [dict(row) for row in ledger.connection.execute("PRAGMA foreign_key_check").fetchall()]
    if foreign_keys:
        issues.append(
            _issue("foreignKeyViolation", "error", "Foreign key violations exist", rows=foreign_keys[:100])
        )

    if ledger.schema_version != SCHEMA_VERSION:
        issues.append(
            _issue(
                "schemaVersionMismatch",
                "error",
                "Ledger schema is not at the supported version",
                actual=ledger.schema_version,
                expected=SCHEMA_VERSION,
            )
        )

    missing_migrations = [
        version
        for version in range(1, ledger.schema_version + 1)
        if ledger.connection.execute(
            "SELECT 1 FROM schema_migrations WHERE version=?", (version,)
        ).fetchone()
        is None
    ]
    if missing_migrations:
        issues.append(
            _issue(
                "migrationHistoryGap",
                "warning",
                "Schema migration history has gaps",
                missing_versions=missing_migrations,
            )
        )

    fts_orphans = ledger.connection.execute(
        "SELECT COUNT(*) FROM search_fts s LEFT JOIN files f ON f.file_id=s.file_id WHERE f.file_id IS NULL"
    ).fetchone()[0]
    fts_missing = ledger.connection.execute(
        """
        SELECT COUNT(*) FROM files f
        WHERE f.status='active' AND NOT EXISTS (
            SELECT 1 FROM search_fts s WHERE s.file_id=f.file_id
        )
        """
    ).fetchone()[0]
    fts_duplicates = ledger.connection.execute(
        "SELECT COUNT(*) FROM (SELECT file_id FROM search_fts GROUP BY file_id HAVING COUNT(*)>1)"
    ).fetchone()[0]
    if fts_orphans or fts_missing or fts_duplicates:
        issues.append(
            _issue(
                "ftsDrift",
                "warning",
                "Full-text index differs from the canonical file catalog",
                orphan_rows=fts_orphans,
                missing_active_files=fts_missing,
                duplicate_file_rows=fts_duplicates,
                repair="pfi rebuild-fts",
            )
        )

    cluster_count_drift = ledger.connection.execute(
        """
        SELECT cr.cluster_run_id, cr.item_count, COUNT(cm.cluster_membership_id) AS membership_count
        FROM cluster_runs cr LEFT JOIN cluster_memberships cm ON cm.cluster_run_id=cr.cluster_run_id
        WHERE cr.state='completed'
        GROUP BY cr.cluster_run_id HAVING membership_count != cr.item_count
        """
    ).fetchall()
    cluster_cross_run_groups = ledger.connection.execute(
        """
        SELECT cm.cluster_membership_id, cm.cluster_run_id, cm.cluster_group_id, cg.cluster_run_id AS group_run_id
        FROM cluster_memberships cm JOIN cluster_groups cg ON cg.cluster_group_id=cm.cluster_group_id
        WHERE cm.cluster_run_id != cg.cluster_run_id LIMIT 100
        """
    ).fetchall()
    if cluster_count_drift or cluster_cross_run_groups:
        issues.append(
            _issue(
                "clusterLedgerDrift",
                "error",
                "Immutable cluster records are internally inconsistent",
                count_mismatches=[dict(row) for row in cluster_count_drift[:100]],
                cross_run_memberships=[dict(row) for row in cluster_cross_run_groups],
            )
        )

    missing_content = ledger.connection.execute(
        """
        SELECT COUNT(*) FROM files f LEFT JOIN content_objects c ON c.sha256=f.content_sha256
        WHERE f.content_sha256 IS NOT NULL AND c.sha256 IS NULL
        """
    ).fetchone()[0]
    if missing_content:
        issues.append(
            _issue(
                "missingContentObject",
                "error",
                "Files reference missing content identity rows",
                count=missing_content,
            )
        )

    # Informational only: probe-prefixed hashes are intentional fast-path keys,
    # not verified content identity; they never make the ledger unhealthy.
    probe_hashed_files = ledger.connection.execute(
        "SELECT COUNT(*) FROM files WHERE status='active' AND content_sha256 LIKE 'probe:%'"
    ).fetchone()[0]

    broken_case_links: list[dict[str, Any]] = []
    for link_type, table in sorted(LINK_TARGET_TABLES.items()):
        column = LINK_TARGET_COLUMNS[link_type]
        rows = ledger.connection.execute(
            f"""
            SELECT cl.case_link_id, cl.case_id, cl.link_type, cl.target_id
            FROM case_links cl LEFT JOIN {table} t ON t.{column}=cl.target_id
            WHERE cl.link_type=? AND t.{column} IS NULL LIMIT 100
            """,
            (link_type,),
        ).fetchall()
        broken_case_links.extend(dict(row) for row in rows)
    orphan_case_roots = ledger.connection.execute(
        """
        SELECT cr.case_root_id, cr.case_id, cr.root_id
        FROM case_roots cr LEFT JOIN roots r ON r.root_id=cr.root_id
        WHERE cr.root_id IS NOT NULL AND r.root_id IS NULL LIMIT 100
        """
    ).fetchall()
    if broken_case_links or orphan_case_roots:
        issues.append(
            _issue(
                "caseEnvelopeDrift",
                "error",
                "Case envelope links reference objects missing from the canonical ledger",
                broken_links=broken_case_links,
                orphan_admitted_roots=[dict(row) for row in orphan_case_roots],
            )
        )

    interrupted_transactions = ledger.connection.execute(
        "SELECT transaction_id, state, created_at FROM transactions WHERE state IN ('running', 'partial')"
    ).fetchall()
    if interrupted_transactions:
        issues.append(
            _issue(
                "transactionNeedsRecovery",
                "warning",
                "Transactions require recovery inspection",
                transactions=[dict(row) for row in interrupted_transactions],
            )
        )

    interrupted_scans = ledger.connection.execute(
        """
        SELECT scan_id, root_id, state, started_at, heartbeat_at, lease_owner, lease_expires_at
        FROM scans WHERE state='running' ORDER BY started_at
        """
    ).fetchall()
    if interrupted_scans:
        issues.append(
            _issue(
                "scanNeedsRecovery",
                "warning",
                "Scans are still marked running; expired leases can be recovered without discarding catalog checkpoints",
                scans=[dict(row) for row in interrupted_scans[:100]],
                repair="pfi scan-recover",
            )
        )

    active_jobs = ledger.connection.execute(
        "SELECT job_id, kind, state, started_at FROM jobs WHERE state='running'"
    ).fetchall()
    if active_jobs:
        issues.append(
            _issue(
                "jobNeedsRecovery",
                "warning",
                "Jobs were left running and may require resume or cancellation",
                jobs=[dict(row) for row in active_jobs],
            )
        )

    active_pipeline_runs = ledger.connection.execute(
        """
        SELECT run_id, kind, state, started_at, updated_at
        FROM pipeline_runs WHERE state='running' ORDER BY started_at
        """
    ).fetchall()
    if active_pipeline_runs:
        issues.append(
            _issue(
                "pipelineRunNeedsResume",
                "warning",
                "Pipeline runs are still active and can be inspected or resumed by stable handle",
                runs=[dict(row) for row in active_pipeline_runs[:100]],
                repair="pfi run-show RUN_ID; pfi index --resume RUN_ID",
            )
        )

    expired_leases = ledger.connection.execute(
        """
        SELECT item_id, job_id, file_id, provider_id, lease_owner, lease_expires_at
        FROM job_items
        WHERE state='running' AND lease_expires_at IS NOT NULL AND lease_expires_at < ?
        """,
        (utc_now(),),
    ).fetchall()
    if expired_leases:
        issues.append(
            _issue(
                "expiredJobLease",
                "warning",
                "Job items have expired worker leases and can be returned to the queue",
                items=[dict(row) for row in expired_leases[:100]],
                repair="pfi job-recover-leases",
            )
        )

    expired_locks = ledger.connection.execute(
        "SELECT * FROM root_locks WHERE expires_at < ?", (utc_now(),)
    ).fetchall()
    if expired_locks:
        issues.append(
            _issue(
                "expiredRootLock",
                "warning",
                "Mutation locks expired and should be inspected with their transactions",
                locks=[dict(row) for row in expired_locks],
                repair="inspect with pfi transaction-recovery, then undo or resolve before removing stale state",
            )
        )

    if verify_paths:
        for root in ledger.connection.execute("SELECT * FROM roots ORDER BY path").fetchall():
            root_path = Path(root["path"])
            if not root_path.exists():
                issues.append(
                    _issue(
                        "rootUnavailable",
                        "warning",
                        "Registered root is unavailable",
                        root_id=root["root_id"],
                        path=root["path"],
                    )
                )
                continue
            missing_count = 0
            changed_count = 0
            rows = ledger.connection.execute(
                "SELECT * FROM files WHERE root_id=? AND status='active'", (root["root_id"],)
            ).fetchall()
            for row in rows:
                path = root_path / row["relative_path"]
                try:
                    stat = path.stat()
                    if (
                        stat.st_dev != row["device"]
                        or stat.st_ino != row["inode"]
                        or stat.st_size != row["byte_size"]
                        or stat.st_mtime_ns != row["mtime_ns"]
                    ):
                        changed_count += 1
                except FileNotFoundError:
                    missing_count += 1
            if missing_count or changed_count:
                issues.append(
                    _issue(
                        "catalogPathDrift",
                        "warning",
                        "Active catalog records differ from current filesystem state",
                        root_id=root["root_id"],
                        missing_count=missing_count,
                        changed_count=changed_count,
                        repair=f"pfi scan {root['path']}",
                    )
                )

    severity_counts = {
        severity: sum(1 for issue in issues if issue["severity"] == severity)
        for severity in ("error", "warning", "info")
    }
    return {
        "schema_version": ledger.schema_version,
        "supported_schema_version": SCHEMA_VERSION,
        "integrity": integrity,
        "probe_hashed_files": probe_hashed_files,
        "ok": severity_counts["error"] == 0,
        "severity_counts": severity_counts,
        "issue_count": len(issues),
        "issues": issues,
    }


def backup_ledger(ledger: Ledger, destination: str | Path) -> dict[str, Any]:
    target = Path(destination).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        raise FileExistsError(f"refusing to overwrite existing backup: {target}")
    backup_connection = sqlite3.connect(target)
    try:
        ledger.connection.backup(backup_connection)
        backup_connection.commit()
        result = backup_connection.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        backup_connection.close()
    if result != "ok":
        raise RuntimeError(f"backup integrity check failed: {result}")
    byte_size = target.stat().st_size
    digest = _sha256(target)
    backup_id = str(uuid.uuid4())
    ledger.connection.execute(
        """
        INSERT INTO ledger_backups(
            backup_id, destination_path, byte_size, sha256, integrity_result, created_at
        ) VALUES(?, ?, ?, ?, ?, ?)
        """,
        (backup_id, str(target), byte_size, digest, result, utc_now()),
    )
    ledger.connection.commit()
    return {
        "backup_id": backup_id,
        "destination": str(target),
        "byte_size": byte_size,
        "sha256": digest,
        "integrity": result,
    }


def export_ledger(ledger: Ledger, destination: str | Path) -> dict[str, Any]:
    target = Path(destination).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        raise FileExistsError(f"refusing to overwrite existing export: {target}")
    vector_summary = [
        dict(row)
        for row in ledger.connection.execute(
            """
            SELECT a.kind, a.provider, a.model, a.version, v.dims, COUNT(*) AS count
            FROM vector_artifacts v JOIN artifacts a ON a.artifact_id=v.artifact_id
            GROUP BY a.kind, a.provider, a.model, a.version, v.dims
            """
        )
    ]
    header = {
        "format": "pfi-ledger-export/v1",
        "schema_version": ledger.schema_version,
        "created_at": utc_now(),
        "vector_summary": vector_summary,
    }
    with target.open("x", encoding="utf-8") as handle:
        handle.write("{")
        first = True
        for key, value in header.items():
            if not first:
                handle.write(",")
            handle.write(json.dumps(key) + ":" + json.dumps(value, sort_keys=True, ensure_ascii=False))
            first = False
        handle.write(',"tables":{')
        for table_index, table in enumerate(EXPORT_TABLES):
            if table_index:
                handle.write(",")
            handle.write(json.dumps(table) + ":[")
            for row_index, row in enumerate(ledger.connection.execute(f"SELECT * FROM {table}")):
                if row_index:
                    handle.write(",")
                handle.write(json.dumps(dict(row), sort_keys=True, ensure_ascii=False))
            handle.write("]")
        handle.write("}}")
    return {
        "destination": str(target),
        "byte_size": target.stat().st_size,
        "sha256": _sha256(target),
        "table_count": len(EXPORT_TABLES),
    }


def rebuild_fts(ledger: Ledger) -> dict[str, Any]:
    maintenance_id = str(uuid.uuid4())
    started = utc_now()
    ledger.connection.execute(
        "INSERT INTO maintenance_runs(maintenance_id, kind, state, details_json, started_at) VALUES(?, 'rebuild-fts', 'running', '{}', ?)",
        (maintenance_id, started),
    )
    ledger.connection.commit()
    ledger.connection.execute("DELETE FROM search_fts")
    rebuilt = 0
    for row in ledger.connection.execute(
        "SELECT f.*, r.path AS root_path FROM files f JOIN roots r ON r.root_id=f.root_id WHERE f.status='active' ORDER BY f.file_id"
    ).fetchall():
        text_row = ledger.connection.execute(
            """
            SELECT payload_json FROM artifacts
            WHERE file_id=? AND kind='text.extract' AND status='completed'
            ORDER BY created_at DESC LIMIT 1
            """,
            (row["file_id"],),
        ).fetchone()
        text = ""
        if text_row:
            text = str(json.loads(text_row["payload_json"]).get("text", ""))
        ledger.refresh_fts(
            row["file_id"], Path(row["relative_path"]).name, row["relative_path"], text
        )
        rebuilt += 1
    details = {"rebuilt_files": rebuilt}
    ledger.connection.execute(
        "UPDATE maintenance_runs SET state='completed', details_json=?, completed_at=? WHERE maintenance_id=?",
        (canonical_json(details), utc_now(), maintenance_id),
    )
    ledger.connection.commit()
    return {"maintenance_id": maintenance_id, **details}
