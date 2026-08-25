from __future__ import annotations

import errno
import json
import os
import uuid
from pathlib import Path
from typing import Any

from .db import Ledger
from .util import canonical_json, ensure_relative_destination, stable_hash, utc_now


def _selection(ledger: Ledger, selection_id: str):
    row = ledger.connection.execute("SELECT * FROM selections WHERE selection_id=?", (selection_id,)).fetchone()
    if row is None:
        raise ValueError(f"unknown selection_id: {selection_id}")
    if row["root_id"] is None:
        raise ValueError("organization proposals currently require a single-root selection")
    return row


def create_proposal(ledger: Ledger, spec: dict[str, Any]) -> dict[str, Any]:
    selection_id = spec.get("selection_id")
    if not isinstance(selection_id, str):
        raise ValueError("spec requires selection_id")
    selection = _selection(ledger, selection_id)
    selected = {
        row["file_id"]: row
        for row in ledger.connection.execute(
            "SELECT * FROM selection_items WHERE selection_id=?", (selection_id,)
        ).fetchall()
    }
    requested_operations = spec.get("operations")
    if requested_operations is None and isinstance(spec.get("destination_folder"), str):
        folder = ensure_relative_destination(spec["destination_folder"] + "/placeholder").rsplit("/", 1)[0]
        requested_operations = [
            {
                "file_id": file_id,
                "destination_relative_path": str(Path(folder) / Path(row["relative_path"]).name),
                "reason": spec.get("reason", "bulk destination proposal"),
            }
            for file_id, row in selected.items()
        ]
    if not isinstance(requested_operations, list) or not requested_operations:
        raise ValueError("spec requires non-empty operations or destination_folder")

    plan_operations: list[dict[str, Any]] = []
    destinations: set[str] = set()
    for requested in requested_operations:
        file_id = requested.get("file_id")
        if file_id not in selected:
            raise ValueError(f"file_id is not in selection: {file_id}")
        destination = ensure_relative_destination(requested.get("destination_relative_path", ""))
        if destination in destinations:
            raise ValueError(f"duplicate destination in plan: {destination}")
        destinations.add(destination)
        snapshot = selected[file_id]
        plan_operations.append(
            {
                "file_id": file_id,
                "action": "move",
                "source_relative_path": snapshot["relative_path"],
                "destination_relative_path": destination,
                "expected": {
                    "device": snapshot["device"],
                    "inode": snapshot["inode"],
                    "byte_size": snapshot["byte_size"],
                    "mtime_ns": snapshot["mtime_ns"],
                },
                "reason": str(requested.get("reason", "agent-proposed organization")),
            }
        )
    plan = {
        "schema_version": 1,
        "selection_id": selection_id,
        "selection_snapshot_hash": selection["snapshot_hash"],
        "root_id": selection["root_id"],
        "operations": sorted(plan_operations, key=lambda item: (item["source_relative_path"], item["file_id"])),
    }
    plan_hash = stable_hash(plan)
    proposal_id = str(uuid.uuid4())
    now = utc_now()
    summary = str(spec.get("summary") or f"Move {len(plan_operations)} selected files")
    ledger.connection.execute(
        """
        INSERT INTO proposals(proposal_id, selection_id, summary, plan_hash, plan_json, state, created_at, updated_at)
        VALUES(?, ?, ?, ?, ?, 'draft', ?, ?)
        """,
        (proposal_id, selection_id, summary, plan_hash, canonical_json(plan), now, now),
    )
    ledger.connection.commit()
    return {
        "proposal_id": proposal_id,
        "selection_id": selection_id,
        "summary": summary,
        "operation_count": len(plan_operations),
        "plan_hash": plan_hash,
        "state": "draft",
    }


def proposal_details(ledger: Ledger, proposal_id: str) -> dict[str, Any]:
    row = ledger.connection.execute("SELECT * FROM proposals WHERE proposal_id=?", (proposal_id,)).fetchone()
    if row is None:
        raise ValueError(f"unknown proposal_id: {proposal_id}")
    return {
        "proposal_id": proposal_id,
        "selection_id": row["selection_id"],
        "summary": row["summary"],
        "plan_hash": row["plan_hash"],
        "state": row["state"],
        "plan": json.loads(row["plan_json"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def preflight(ledger: Ledger, proposal_id: str) -> dict[str, Any]:
    proposal = proposal_details(ledger, proposal_id)
    plan = proposal["plan"]
    root = ledger.connection.execute("SELECT path FROM roots WHERE root_id=?", (plan["root_id"],)).fetchone()
    root_path = Path(root["path"])
    issues: list[dict[str, Any]] = []
    for operation in plan["operations"]:
        source = root_path / operation["source_relative_path"]
        destination = root_path / operation["destination_relative_path"]
        expected = operation["expected"]
        try:
            stat = source.stat()
            if (
                stat.st_dev != expected["device"]
                or stat.st_ino != expected["inode"]
                or stat.st_size != expected["byte_size"]
                or stat.st_mtime_ns != expected["mtime_ns"]
            ):
                issues.append({"file_id": operation["file_id"], "kind": "sourceChanged", "path": str(source)})
        except FileNotFoundError:
            issues.append({"file_id": operation["file_id"], "kind": "sourceMissing", "path": str(source)})
        if destination.exists():
            issues.append({"file_id": operation["file_id"], "kind": "destinationExists", "path": str(destination)})
        occupied = ledger.connection.execute(
            "SELECT file_id, status FROM files WHERE root_id=? AND relative_path=? AND file_id<>?",
            (plan["root_id"], operation["destination_relative_path"], operation["file_id"]),
        ).fetchone()
        if occupied:
            issues.append(
                {
                    "file_id": operation["file_id"],
                    "kind": "destinationLedgerOccupied",
                    "path": str(destination),
                    "occupied_by": occupied["file_id"],
                    "occupied_status": occupied["status"],
                }
            )
    return {
        "proposal_id": proposal_id,
        "plan_hash": proposal["plan_hash"],
        "ok": not issues,
        "operation_count": len(plan["operations"]),
        "issue_count": len(issues),
        "issues": issues,
    }


def apply_proposal(ledger: Ledger, proposal_id: str, approval_hash: str, *, actor: str = "human") -> dict[str, Any]:
    proposal = proposal_details(ledger, proposal_id)
    if approval_hash != proposal["plan_hash"]:
        raise ValueError("approval hash does not match the current proposal plan hash")
    report = preflight(ledger, proposal_id)
    if not report["ok"]:
        raise ValueError("preflight failed; proposal was not applied")
    plan = proposal["plan"]
    root_row = ledger.connection.execute("SELECT path FROM roots WHERE root_id=?", (plan["root_id"],)).fetchone()
    root_path = Path(root_row["path"])
    transaction_id = str(uuid.uuid4())
    now = utc_now()
    with ledger.transaction() as connection:
        connection.execute(
            "INSERT INTO transactions(transaction_id, proposal_id, plan_hash, state, created_at) VALUES(?, ?, ?, 'running', ?)",
            (transaction_id, proposal_id, proposal["plan_hash"], now),
        )
        for ordinal, operation in enumerate(plan["operations"]):
            source = root_path / operation["source_relative_path"]
            destination = root_path / operation["destination_relative_path"]
            expected = operation["expected"]
            connection.execute(
                """
                INSERT INTO operations(
                    operation_id, transaction_id, ordinal, file_id, action, source_path,
                    destination_path, expected_device, expected_inode, expected_size,
                    expected_mtime_ns, state
                ) VALUES(?, ?, ?, ?, 'move', ?, ?, ?, ?, ?, ?, 'pending')
                """,
                (
                    str(uuid.uuid4()), transaction_id, ordinal, operation["file_id"], str(source), str(destination),
                    expected["device"], expected["inode"], expected["byte_size"], expected["mtime_ns"],
                ),
            )
        connection.execute(
            "INSERT INTO audit_events(event_id, event_type, actor, subject_id, payload_json, created_at) VALUES(?, 'transaction.started', ?, ?, ?, ?)",
            (str(uuid.uuid4()), actor, transaction_id, canonical_json({"proposal_id": proposal_id, "plan_hash": approval_hash}), now),
        )

    completed = 0
    failure: str | None = None
    operation_rows = ledger.connection.execute(
        "SELECT * FROM operations WHERE transaction_id=? ORDER BY ordinal", (transaction_id,)
    ).fetchall()
    for operation in operation_rows:
        source = Path(operation["source_path"])
        destination = Path(operation["destination_path"])
        try:
            destination.parent.mkdir(parents=True, exist_ok=True)
            if destination.exists():
                raise FileExistsError(str(destination))
            source.rename(destination)
            stat = destination.stat()
            relative = str(destination.relative_to(root_path))
            ledger.connection.execute(
                "UPDATE operations SET state='completed', completed_at=? WHERE operation_id=?",
                (utc_now(), operation["operation_id"]),
            )
            ledger.connection.execute(
                """
                UPDATE files SET relative_path=?, device=?, inode=?, byte_size=?, mtime_ns=?, ctime_ns=?, last_seen_at=?
                WHERE file_id=?
                """,
                (
                    relative, stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns,
                    stat.st_ctime_ns, utc_now(), operation["file_id"],
                ),
            )
            ledger.refresh_fts(operation["file_id"], destination.name, relative)
            ledger.connection.commit()
            completed += 1
        except OSError as exc:
            if exc.errno == errno.EXDEV:
                failure = "cross-volume moves are intentionally unsupported in v0.1"
            else:
                failure = str(exc)
            ledger.connection.execute(
                "UPDATE operations SET state='failed', error=? WHERE operation_id=?",
                (failure, operation["operation_id"]),
            )
            ledger.connection.commit()
            break

    state = "completed" if completed == len(operation_rows) else ("partial" if completed else "failed")
    ledger.connection.execute(
        "UPDATE transactions SET state=?, completed_at=?, error=? WHERE transaction_id=?",
        (state, utc_now(), failure, transaction_id),
    )
    ledger.connection.execute(
        "UPDATE proposals SET state=?, updated_at=? WHERE proposal_id=?",
        ("applied" if state == "completed" else state, utc_now(), proposal_id),
    )
    ledger.connection.commit()
    return {
        "transaction_id": transaction_id,
        "proposal_id": proposal_id,
        "plan_hash": approval_hash,
        "state": state,
        "completed_operations": completed,
        "total_operations": len(operation_rows),
        "error": failure,
    }


def undo_transaction(ledger: Ledger, transaction_id: str, approval: str, *, actor: str = "human") -> dict[str, Any]:
    if approval != transaction_id:
        raise ValueError("undo approval must exactly match the transaction_id")
    transaction = ledger.connection.execute(
        "SELECT * FROM transactions WHERE transaction_id=?", (transaction_id,)
    ).fetchone()
    if transaction is None:
        raise ValueError(f"unknown transaction_id: {transaction_id}")
    rows = ledger.connection.execute(
        "SELECT * FROM operations WHERE transaction_id=? AND state='completed' ORDER BY ordinal DESC",
        (transaction_id,),
    ).fetchall()
    restored = 0
    errors: list[dict[str, str]] = []
    for row in rows:
        source = Path(row["source_path"])
        destination = Path(row["destination_path"])
        try:
            if source.exists():
                raise FileExistsError(f"original source path is occupied: {source}")
            stat = destination.stat()
            if (
                stat.st_dev != row["expected_device"]
                or stat.st_ino != row["expected_inode"]
                or stat.st_size != row["expected_size"]
                or stat.st_mtime_ns != row["expected_mtime_ns"]
            ):
                raise RuntimeError(f"destination changed after execution: {destination}")
            source.parent.mkdir(parents=True, exist_ok=True)
            destination.rename(source)
            root = ledger.connection.execute(
                "SELECT r.path FROM files f JOIN roots r ON r.root_id=f.root_id WHERE f.file_id=?",
                (row["file_id"],),
            ).fetchone()
            relative = str(source.relative_to(Path(root["path"])))
            new_stat = source.stat()
            ledger.connection.execute(
                "UPDATE operations SET state='undone', completed_at=? WHERE operation_id=?",
                (utc_now(), row["operation_id"]),
            )
            ledger.connection.execute(
                "UPDATE files SET relative_path=?, device=?, inode=?, byte_size=?, mtime_ns=?, ctime_ns=?, last_seen_at=? WHERE file_id=?",
                (
                    relative, new_stat.st_dev, new_stat.st_ino, new_stat.st_size,
                    new_stat.st_mtime_ns, new_stat.st_ctime_ns, utc_now(), row["file_id"],
                ),
            )
            ledger.refresh_fts(row["file_id"], source.name, relative)
            ledger.connection.commit()
            restored += 1
        except (OSError, RuntimeError) as exc:
            errors.append({"file_id": row["file_id"], "error": str(exc)})
    state = "undone" if restored == len(rows) and not errors else "undo_partial"
    ledger.connection.execute(
        "UPDATE transactions SET state=?, completed_at=?, error=? WHERE transaction_id=?",
        (state, utc_now(), canonical_json(errors) if errors else None, transaction_id),
    )
    ledger.connection.execute(
        "INSERT INTO audit_events(event_id, event_type, actor, subject_id, payload_json, created_at) VALUES(?, 'transaction.undo', ?, ?, ?, ?)",
        (str(uuid.uuid4()), actor, transaction_id, canonical_json({"restored": restored, "errors": errors}), utc_now()),
    )
    ledger.connection.commit()
    return {"transaction_id": transaction_id, "state": state, "restored": restored, "errors": errors}

