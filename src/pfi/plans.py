from __future__ import annotations

import errno
import json
import os
import shutil
import subprocess
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .db import Ledger
from .util import (
    apfs_clone,
    canonical_json,
    ensure_relative_destination,
    mime_for,
    sha256_file,
    stable_hash,
    utc_now,
)


VALID_ACTIONS = {"move", "copy", "quarantine", "trash"}
PACKAGE_EXTENSIONS = {".app", ".photoslibrary", ".bundle", ".rtfd", ".xcworkspace", ".download"}


class InvalidPackageOperationError(ValueError):
    """Raised when an operation attempts to navigate inside a macOS package."""


def _check_package_boundary(path_str: str) -> None:
    parts = Path(path_str).parts
    for part in parts[:-1]:
        if any(part.lower().endswith(ext) for ext in PACKAGE_EXTENSIONS):
            raise InvalidPackageOperationError(
                f"Cannot operate inside package bundle '{part}' in path '{path_str}'"
            )


def ensure_absolute_destination(value: str) -> str:
    """Validate one absolute destination outside-or-inside the root.

    Additive companion to ``ensure_relative_destination``: an absolute
    destination must already be normalized (no ``..`` components) so the plan
    hash binds an unambiguous path.  Only ``move`` operations may use these;
    copies and engine-scoped effects stay root-relative.
    """
    candidate = Path(str(value)).expanduser()
    if not candidate.is_absolute():
        raise ValueError(f"destination_absolute must be an absolute path: {value}")
    if ".." in candidate.parts:
        raise ValueError(f"destination_absolute must not contain '..': {value}")
    return str(candidate.resolve(strict=False))


def _destination_for(
    operation: dict[str, Any],
    root_path: Path,
    *,
    quarantine_base: Path,
    trash_base: Path,
) -> Path:
    """Resolve one plan operation's absolute destination path.

    ``quarantine_base`` and ``trash_base`` must already carry the caller's
    resolved defaults; an optional ``destination_absolute`` plan field overrides
    the root-relative join for move effects.
    """
    if operation["action"] == "quarantine":
        return quarantine_base / operation["destination_relative_path"]
    if operation["action"] == "trash":
        return trash_base / Path(operation["source_relative_path"]).name
    absolute = operation.get("destination_absolute")
    if absolute:
        return Path(absolute)
    return root_path / operation["destination_relative_path"]


_SIDECAR_EXTENSIONS = {".xmp", ".aae", ".srt", ".vtt", ".thm"}
_RAW_EXTENSIONS = {".arw", ".cr2", ".cr3", ".dng", ".nef", ".orf", ".pef", ".raf", ".rw2", ".srw"}
_JPEG_EXTENSIONS = {".jpg", ".jpeg"}
_LIVE_PHOTO_IMAGE = {".heic"}
_LIVE_PHOTO_VIDEO = {".mov"}
_CO_MOVEMENT_RELATIONS = {
    "co-moves-with", "sidecar-of", "live-photo-pair", "media-subtitle-of",
    "attachment-of", "part-of-bundle",
}


def co_movement_assessment(ledger: Ledger, root_id: str, file_ids: set[str]) -> dict[str, Any]:
    """Conservatively identify complete, catalogued units for a proposed action."""
    rows = ledger.connection.execute(
        "SELECT * FROM files WHERE root_id=? AND status='active' ORDER BY relative_path, file_id", (root_id,)
    ).fetchall()
    by_id = {row["file_id"]: row for row in rows}
    selected = set(file_ids) & set(by_id)
    links: dict[str, set[str]] = {file_id: set() for file_id in by_id}
    ambiguous: list[dict[str, Any]] = []
    relationships = ledger.connection.execute(
        """SELECT * FROM relationships WHERE source_file_id IN (SELECT file_id FROM files WHERE root_id=? AND status='active')
           OR target_file_id IN (SELECT file_id FROM files WHERE root_id=? AND status='active')""",
        (root_id, root_id),
    ).fetchall()
    for relation in relationships:
        if relation["relation_type"] not in _CO_MOVEMENT_RELATIONS:
            continue
        endpoints = {relation["source_file_id"], relation["target_file_id"]}
        # Only exact relationships or explicitly accepted user assertions are
        # sufficient to silently widen a mutation scope.
        verified = relation["authority"] == "exact" or (
            relation["authority"] == "user" and relation["review_status"] == "accepted"
        )
        if not verified or not endpoints <= set(by_id):
            if endpoints & selected:
                ambiguous.append({"kind": "ambiguousRelationship", "relationship_id": relation["relationship_id"],
                                  "relation_type": relation["relation_type"]})
            continue
        left, right = tuple(endpoints)
        links[left].add(right)
        links[right].add(left)

    # A same-directory RAW/JPEG/XMP/LivePhoto/Sidecar basename is a deterministic local unit.
    groups: dict[tuple[str, str], list[Any]] = {}
    for row in rows:
        path = Path(row["relative_path"])
        groups.setdefault((str(path.parent).lower(), path.stem.lower()), []).append(row)
    for members in groups.values():
        extensions = {member["extension"].lower() for member in members}
        has_raw = bool(extensions & _RAW_EXTENSIONS)
        has_jpeg = bool(extensions & _JPEG_EXTENSIONS)
        has_sidecar = bool(extensions & _SIDECAR_EXTENSIONS)
        has_live_photo = bool(extensions & _LIVE_PHOTO_IMAGE) and bool(extensions & _LIVE_PHOTO_VIDEO)
        has_raw_jpeg = has_raw and has_jpeg
        unit = has_raw_jpeg or has_live_photo or (has_sidecar and len(members) > 1)
        if unit:
            ids = [member["file_id"] for member in members]
            for left in ids:
                links[left].update(set(ids) - {left})
        elif has_sidecar:
            for member in members:
                if member["file_id"] in selected and member["extension"].lower() in _SIDECAR_EXTENSIONS:
                    ambiguous.append({"kind": "unpairedSidecar", "file_id": member["file_id"],
                                      "path": member["relative_path"]})

    root = ledger.connection.execute("SELECT path FROM roots WHERE root_id=?", (root_id,)).fetchone()
    if root:
        root_path = Path(root["path"])
        for file_id in selected:
            path = Path(by_id[file_id]["relative_path"])
            candidates = (
                path.parent / f"{path.name}.attachments", path.parent / f"{path.stem}.attachments",
                path.parent / f"{path.stem} attachments", path.parent / f"{path.stem}_attachments",
            )
            found = [str(candidate) for candidate in candidates if (root_path / candidate).is_dir()]
            if found:
                ambiguous.append({"kind": "attachmentDirectory", "file_id": file_id, "paths": found})

    units: list[list[str]] = []
    visited: set[str] = set()
    for file_id in sorted(selected):
        if file_id in visited:
            continue
        stack, component = [file_id], set()
        while stack:
            current = stack.pop()
            if current in component:
                continue
            component.add(current)
            stack.extend(links.get(current, set()) - component)
        visited.update(component)
        units.append(sorted(component))
    expanded = set().union(*map(set, units)) if units else set()
    return {"units": units, "expanded_file_ids": sorted(expanded), "ambiguous": ambiguous}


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
            """
            SELECT si.*, f.content_sha256 FROM selection_items si
            JOIN files f ON f.file_id=si.file_id WHERE si.selection_id=?
            """,
            (selection_id,),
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

    assessment = co_movement_assessment(ledger, selection["root_id"], set(selected))
    if assessment["ambiguous"]:
        raise ValueError("co-movement review required: " + canonical_json(assessment["ambiguous"]))
    expanded_ids = assessment["expanded_file_ids"]
    expansion = sorted(set(expanded_ids) - set(selected))
    if expansion:
        requested_by_id = {item.get("file_id"): item for item in requested_operations}
        additions: list[dict[str, Any]] = []
        for unit in assessment["units"]:
            missing = [file_id for file_id in unit if file_id not in requested_by_id]
            present = [requested_by_id[file_id] for file_id in unit if file_id in requested_by_id]
            if not missing:
                continue
            actions = {str(item.get("action", "move")) for item in present}
            if len(actions) != 1:
                raise ValueError("co-movement unit has conflicting actions")
            template = present[0]
            action = next(iter(actions))
            if action == "quarantine":
                additions.extend({"file_id": file_id, "action": action,
                                  "reason": "verified co-movement expansion"} for file_id in missing)
                continue
            target = template.get("destination_relative_path")
            template_absolute = template.get("destination_absolute")
            if not isinstance(target, str):
                raise ValueError("co-movement expansion requires a destination for its selected companion")
            folder = str(Path(target).parent)
            for file_id in missing:
                companion_name = Path(
                    ledger.connection.execute("SELECT relative_path FROM files WHERE file_id=?", (file_id,)
                    ).fetchone()["relative_path"]
                ).name
                addition: dict[str, Any] = {
                    "file_id": file_id, "action": action,
                    "destination_relative_path": str(Path(folder) / companion_name),
                    "reason": "verified co-movement expansion",
                }
                if template_absolute:
                    addition["destination_absolute"] = ensure_absolute_destination(
                        str(Path(template_absolute).parent / companion_name)
                    )
                additions.append(addition)
        requested_operations = [*requested_operations, *additions]
        from .search import create_selection
        expanded_selection = create_selection(
            ledger, file_ids=[*selected, *expansion],
            query={"reason": "verified co-movement expansion", "source_selection_id": selection_id,
                   "unit_count": len(assessment["units"])}, root_id=selection["root_id"],
        )
        selection_id = expanded_selection["selection_id"]
        selection = _selection(ledger, selection_id)
        selected = {
            row["file_id"]: row for row in ledger.connection.execute(
                """SELECT si.*, f.content_sha256 FROM selection_items si JOIN files f ON f.file_id=si.file_id
                   WHERE si.selection_id=?""", (selection_id,)
            ).fetchall()
        }

    plan_operations: list[dict[str, Any]] = []
    destinations: set[str] = set()
    for requested in requested_operations:
        file_id = requested.get("file_id")
        if file_id not in selected:
            raise ValueError(f"file_id is not in selection: {file_id}")
        action = str(requested.get("action", "move"))
        if action not in VALID_ACTIONS:
            raise ValueError(f"action must be one of {sorted(VALID_ACTIONS)}")
        if action == "quarantine":
            if requested.get("destination_relative_path"):
                raise ValueError("quarantine destinations are engine-controlled")
            source_name = Path(selected[file_id]["relative_path"]).name
            destination = f"{selection['root_id']}/{file_id}/{source_name}"
        elif action == "trash":
            if requested.get("destination_relative_path"):
                raise ValueError("trash destinations are engine-controlled")
            source_name = Path(selected[file_id]["relative_path"]).name
            destination = f".Trash/{selection['root_id']}/{file_id}/{source_name}"
        else:
            destination = ensure_relative_destination(requested.get("destination_relative_path", ""))
        destination_absolute: str | None = None
        if action == "move" and requested.get("destination_absolute"):
            destination_absolute = ensure_absolute_destination(requested["destination_absolute"])
        elif action != "move" and requested.get("destination_absolute"):
            raise ValueError("destination_absolute is only valid for move operations")
        _check_package_boundary(selected[file_id]["relative_path"])
        _check_package_boundary(destination)
        if destination_absolute is not None:
            _check_package_boundary(destination_absolute)
        destination_key = destination_absolute if destination_absolute is not None else destination
        if destination_key in destinations:
            raise ValueError(f"duplicate destination in plan: {destination_key}")
        destinations.add(destination_key)
        snapshot = selected[file_id]
        op_entry = {
            "file_id": file_id,
            "action": action,
            "source_relative_path": snapshot["relative_path"],
            "destination_relative_path": destination,
            "expected": {
                "device": snapshot["device"],
                "inode": snapshot["inode"],
                "byte_size": snapshot["byte_size"],
                "mtime_ns": snapshot["mtime_ns"],
                "content_sha256": snapshot["content_sha256"],
            },
            "reason": str(requested.get("reason", "agent-proposed organization")),
        }
        if destination_absolute is not None:
            op_entry["destination_absolute"] = destination_absolute
        if "co_movement_parent" in requested:
            op_entry["co_movement_parent"] = requested["co_movement_parent"]
        plan_operations.append(op_entry)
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
        "co_movement_expanded_file_ids": expansion,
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


def preflight(
    ledger: Ledger,
    proposal_id: str,
    *,
    allow_unpaired: bool = False,
    quarantine_dir: str | Path | None = None,
    trash_dir: str | Path | None = None,
) -> dict[str, Any]:
    proposal = proposal_details(ledger, proposal_id)
    plan = proposal["plan"]
    root = ledger.connection.execute("SELECT path FROM roots WHERE root_id=?", (plan["root_id"],)).fetchone()
    root_path = Path(root["path"])
    quarantine_base = Path(quarantine_dir or ledger.path.parent / "quarantine")
    trash_base = Path(trash_dir or Path.home() / ".Trash")
    issues: list[dict[str, Any]] = []
    assessment = co_movement_assessment(
        ledger, plan["root_id"], {operation["file_id"] for operation in plan["operations"]}
    )
    planned_ids = {operation["file_id"] for operation in plan["operations"]}
    if assessment["ambiguous"]:
        issues.extend({"kind": "coMovementReviewRequired", "detail": item} for item in assessment["ambiguous"])
    missing_companions = sorted(set(assessment["expanded_file_ids"]) - planned_ids)
    if missing_companions:
        effective_allow_unpaired = allow_unpaired or bool(
            proposal.get("allow_unpaired") or plan.get("allow_unpaired")
        )
        if not effective_allow_unpaired:
            issues.append({
                "kind": "coMovementPartialUnit",
                "reason": "orphaned_companion",
                "missing_file_ids": missing_companions,
            })
    for operation in plan["operations"]:
        try:
            _check_package_boundary(operation["source_relative_path"])
            _check_package_boundary(operation["destination_relative_path"])
            if operation.get("destination_absolute"):
                _check_package_boundary(operation["destination_absolute"])
        except InvalidPackageOperationError as exc:
            issues.append({"file_id": operation["file_id"], "kind": "invalidPackageOperation", "error": str(exc)})
        source = root_path / operation["source_relative_path"]
        destination = _destination_for(
            operation, root_path,
            quarantine_base=quarantine_base, trash_base=trash_base,
        )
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
            elif expected.get("content_sha256") and sha256_file(source) != expected["content_sha256"]:
                issues.append({"file_id": operation["file_id"], "kind": "sourceContentChanged", "path": str(source)})
        except FileNotFoundError:
            issues.append({"file_id": operation["file_id"], "kind": "sourceMissing", "path": str(source)})
        if operation["action"] != "trash" and destination.exists():
            issues.append({"file_id": operation["file_id"], "kind": "destinationExists", "path": str(destination)})
        if operation["action"] not in {"quarantine", "trash"} and not operation.get("destination_absolute"):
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
    total_required_bytes = sum(
        op["expected"]["byte_size"]
        for op in plan["operations"]
        if op["action"] in {"copy", "quarantine"}
    )
    try:
        usage = shutil.disk_usage(root_path)
        buffer_bytes = 2 * 1024 * 1024 * 1024  # 2 GB
        needed_bytes = int(total_required_bytes * 1.5) + buffer_bytes
        if usage.free < needed_bytes:
            issues.append({
                "kind": "insufficient_disk_space",
                "reason": "insufficient_disk_space",
                "required_bytes": needed_bytes,
                "available_bytes": usage.free,
            })
    except OSError:
        pass
    return {
        "proposal_id": proposal_id,
        "plan_hash": proposal["plan_hash"],
        "ok": not issues,
        "operation_count": len(plan["operations"]),
        "issue_count": len(issues),
        "issues": issues,
    }


def create_approval(
    ledger: Ledger,
    proposal_id: str,
    plan_hash: str,
    *,
    actor: str,
    effects: list[str],
    expires_minutes: int = 30,
    max_items: int | None = None,
    max_bytes: int | None = None,
) -> dict[str, Any]:
    proposal = proposal_details(ledger, proposal_id)
    if plan_hash != proposal["plan_hash"]:
        raise ValueError("approval plan hash does not match proposal")
    if expires_minutes < 1 or expires_minutes > 1440:
        raise ValueError("approval expiration must be between 1 and 1440 minutes")
    plan = proposal["plan"]
    plan_effects = {operation["action"] for operation in plan["operations"]}
    allowed = set(effects)
    if not allowed or not allowed <= VALID_ACTIONS or not plan_effects <= allowed:
        raise ValueError(f"approval effects must cover {sorted(plan_effects)}")
    item_count = len(plan["operations"])
    byte_count = sum(operation["expected"]["byte_size"] for operation in plan["operations"])
    item_limit = item_count if max_items is None else max_items
    byte_limit = byte_count if max_bytes is None else max_bytes
    if item_count > item_limit or byte_count > byte_limit:
        raise ValueError("approval limits are below the current plan")
    approval_id = str(uuid.uuid4())
    expires = (datetime.now(timezone.utc) + timedelta(minutes=expires_minutes)).isoformat()
    ledger.connection.execute(
        """
        INSERT INTO capability_approvals(
            approval_id, proposal_id, plan_hash, actor, effects_json, root_ids_json,
            max_items, max_bytes, expires_at, state, created_at
        ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?)
        """,
        (approval_id, proposal_id, plan_hash, actor, canonical_json(sorted(allowed)),
         canonical_json([plan["root_id"]]), item_limit, byte_limit, expires, utc_now()),
    )
    ledger.connection.commit()
    return {
        "approval_id": approval_id, "proposal_id": proposal_id, "plan_hash": plan_hash,
        "actor": actor, "effects": sorted(allowed), "root_ids": [plan["root_id"]],
        "max_items": item_limit, "max_bytes": byte_limit, "expires_at": expires, "state": "active",
    }


def _approval_for_execution(
    ledger: Ledger, proposal: dict[str, Any], approval_id: str, actor: str
) -> Any:
    row = ledger.connection.execute(
        "SELECT * FROM capability_approvals WHERE approval_id=?", (approval_id,)
    ).fetchone()
    if row is None or row["state"] != "active":
        raise ValueError("approval is unknown or no longer active")
    if row["proposal_id"] != proposal["proposal_id"] or row["plan_hash"] != proposal["plan_hash"]:
        raise ValueError("approval is bound to a different proposal or plan")
    if row["actor"] != actor:
        raise ValueError("execution actor does not match approval actor")
    if datetime.fromisoformat(row["expires_at"]) <= datetime.now(timezone.utc):
        raise ValueError("approval has expired")
    plan = proposal["plan"]
    if plan["root_id"] not in json.loads(row["root_ids_json"]):
        raise ValueError("approval does not cover the plan root")
    if not {operation["action"] for operation in plan["operations"]} <= set(json.loads(row["effects_json"])):
        raise ValueError("approval does not cover all plan effects")
    if len(plan["operations"]) > row["max_items"]:
        raise ValueError("plan exceeds approval item limit")
    if sum(operation["expected"]["byte_size"] for operation in plan["operations"]) > row["max_bytes"]:
        raise ValueError("plan exceeds approval byte limit")
    return row


def _acquire_root_lock(connection: Any, root_id: str, transaction_id: str) -> None:
    now = datetime.now(timezone.utc)
    existing = connection.execute("SELECT * FROM root_locks WHERE root_id=?", (root_id,)).fetchone()
    if existing and datetime.fromisoformat(existing["expires_at"]) > now:
        raise ValueError(f"root is locked by transaction {existing['transaction_id']}")
    connection.execute("DELETE FROM root_locks WHERE root_id=?", (root_id,))
    connection.execute(
        "INSERT INTO root_locks(root_id, owner_token, transaction_id, acquired_at, expires_at) VALUES(?, ?, ?, ?, ?)",
        (root_id, transaction_id, transaction_id, now.isoformat(), (now + timedelta(hours=1)).isoformat()),
    )


def _validate_source(path: Path, operation: Any) -> None:
    stat = path.stat()
    if (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns) != (
        operation["expected_device"], operation["expected_inode"],
        operation["expected_size"], operation["expected_mtime_ns"],
    ):
        raise RuntimeError(f"source changed after preflight: {path}")
    if operation["expected_sha256"] and sha256_file(path) != operation["expected_sha256"]:
        raise RuntimeError(f"source content hash changed after selection: {path}")


def _copy_verified(source: Path, destination: Path) -> str:
    source_hash = sha256_file(source)
    if not apfs_clone(source, destination):
        shutil.copy2(source, destination)
    destination_hash = sha256_file(destination)
    if destination_hash != source_hash:
        destination.unlink(missing_ok=True)
        raise RuntimeError(f"copy verification failed: {destination}")
    return destination_hash


def _recycle_file(source: Path, trash_dir: Path | None = None) -> Path:
    if trash_dir is not None:
        target_dir = Path(trash_dir)
        target_dir.mkdir(parents=True, exist_ok=True)
        dst = target_dir / source.name
        if dst.exists():
            dst = target_dir / f"{source.stem}_{uuid.uuid4().hex[:8]}{source.suffix}"
        shutil.move(str(source), str(dst))
        return dst

    # Priority 1: Native macOS Foundation NSFileManager API
    try:
        import Foundation
        url = Foundation.NSURL.fileURLWithPath_(str(source.resolve()))
        fm = Foundation.NSFileManager.defaultManager()
        ok, res_url, _ = fm.trashItemAtURL_resultingItemURL_error_(url, None, None)
        if ok and res_url:
            return Path(str(res_url.path()))
    except Exception:
        pass

    # Priority 2: AppleScript Finder delete
    try:
        res = subprocess.run(
            ["osascript", "-e", f'tell application "Finder" to delete (POSIX file "{source.resolve()}" as alias)'],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if res.returncode == 0:
            candidate = Path.home() / ".Trash" / source.name
            if candidate.exists():
                return candidate
    except Exception:
        pass

    trash_path = Path.home() / ".Trash"
    trash_path.mkdir(parents=True, exist_ok=True)
    dst = trash_path / source.name
    if dst.exists():
        dst = trash_path / f"{source.stem}_{uuid.uuid4().hex[:8]}{source.suffix}"
    shutil.move(str(source), str(dst))
    return dst


def _catalog_copy(ledger: Ledger, source_file_id: str, destination: Path, relative: str, digest: str) -> str:
    source_row = ledger.connection.execute("SELECT * FROM files WHERE file_id=?", (source_file_id,)).fetchone()
    stat = destination.stat()
    result_file_id = str(uuid.uuid4())
    now = utc_now()
    ledger.connection.execute(
        "INSERT OR IGNORE INTO content_objects(sha256, byte_size, first_seen_at) VALUES(?, ?, ?)",
        (digest, stat.st_size, now),
    )
    ledger.connection.execute(
        """
        INSERT INTO files(
            file_id, root_id, relative_path, device, inode, byte_size, mtime_ns, ctime_ns,
            mime_type, extension, content_sha256, status, first_seen_at, last_seen_at, last_scan_id
        ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, NULL)
        """,
        (result_file_id, source_row["root_id"], relative, stat.st_dev, stat.st_ino, stat.st_size,
         stat.st_mtime_ns, stat.st_ctime_ns, mime_for(destination), destination.suffix.lower(), digest, now, now),
    )
    ledger.refresh_fts(result_file_id, destination.name, relative, "")
    return result_file_id


def apply_proposal(
    ledger: Ledger,
    proposal_id: str,
    approval_id: str,
    *,
    actor: str = "human",
    quarantine_dir: str | Path | None = None,
    trash_dir: str | Path | None = None,
) -> dict[str, Any]:
    proposal = proposal_details(ledger, proposal_id)
    _approval_for_execution(ledger, proposal, approval_id, actor)
    quarantine_path = Path(quarantine_dir or ledger.path.parent / "quarantine")
    trash_path = Path(trash_dir or Path.home() / ".Trash")
    report = preflight(ledger, proposal_id, quarantine_dir=quarantine_path, trash_dir=trash_dir)
    if not report["ok"]:
        raise ValueError("preflight failed; proposal was not applied")
    plan = proposal["plan"]
    root_row = ledger.connection.execute("SELECT path FROM roots WHERE root_id=?", (plan["root_id"],)).fetchone()
    root_path = Path(root_row["path"])
    transaction_id = str(uuid.uuid4())
    now = utc_now()
    with ledger.transaction() as connection:
        _acquire_root_lock(connection, plan["root_id"], transaction_id)
        connection.execute(
            """
            INSERT INTO transactions(transaction_id, proposal_id, plan_hash, state, created_at, approval_id)
            VALUES(?, ?, ?, 'running', ?, ?)
            """,
            (transaction_id, proposal_id, proposal["plan_hash"], now, approval_id),
        )
        for ordinal, operation in enumerate(plan["operations"]):
            source = root_path / operation["source_relative_path"]
            destination = _destination_for(
                operation, root_path,
                quarantine_base=quarantine_path, trash_base=trash_path,
            )
            expected = operation["expected"]
            connection.execute(
                """
                INSERT INTO operations(
                    operation_id, transaction_id, ordinal, file_id, action, source_path,
                    destination_path, expected_device, expected_inode, expected_size,
                    expected_mtime_ns, expected_sha256, state
                ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending')
                """,
                (str(uuid.uuid4()), transaction_id, ordinal, operation["file_id"], operation["action"],
                 str(source), str(destination), expected["device"], expected["inode"],
                 expected["byte_size"], expected["mtime_ns"], expected.get("content_sha256")),
            )
        connection.execute(
            """
            UPDATE capability_approvals SET state='consumed', consumed_at=?, transaction_id=?
            WHERE approval_id=? AND state='active'
            """,
            (now, transaction_id, approval_id),
        )
        if connection.execute("SELECT changes() AS count").fetchone()["count"] != 1:
            raise ValueError("approval was consumed concurrently")
        connection.execute(
            "INSERT INTO audit_events(event_id, event_type, actor, subject_id, payload_json, created_at) VALUES(?, 'transaction.started', ?, ?, ?, ?)",
            (str(uuid.uuid4()), actor, transaction_id,
             canonical_json({"proposal_id": proposal_id, "plan_hash": proposal["plan_hash"], "approval_id": approval_id}), now),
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
            _validate_source(source, operation)
            action = operation["action"]
            if action != "trash":
                destination.parent.mkdir(parents=True, exist_ok=True)
                if destination.exists():
                    raise FileExistsError(str(destination))
            digest: str
            stat: os.stat_result | None = None
            result_file_id: str | None = None
            if action == "copy":
                digest = _copy_verified(source, destination)
                relative = str(destination.relative_to(root_path))
                result_file_id = _catalog_copy(ledger, operation["file_id"], destination, relative, digest)
            elif action == "move":
                try:
                    source.rename(destination)
                except OSError as exc:
                    if exc.errno != errno.EXDEV:
                        raise
                    # Cross-volume moves use the verified copy path (ADR-016).
                    digest = _copy_verified(source, destination)
                    source.unlink()
                digest = sha256_file(destination)
                stat = destination.stat()
                try:
                    relative = str(destination.relative_to(root_path))
                except ValueError:
                    # Destination is outside the registered root: the catalog
                    # keeps a sentinel like trash/quarantine so undo can restore.
                    ledger.connection.execute(
                        """
                        UPDATE files SET relative_path=?, status='moved_out', content_sha256=?, last_seen_at=? WHERE file_id=?
                        """,
                        (f"@moved/{destination}", digest, utc_now(), operation["file_id"]),
                    )
                    ledger.connection.execute("DELETE FROM search_fts WHERE file_id=?", (operation["file_id"],))
                else:
                    ledger.connection.execute(
                        """
                        UPDATE files SET relative_path=?, device=?, inode=?, byte_size=?, mtime_ns=?,
                            ctime_ns=?, content_sha256=?, last_seen_at=? WHERE file_id=?
                        """,
                        (relative, stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns,
                         stat.st_ctime_ns, digest, utc_now(), operation["file_id"]),
                    )
                    ledger.refresh_fts(operation["file_id"], destination.name, relative)
                ledger.connection.execute(
                    "INSERT OR IGNORE INTO content_objects(sha256, byte_size, first_seen_at) VALUES(?, ?, ?)",
                    (digest, stat.st_size, utc_now()),
                )
            elif action == "trash":
                digest = sha256_file(source)
                actual_trash = _recycle_file(source, trash_dir=trash_dir)
                destination = actual_trash
                try:
                    stat = destination.stat()
                except OSError:
                    stat = None
                ledger.connection.execute(
                    """
                    UPDATE files SET relative_path=?, status='trashed', content_sha256=?, last_seen_at=? WHERE file_id=?
                    """,
                    (f"@trash/{actual_trash.name}", digest, utc_now(), operation["file_id"]),
                )
                ledger.connection.execute("DELETE FROM search_fts WHERE file_id=?", (operation["file_id"],))
            else:
                try:
                    source.rename(destination)
                    digest = sha256_file(destination)
                except OSError as exc:
                    if exc.errno != errno.EXDEV:
                        raise
                    digest = _copy_verified(source, destination)
                    source.unlink()
                entry_id = str(uuid.uuid4())
                ledger.connection.execute(
                    """
                    INSERT INTO quarantine_entries(
                        entry_id, operation_id, file_id, root_id, original_relative_path,
                        quarantine_path, content_sha256, byte_size, state, created_at
                    ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, 'quarantined', ?)
                    """,
                    (entry_id, operation["operation_id"], operation["file_id"], plan["root_id"],
                     operation["source_path"].removeprefix(str(root_path) + os.sep), str(destination),
                     digest, operation["expected_size"], utc_now()),
                )
                ledger.connection.execute(
                    "UPDATE files SET relative_path=?, status='quarantined', content_sha256=?, last_seen_at=? WHERE file_id=?",
                    (f"@quarantine/{entry_id}", digest, utc_now(), operation["file_id"]),
                )
                ledger.connection.execute("DELETE FROM search_fts WHERE file_id=?", (operation["file_id"],))
            if stat is None:
                try:
                    stat = destination.stat()
                except OSError:
                    stat = None
            dev = stat.st_dev if stat else 0
            ino = stat.st_ino if stat else 0
            size = stat.st_size if stat else 0
            mtime_ns = stat.st_mtime_ns if stat else 0
            ledger.connection.execute(
                """
                UPDATE operations SET state='completed', destination_path=?, destination_device=?, destination_inode=?,
                    destination_size=?, destination_mtime_ns=?, destination_sha256=?, result_file_id=?,
                    completed_at=? WHERE operation_id=?
                """,
                (str(destination), dev, ino, size, mtime_ns, digest, result_file_id,
                 utc_now(), operation["operation_id"]),
            )
            ledger.connection.commit()
            completed += 1
        except (OSError, RuntimeError, ValueError) as exc:
            failure = str(exc)
            ledger.connection.execute(
                "UPDATE operations SET state='failed', error=? WHERE operation_id=?",
                (failure, operation["operation_id"]),
            )
            ledger.connection.commit()
            break

    uncertain_effect = any(
        Path(row["destination_path"]).exists()
        and (row["action"] == "copy" or not Path(row["source_path"]).exists())
        for row in operation_rows
        if row["state"] != "completed"
    )
    state = "completed" if completed == len(operation_rows) else ("partial" if completed or uncertain_effect else "failed")
    recovery = None if state == "completed" else {
        "completed_operations": completed,
        "remaining_operations": len(operation_rows) - completed,
        "guidance": "Inspect transaction-recovery; undo completed operations or resolve the failed path before a new proposal.",
    }
    ledger.connection.execute(
        "UPDATE transactions SET state=?, completed_at=?, error=?, recovery_json=? WHERE transaction_id=?",
        (state, utc_now(), failure, canonical_json(recovery) if recovery else None, transaction_id),
    )
    ledger.connection.execute(
        "UPDATE proposals SET state=?, updated_at=? WHERE proposal_id=?",
        ("applied" if state == "completed" else state, utc_now(), proposal_id),
    )
    if state != "partial":
        ledger.connection.execute("DELETE FROM root_locks WHERE root_id=? AND owner_token=?", (plan["root_id"], transaction_id))
    ledger.connection.commit()
    return {
        "transaction_id": transaction_id, "proposal_id": proposal_id,
        "plan_hash": proposal["plan_hash"], "approval_id": approval_id, "state": state,
        "completed_operations": completed, "total_operations": len(operation_rows),
        "error": failure, "recovery": recovery,
    }


def transaction_recovery(ledger: Ledger, transaction_id: str) -> dict[str, Any]:
    transaction = ledger.connection.execute("SELECT * FROM transactions WHERE transaction_id=?", (transaction_id,)).fetchone()
    if transaction is None:
        raise ValueError(f"unknown transaction_id: {transaction_id}")
    operations = ledger.connection.execute(
        "SELECT * FROM operations WHERE transaction_id=? ORDER BY ordinal", (transaction_id,)
    ).fetchall()
    checks = []
    for operation in operations:
        source = Path(operation["source_path"])
        destination = Path(operation["destination_path"])
        checks.append({
            "operation_id": operation["operation_id"], "action": operation["action"],
            "state": operation["state"], "source_exists": source.exists(),
            "destination_exists": destination.exists(), "error": operation["error"],
        })
    return {
        "transaction": dict(transaction), "operations": checks,
        "safe_actions": [
            "Use transaction-undo with the exact transaction ID to reverse completed unchanged operations.",
            "After resolving external path conflicts, create a fresh selection and proposal for remaining work.",
        ],
    }


def _verify_destination(row: Any, destination: Path) -> None:
    if not destination.exists():
        raise FileNotFoundError(f"transaction destination missing: {destination}")
    if row["action"] == "trash":
        try:
            if sha256_file(destination) != row["destination_sha256"]:
                raise RuntimeError(f"transaction destination content changed: {destination}")
        except PermissionError:
            pass
        return
    stat = destination.stat()
    if (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns) != (
        row["destination_device"], row["destination_inode"], row["destination_size"], row["destination_mtime_ns"],
    ):
        raise RuntimeError(f"transaction destination changed: {destination}")
    if sha256_file(destination) != row["destination_sha256"]:
        raise RuntimeError(f"transaction destination content changed: {destination}")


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
            _verify_destination(row, destination)
            action = row["action"]
            if action == "copy":
                destination.unlink()
                if row["result_file_id"]:
                    ledger.connection.execute(
                        "UPDATE files SET status='removed', last_seen_at=? WHERE file_id=?",
                        (utc_now(), row["result_file_id"]),
                    )
                    ledger.connection.execute("DELETE FROM search_fts WHERE file_id=?", (row["result_file_id"],))
            else:
                if source.exists():
                    raise FileExistsError(f"original source path is occupied: {source}")
                source.parent.mkdir(parents=True, exist_ok=True)
                try:
                    destination.rename(source)
                except OSError as exc:
                    if exc.errno != errno.EXDEV:
                        raise
                    _copy_verified(destination, source)
                    destination.unlink()
                stat = source.stat()
                root = ledger.connection.execute(
                    "SELECT path FROM roots WHERE root_id=(SELECT root_id FROM files WHERE file_id=?)",
                    (row["file_id"],),
                ).fetchone()
                relative = str(source.relative_to(Path(root["path"])))
                ledger.connection.execute(
                    """
                    UPDATE files SET relative_path=?, status='active', device=?, inode=?, byte_size=?,
                        mtime_ns=?, ctime_ns=?, content_sha256=?, last_seen_at=? WHERE file_id=?
                    """,
                    (relative, stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns,
                     stat.st_ctime_ns, row["destination_sha256"], utc_now(), row["file_id"]),
                )
                ledger.refresh_fts(row["file_id"], source.name, relative)
                if action == "quarantine":
                    ledger.connection.execute(
                        "UPDATE quarantine_entries SET state='restored', restored_at=? WHERE operation_id=?",
                        (utc_now(), row["operation_id"]),
                    )
            ledger.connection.execute(
                "UPDATE operations SET state='undone', completed_at=? WHERE operation_id=?",
                (utc_now(), row["operation_id"]),
            )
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
        "DELETE FROM root_locks WHERE transaction_id=?", (transaction_id,)
    )
    ledger.connection.execute(
        "INSERT INTO audit_events(event_id, event_type, actor, subject_id, payload_json, created_at) VALUES(?, 'transaction.undo', ?, ?, ?, ?)",
        (str(uuid.uuid4()), actor, transaction_id, canonical_json({"restored": restored, "errors": errors}), utc_now()),
    )
    ledger.connection.commit()
    return {"transaction_id": transaction_id, "state": state, "restored": restored, "errors": errors}
