"""Phase 2 task facade: agent verbs that carry only a case handle.

Each command here is thin orchestration over the existing engine (cases,
baseline index, hashing, selections, organization compilation, preflight,
capability approvals, journaled apply/undo).  The agent never carries
selection IDs, specs, proposal IDs, or capability tokens in normal use:
``--case`` plus at most an owner-approved plan hash and actor name.

Task verbs are non-authorizing by construction.  ``organize`` only compiles
and persists a proposal (it never mutates files); ``apply`` is the single
mutation entry and requires the exact plan hash plus an actor, mints one
single-use capability through the existing approval mechanism, and re-runs the
live preflight before any journal entry.  Symlinks are never cataloged (the
scanner skips them), so no facade step can select, move, or follow one.

Keeper policy (documented contract for ``find --duplicates``): per verified
SHA-256 group, the keeper is the member with the fewest relative-path
segments; ties break by lexicographic relative path.  Every other member is a
redundant copy and only redundant copies enter the selection.  A redundant
compound primary (RAW+sidecar, Live Photo) carries its companions through the
existing compile-time co-movement expansion; keeper companions are never
touched.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from .agentapi import (
    OPERATIONS,
    PFIError,
    _validate_max_bytes,
    case_context,
)
from .cases import _case_row, create_case, link_case_object, resume_case
from .db import Ledger
from .knowledge import build_exact_duplicate_relationships
from .pipeline import baseline_index
from .plans import (
    InvalidPackageOperationError,
    apply_proposal,
    create_approval,
    preflight,
    proposal_details,
    undo_transaction,
)
from .reviews import TERMINAL_DISPOSITIONS, review_counts
from .scanner import hash_files, register_root
from .search import create_selection
from .specs import compile_organization_spec
from .util import canonical_json, normalized_path, sha256_file


TASK_SCHEMA_VERSION = 1
TASK_COMMANDS = (
    "start", "inspect", "find", "enrich", "organize", "review", "apply",
    "verify", "undo", "resume",
)
DEFAULT_TASK_MAX_BYTES = 16_384
FACET_LIMIT = 10
SAMPLE_GROUP_LIMIT = 5
SAMPLE_MEMBER_LIMIT = 3
SAMPLE_OP_LIMIT = 5
WARNING_LIMIT = 8
DUPLICATES_QUERY_TYPE = "task-duplicates"
KEEPER_POLICY = "min-relative-path-depth-then-lexicographic"


# --------------------------------------------------------------------------
# shared helpers
# --------------------------------------------------------------------------


def _fit(
    envelope: dict[str, Any], max_bytes: int, *, sample_fields: tuple[str, ...]
) -> dict[str, Any]:
    """Progressively trim bounded sample lists until the envelope fits."""
    _validate_max_bytes(max_bytes)
    for _ in range(512):
        if len(canonical_json(envelope).encode("utf-8")) + 1 <= max_bytes:
            return envelope
        for field in sample_fields:
            value = envelope.get(field)
            if isinstance(value, list) and value:
                trimmed = value.pop()
                if isinstance(trimmed, dict):
                    for key in ("extension_facets", "warnings", "samples", "mismatches"):
                        if isinstance(trimmed.get(key), list) and trimmed[key]:
                            trimmed[key].pop()
                break
        else:
            raise PFIError(
                "PFI_OUTPUT_TOO_LARGE",
                message=(
                    f"task envelope cannot fit within max_bytes {max_bytes} "
                    "after trimming every bounded sample"
                ),
            )
    raise PFIError("PFI_OUTPUT_TOO_LARGE", message="task envelope trimming did not converge")


def _case(ledger: Ledger, case_id: str) -> dict[str, Any]:
    try:
        return _case_row(ledger, case_id)
    except ValueError as exc:
        raise PFIError(
            "PFI_CASE_NOT_FOUND", message="no case exists with the given case_id"
        ) from exc


def _require_open(ledger: Ledger, case_id: str) -> dict[str, Any]:
    case = _case(ledger, case_id)
    if case["status"] in ("completed", "abandoned"):
        raise PFIError(
            "PFI_CASE_TERMINAL",
            message=f"case {case_id} is {case['status']}; it cannot accept more work",
        )
    return case


def _admitted_roots(ledger: Ledger, case_id: str) -> list[dict[str, Any]]:
    return [
        dict(row)
        for row in ledger.connection.execute(
            """
            SELECT r.root_id, r.path FROM case_roots cr
            JOIN roots r ON r.root_id=cr.root_id
            WHERE cr.case_id=? AND cr.root_id IS NOT NULL
            ORDER BY cr.path
            """,
            (case_id,),
        ).fetchall()
    ]


def _root_has_finished_scan(ledger: Ledger, root_id: str) -> bool:
    return ledger.connection.execute(
        "SELECT 1 FROM scans WHERE root_id=? AND state IN ('complete', 'partial') LIMIT 1",
        (root_id,),
    ).fetchone() is not None


def _latest_case_target(ledger: Ledger, case_id: str, link_type: str) -> str | None:
    row = ledger.connection.execute(
        """
        SELECT l.target_id FROM case_links l
        WHERE l.case_id=? AND l.link_type=?
        ORDER BY l.created_at DESC, l.case_link_id DESC LIMIT 1
        """,
        (case_id, link_type),
    ).fetchone()
    return str(row["target_id"]) if row is not None else None


def _find_selection(ledger: Ledger, case_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return the latest case-linked duplicate-finder selection and its query."""
    rows = ledger.connection.execute(
        """
        SELECT s.* FROM case_links l
        JOIN selections s ON s.selection_id=l.target_id
        WHERE l.case_id=? AND l.link_type='selection'
        ORDER BY l.created_at DESC, l.case_link_id DESC
        """,
        (case_id,),
    ).fetchall()
    for row in rows:
        try:
            query = json.loads(row["query_json"])
        except json.JSONDecodeError:
            continue
        if isinstance(query, dict) and query.get("type") == DUPLICATES_QUERY_TYPE:
            return dict(row), query
    return {}, {}


def _action(verb: str, case_id: str, *, suffix: str = "") -> dict[str, Any]:
    entry = OPERATIONS[verb]
    return {
        "id": verb,
        "command": f"pfi {verb} --case {case_id}{suffix}",
        "mutates_filesystem": bool(entry["mutates_filesystem"]),
        "writes_ledger": bool(entry["writes_ledger"]),
        "description": entry["description"],
    }


def _normalize_subtree(subtree: str) -> str:
    candidate = Path(str(subtree))
    if candidate.is_absolute() or ".." in candidate.parts:
        raise PFIError(
            "PFI_INVALID_ARGUMENT",
            message=f"--subtree must be a root-relative path without '..': {subtree}",
        )
    normalized = os.path.normpath(str(candidate))
    if normalized in {"", "."}:
        raise PFIError(
            "PFI_INVALID_ARGUMENT",
            message="--subtree must name a subdirectory, not the root",
        )
    return normalized


def _preflight_issue_code(issue: dict[str, Any]) -> str:
    kind = str(issue.get("kind"))
    if kind in {"sourceChanged", "sourceContentChanged", "sourceMissing"}:
        return "PFI_SOURCE_CHANGED"
    if kind in {"destinationExists", "destinationLedgerOccupied"}:
        return "PFI_DESTINATION_COLLISION"
    if kind == "invalidPackageOperation":
        return "PFI_PACKAGE_PROTECTED"
    if kind in {"coMovementReviewRequired", "coMovementPartialUnit"}:
        return "PFI_STATE_MISMATCH"
    return "PFI_PREFLIGHT_FAILED"


# --------------------------------------------------------------------------
# start
# --------------------------------------------------------------------------


def start_task(
    ledger: Ledger,
    path: str | Path,
    *,
    objective: str | None = None,
    case_id: str | None = None,
    max_bytes: int = DEFAULT_TASK_MAX_BYTES,
) -> dict[str, Any]:
    """Create or resume the durable case for one bounded root; never scans."""
    try:
        root_path = normalized_path(path)
    except OSError as exc:
        raise PFIError(
            "PFI_INVALID_ARGUMENT", message=f"root path is not accessible: {path}"
        ) from exc
    if not root_path.is_dir():
        raise PFIError(
            "PFI_INVALID_ARGUMENT", message=f"root path is not a directory: {root_path}"
        )
    reused = False
    if case_id is not None:
        _require_open(ledger, case_id)
        proposed = ledger.connection.execute(
            "SELECT 1 FROM case_roots WHERE case_id=? AND path=?",
            (case_id, str(root_path)),
        ).fetchone()
        if proposed is None:
            raise PFIError(
                "PFI_STATE_MISMATCH",
                message=f"root {root_path} is not part of case {case_id}",
            )
        reused = True
    else:
        row = ledger.connection.execute(
            """
            SELECT cr.case_id AS case_id FROM case_roots cr
            JOIN cases c ON c.case_id=cr.case_id
            WHERE cr.path=? AND c.status NOT IN ('completed', 'abandoned')
            ORDER BY c.updated_at DESC LIMIT 1
            """,
            (str(root_path),),
        ).fetchone()
        if row is not None:
            case_id = str(row["case_id"])
            reused = True
        else:
            if not objective or not str(objective).strip():
                raise PFIError(
                    "PFI_INVALID_ARGUMENT",
                    message="--objective is required when creating a new case",
                )
            created = create_case(ledger, {
                "schema_version": 1,
                "objective": str(objective),
                "operating_mode": "shadow_organization",
                "roots": [str(root_path)],
                "actor": "owner",
            })
            case_id = created["case_id"]
    registered = ledger.connection.execute(
        "SELECT root_id FROM roots WHERE path=?", (str(root_path),)
    ).fetchone()
    if registered is not None:
        root_id = str(registered["root_id"])
    else:
        try:
            root_id = str(register_root(ledger, root_path)["root_id"])
        except ValueError as exc:
            raise PFIError("PFI_INVALID_ARGUMENT", message=str(exc)) from exc
    link_case_object(
        ledger, case_id, link_type="root", target_id=root_id, actor="owner",
        note="task start",
    )
    case = _case_row(ledger, case_id)
    case_root = ledger.connection.execute(
        "SELECT preview_json FROM case_roots WHERE case_id=? AND root_id=?",
        (case_id, root_id),
    ).fetchone()
    preview = json.loads(case_root["preview_json"]) if case_root else {}
    envelope = {
        "schema_version": TASK_SCHEMA_VERSION,
        "summary_type": "task-start",
        "case_id": case_id,
        "objective": case["objective"],
        "root": {"root_id": root_id, "path": str(root_path)},
        "reused_case": reused,
        "preview": {
            "file_count": preview.get("file_count", 0),
            "total_bytes": preview.get("total_bytes", 0),
            "truncated": bool(preview.get("truncated")),
            "placeholder_count": preview.get("placeholder_count", 0),
            "symlink_count": preview.get("symlink_count", 0),
            "inaccessible_count": preview.get("inaccessible_count", 0),
        },
        "note": "start registers and previews the root only; content is never scanned here",
        "next_actions": [_action("inspect", case_id)],
    }
    return _fit(envelope, max_bytes, sample_fields=("next_actions",))


# --------------------------------------------------------------------------
# inspect
# --------------------------------------------------------------------------


def _case_baseline_run(ledger: Ledger, case_id: str, root_id: str) -> Any:
    rows = ledger.connection.execute(
        """
        SELECT r.* FROM case_links l
        JOIN pipeline_runs r ON r.run_id=l.target_id
        WHERE l.case_id=? AND l.link_type='pipeline-run' AND r.kind='baseline-index'
        ORDER BY l.created_at DESC, l.case_link_id DESC
        """,
        (case_id,),
    ).fetchall()
    for row in rows:
        if root_id in json.loads(row["root_ids_json"] or "[]"):
            return row
    return None


def inspect_task(
    ledger: Ledger, case_id: str, *, max_bytes: int = DEFAULT_TASK_MAX_BYTES
) -> dict[str, Any]:
    """Run or resume the durable baseline index for the case roots."""
    _require_open(ledger, case_id)
    admitted = _admitted_roots(ledger, case_id)
    if not admitted:
        raise PFIError(
            "PFI_STATE_MISMATCH",
            message="case has no admitted roots; run pfi start <path> first",
        )
    roots: list[dict[str, Any]] = []
    runs: list[dict[str, Any]] = []
    for admitted_root in admitted:
        root_id = str(admitted_root["root_id"])
        run = _case_baseline_run(ledger, case_id, root_id)
        if run is not None and run["state"] == "complete":
            result = {"run": {"state": "complete", "run_id": run["run_id"]}}
            resumed = False
        elif run is not None:
            result = baseline_index(ledger, resume_run_id=str(run["run_id"]))
            resumed = True
        else:
            result = baseline_index(ledger, admitted_root["path"])
            link_case_object(
                ledger, case_id, link_type="pipeline-run",
                target_id=result["run"]["run_id"], actor="pfi-inspect",
                note="inspect baseline index",
            )
            resumed = False
        run_state = str(result["run"]["state"])
        runs.append({
            "run_id": result["run"]["run_id"], "root_id": root_id,
            "state": run_state, "resumed": resumed,
        })
        files_row = ledger.connection.execute(
            """
            SELECT COUNT(*) AS files, COALESCE(SUM(byte_size), 0) AS bytes,
                   COALESCE(SUM(CASE WHEN materialization_state='placeholder' THEN 1 ELSE 0 END), 0) AS placeholders
            FROM files WHERE root_id=? AND status='active'
            """,
            (root_id,),
        ).fetchone()
        facets = ledger.connection.execute(
            """
            SELECT extension, COUNT(*) AS count FROM files
            WHERE root_id=? AND status='active'
            GROUP BY extension ORDER BY count DESC, extension LIMIT ?
            """,
            (root_id, FACET_LIMIT),
        ).fetchall()
        duplicate_groups = ledger.connection.execute(
            """
            SELECT COUNT(*) AS groups FROM (
              SELECT 1 FROM files
              WHERE root_id=? AND status='active'
                AND content_sha256 IS NOT NULL AND content_sha256 NOT LIKE 'probe:%'
              GROUP BY content_sha256 HAVING COUNT(*) > 1
            )
            """,
            (root_id,),
        ).fetchone()["groups"]
        last_scan = ledger.connection.execute(
            "SELECT error_count FROM scans WHERE root_id=? ORDER BY started_at DESC LIMIT 1",
            (root_id,),
        ).fetchone()
        roots.append({
            "root_id": root_id,
            "path": str(admitted_root["path"]),
            "files": int(files_row["files"]),
            "bytes": int(files_row["bytes"]),
            "extension_facets": [
                {"extension": row["extension"] or "[none]", "count": row["count"]}
                for row in facets
            ],
            "exact_duplicate_groups": int(duplicate_groups),
            "placeholder_files": int(files_row["placeholders"]),
            "scan_error_count": int(last_scan["error_count"]) if last_scan else 0,
        })
    envelope = {
        "schema_version": TASK_SCHEMA_VERSION,
        "summary_type": "task-inspect",
        "case_id": case_id,
        "hydration_policy": "local_only",
        "roots": roots,
        "runs": runs,
        "next_actions": [_action("find", case_id, suffix=" --duplicates")],
    }
    return _fit(envelope, max_bytes, sample_fields=("roots", "runs", "next_actions"))


# --------------------------------------------------------------------------
# find --duplicates
# --------------------------------------------------------------------------


def find_task(
    ledger: Ledger,
    case_id: str,
    *,
    duplicates: bool = False,
    subtree: str | None = None,
    max_bytes: int = DEFAULT_TASK_MAX_BYTES,
) -> dict[str, Any]:
    """Build one immutable selection of redundant exact-duplicate copies."""
    if not duplicates:
        raise PFIError(
            "PFI_UNSUPPORTED_OPERATION",
            message=(
                "only --duplicates is supported in this build; other finder "
                "modes arrive with enrichment orchestration"
            ),
        )
    _require_open(ledger, case_id)
    admitted = _admitted_roots(ledger, case_id)
    if not admitted:
        raise PFIError(
            "PFI_STATE_MISMATCH", message="run pfi start and pfi inspect first"
        )
    if not all(_root_has_finished_scan(ledger, root["root_id"]) for root in admitted):
        raise PFIError(
            "PFI_STATE_MISMATCH",
            message="case roots have no finished scan; run pfi inspect first",
        )
    if len(admitted) != 1:
        raise PFIError(
            "PFI_STATE_MISMATCH",
            message=(
                f"find currently requires exactly one admitted case root "
                f"(case has {len(admitted)})"
            ),
        )
    root = admitted[0]
    root_id = str(root["root_id"])
    subtree_value = _normalize_subtree(subtree) if subtree else None

    def scoped_rows() -> list[dict[str, Any]]:
        return [
            dict(row)
            for row in ledger.connection.execute(
                """
                SELECT file_id, relative_path, content_sha256, byte_size,
                       materialization_state
                FROM files WHERE root_id=? AND status='active' ORDER BY relative_path
                """,
                (root_id,),
            ).fetchall()
            if subtree_value is None
            or row["relative_path"].startswith(subtree_value + "/")
        ]

    rows = scoped_rows()
    placeholders = [r for r in rows if r["materialization_state"] == "placeholder"]
    candidates = [r for r in rows if r["materialization_state"] != "placeholder"]
    probe_counts: dict[str, int] = {}
    for row in candidates:
        digest = row["content_sha256"]
        if digest and digest.startswith("probe:"):
            probe_counts[digest] = probe_counts.get(digest, 0) + 1
    upgrade_ids = sorted(
        {
            row["file_id"]
            for row in candidates
            if row["content_sha256"] is None
            or probe_counts.get(row["content_sha256"], 0) >= 2
        }
    )
    upgraded = 0
    if upgrade_ids:
        report = hash_files(
            ledger, root_id=root_id, file_ids=upgrade_ids,
            hydration_policy="local_only",
        )
        upgraded = int(report["hashed_count"])

    refreshed = {row["file_id"]: row for row in scoped_rows()}
    verified: dict[str, list[dict[str, Any]]] = {}
    unverified = 0
    for row in candidates:
        digest = refreshed[row["file_id"]]["content_sha256"]
        if digest and not digest.startswith("probe:"):
            verified.setdefault(digest, []).append(row)
        else:
            unverified += 1
    groups = {
        digest: members
        for digest, members in verified.items()
        if len(members) > 1
    }
    build_exact_duplicate_relationships(ledger, root_id)

    redundant_ids: list[str] = []
    sample_groups: list[dict[str, Any]] = []
    keepers: list[dict[str, Any]] = []
    for digest in sorted(groups):
        members = sorted(
            groups[digest],
            key=lambda item: (item["relative_path"].count("/"), item["relative_path"]),
        )
        keepers.append(members[0])
        redundant_ids.extend(member["file_id"] for member in members[1:])
        if len(sample_groups) < SAMPLE_GROUP_LIMIT:
            sample_groups.append({
                "sha256": digest,
                "keeper": members[0]["relative_path"],
                "redundant": [m["relative_path"] for m in members[1:SAMPLE_MEMBER_LIMIT + 1]],
                "item_count": len(members),
            })

    selection: dict[str, Any] | None = None
    if redundant_ids:
        by_id = {row["file_id"]: row for row in candidates}
        redundant_ids.sort(key=lambda file_id: by_id[file_id]["relative_path"])
        selection = create_selection(
            ledger,
            file_ids=redundant_ids,
            query={
                "type": DUPLICATES_QUERY_TYPE,
                "case_id": case_id,
                "subtree": subtree_value,
                "keeper_policy": KEEPER_POLICY,
                "group_count": len(groups),
            },
            root_id=root_id,
        )
        link_case_object(
            ledger, case_id, link_type="selection",
            target_id=selection["selection_id"], actor="pfi-find",
            note="find --duplicates redundant copies",
        )
    next_actions = (
        [_action("organize", case_id)] if selection else [_action("resume", case_id)]
    )
    envelope = {
        "schema_version": TASK_SCHEMA_VERSION,
        "summary_type": "task-find",
        "case_id": case_id,
        "mode": "duplicates",
        "subtree": subtree_value,
        "root": {"root_id": root_id, "path": str(root["path"])},
        "selection": (
            {"selection_id": selection["selection_id"], "item_count": selection["count"]}
            if selection else None
        ),
        "group_count": len(groups),
        "redundant_item_count": len(redundant_ids),
        "redundant_bytes": sum(
            int(refreshed[file_id]["byte_size"]) for file_id in redundant_ids
        ),
        "identity_upgrades": upgraded,
        "skipped": {
            "unverified": unverified,
            "placeholder": len(placeholders),
        },
        "keeper_policy": KEEPER_POLICY,
        "sample_groups": sample_groups,
        "next_actions": next_actions,
    }
    return _fit(
        envelope, max_bytes, sample_fields=("sample_groups", "next_actions")
    )


# --------------------------------------------------------------------------
# organize (compile only; never mutates)
# --------------------------------------------------------------------------


def organize_task(
    ledger: Ledger,
    case_id: str,
    *,
    effect: str = "trash",
    destination: str | None = None,
    structure: str = "preserve",
    subtree: str | None = None,
    preview: bool = True,
    max_bytes: int = DEFAULT_TASK_MAX_BYTES,
) -> dict[str, Any]:
    """Compile and persist the shadow organization proposal for the find selection."""
    if effect not in ("trash", "move"):
        raise PFIError(
            "PFI_INVALID_ARGUMENT", message="--effect must be trash or move"
        )
    if structure not in ("preserve", "flatten"):
        raise PFIError(
            "PFI_INVALID_ARGUMENT", message="--structure must be preserve or flatten"
        )
    _require_open(ledger, case_id)
    selection, query = _find_selection(ledger, case_id)
    if not selection:
        raise PFIError(
            "PFI_STATE_MISMATCH",
            message="case has no duplicate selection; run pfi find --duplicates first",
        )
    root_id = str(selection["root_id"])
    root_row = ledger.connection.execute(
        "SELECT path FROM roots WHERE root_id=?", (root_id,)
    ).fetchone()
    root_path = Path(str(root_row["path"]))
    find_subtree = query.get("subtree")
    if subtree is not None:
        effective_subtree = _normalize_subtree(subtree)
        if find_subtree and effective_subtree != find_subtree and not effective_subtree.startswith(
            str(find_subtree) + "/"
        ):
            raise PFIError(
                "PFI_INVALID_ARGUMENT",
                message="--subtree must be equal to or inside the find subtree",
            )
    else:
        effective_subtree = find_subtree

    rule: dict[str, Any] = {
        "name": "task-organize",
        "when": [],
        "action": effect,
        "reason": "redundant exact duplicate copy",
    }
    destination_note = "native macOS Trash"
    if effect == "move":
        if not destination:
            raise PFIError(
                "PFI_INVALID_ARGUMENT",
                message="--destination is required with --effect move",
            )
        candidate = Path(str(destination)).expanduser()
        destination_path = candidate if candidate.is_absolute() else root_path / candidate
        destination_path = normalized_path(destination_path, strict=False)
        if destination_path == root_path:
            raise PFIError(
                "PFI_INVALID_ARGUMENT",
                message="--destination must differ from the case root",
            )
        if destination_path.is_relative_to(root_path):
            rule["destination_folder"] = destination_path.relative_to(root_path).as_posix()
        else:
            rule["destination_folder"] = str(destination_path)
        destination_note = str(destination_path)

    spec: dict[str, Any] = {
        "schema_version": 1,
        "selection_id": selection["selection_id"],
        "summary": (
            f"Task organize: {effect} {selection['item_count']} redundant "
            f"duplicate copies ({structure})"
        ),
        "rules": [rule],
        "destination_mode": "flat" if structure == "flatten" else "preserve",
        "collision_policy": "suffix" if structure == "flatten" else "error",
    }
    if structure == "preserve" and effective_subtree:
        spec["structure_base"] = effective_subtree
    try:
        compiled = compile_organization_spec(ledger, spec, persist_proposal=True)
    except InvalidPackageOperationError as exc:
        raise PFIError(
            "PFI_PACKAGE_PROTECTED", message=str(exc), recovery=f"pfi review --case {case_id}"
        ) from exc
    except ValueError as exc:
        if "co-movement review required" in str(exc):
            raise PFIError(
                "PFI_STATE_MISMATCH", message=str(exc)
            ) from exc
        raise PFIError("PFI_INVALID_ARGUMENT", message=str(exc)) from exc
    proposal = compiled["proposal"]
    link_case_object(
        ledger, case_id, link_type="proposal", target_id=proposal["proposal_id"],
        actor="pfi-organize", note="organize compiled shadow plan",
    )
    plan = proposal_details(ledger, proposal["proposal_id"])["plan"]
    effect_counts: dict[str, dict[str, int]] = {}
    for operation in plan["operations"]:
        bucket = effect_counts.setdefault(
            operation["action"], {"items": 0, "bytes": 0}
        )
        bucket["items"] += 1
        bucket["bytes"] += int(operation["expected"]["byte_size"])
    samples = [
        {
            "source": operation["source_relative_path"],
            "destination": operation.get("destination_absolute")
            or operation["destination_relative_path"],
            "action": operation["action"],
            "co_movement": "co_movement_parent" in operation,
        }
        for operation in sorted(
            plan["operations"], key=lambda item: item["source_relative_path"]
        )[:SAMPLE_OP_LIMIT]
    ]
    envelope = {
        "schema_version": TASK_SCHEMA_VERSION,
        "summary_type": "task-organize",
        "case_id": case_id,
        "proposal_id": proposal["proposal_id"],
        "plan_hash": proposal["plan_hash"],
        "effect": effect,
        "structure": structure,
        "subtree": effective_subtree,
        "destination": destination_note,
        "mutates": False,
        "preview_only": True,
        "operation_count": compiled["operation_count"],
        "effect_counts": effect_counts,
        "collision_count": int(compiled.get("collision_count", 0)),
        "co_movement_expanded_file_ids": proposal.get("co_movement_expanded_file_ids", []),
        "samples": samples,
        "next_actions": [_action("review", case_id)],
    }
    return _fit(envelope, max_bytes, sample_fields=("samples", "next_actions"))


# --------------------------------------------------------------------------
# review (read-only live preflight)
# --------------------------------------------------------------------------


def review_task(
    ledger: Ledger, case_id: str, *, max_bytes: int = DEFAULT_TASK_MAX_BYTES
) -> dict[str, Any]:
    """Live preflight, consequences, and the exact plan hash for owner approval."""
    _case(ledger, case_id)
    proposal_id = _latest_case_target(ledger, case_id, "proposal")
    if proposal_id is None:
        raise PFIError(
            "PFI_STATE_MISMATCH",
            message="case has no proposal; run pfi organize first",
        )
    details = proposal_details(ledger, proposal_id)
    plan = details["plan"]
    plan_hash = details["plan_hash"]
    warnings: list[dict[str, Any]] = []
    preflight_ok = False
    try:
        report = preflight(ledger, proposal_id)
        preflight_ok = bool(report["ok"])
        for issue in report["issues"][:WARNING_LIMIT]:
            warnings.append({
                "code": _preflight_issue_code(issue),
                "kind": issue.get("kind"),
                "detail": {
                    key: value for key, value in issue.items()
                    if key in {"path", "file_id", "reason", "error", "occupied_by"}
                },
            })
    except OSError as exc:
        warnings.append({
            "code": "PFI_PERMISSION_DENIED", "kind": "preflightOSError", "detail": {"error": str(exc)},
        })
    effect_counts: dict[str, dict[str, int]] = {}
    for operation in plan["operations"]:
        bucket = effect_counts.setdefault(
            operation["action"], {"items": 0, "bytes": 0}
        )
        bucket["items"] += 1
        bucket["bytes"] += int(operation["expected"]["byte_size"])
    destination_tree = [
        {
            "action": operation["action"],
            "source": operation["source_relative_path"],
            "destination": operation.get("destination_absolute")
            or operation["destination_relative_path"],
        }
        for operation in sorted(
            plan["operations"], key=lambda item: item["source_relative_path"]
        )[:SAMPLE_OP_LIMIT]
    ]
    counts = review_counts(ledger, case_id)
    unresolved = sum(
        value for status, value in counts.items()
        if status not in TERMINAL_DISPOSITIONS
    )
    if preflight_ok:
        next_actions = [{
            **_action("apply", case_id),
            "command": (
                f"pfi apply --case {case_id} --approved-plan {plan_hash} "
                "--actor <owner>"
            ),
        }]
    else:
        next_actions = [{
            "id": "wait",
            "command": None,
            "mutates_filesystem": False,
            "writes_ledger": False,
            "description": (
                "resolve preflight warnings; apply is withheld until preflight is clean"
            ),
        }]
    envelope = {
        "schema_version": TASK_SCHEMA_VERSION,
        "summary_type": "task-review",
        "case_id": case_id,
        "proposal_id": proposal_id,
        "plan_hash": plan_hash,
        "preflight_ok": preflight_ok,
        "operation_count": len(plan["operations"]),
        "effect_counts": effect_counts,
        "destination_sample": destination_tree,
        "warnings": warnings,
        "unresolved_case_review_items": int(unresolved),
        "next_actions": next_actions,
    }
    return _fit(
        envelope, max_bytes, sample_fields=("destination_sample", "warnings", "next_actions")
    )


# --------------------------------------------------------------------------
# apply (the only mutation entry)
# --------------------------------------------------------------------------


def apply_task(
    ledger: Ledger,
    case_id: str,
    approved_plan: str,
    actor: str,
    *,
    trash_dir: str | Path | None = None,
    expires_minutes: int = 30,
    max_bytes: int = DEFAULT_TASK_MAX_BYTES,
) -> dict[str, Any]:
    """Apply the exact approved plan hash under one single-use capability."""
    _require_open(ledger, case_id)
    proposal_id = _latest_case_target(ledger, case_id, "proposal")
    if proposal_id is None:
        raise PFIError(
            "PFI_STATE_MISMATCH",
            message="case has no proposal; run pfi organize first",
        )
    details = proposal_details(ledger, proposal_id)
    if approved_plan != details["plan_hash"]:
        raise PFIError(
            "PFI_PLAN_HASH_MISMATCH",
            message=(
                f"approved plan hash {approved_plan} does not match the case's "
                f"latest proposal {details['plan_hash']}"
            ),
            recovery=f"pfi review --case {case_id}",
        )
    try:
        report = preflight(ledger, proposal_id, trash_dir=trash_dir)
    except OSError as exc:
        raise PFIError(
            "PFI_PERMISSION_DENIED",
            message=str(exc),
            recovery=f"pfi verify --case {case_id}",
        ) from exc
    if not report["ok"]:
        issue = report["issues"][0]
        raise PFIError(
            _preflight_issue_code(issue),
            message=f"live preflight refused the plan: {issue.get('kind')}",
            recovery=f"pfi review --case {case_id}",
        )
    plan = details["plan"]
    plan_effects = sorted({operation["action"] for operation in plan["operations"]})
    approval = create_approval(
        ledger, proposal_id, approved_plan, actor=actor, effects=plan_effects,
        expires_minutes=expires_minutes,
    )
    try:
        result = apply_proposal(
            ledger, proposal_id, approval["approval_id"], actor=actor,
            trash_dir=trash_dir,
        )
    except ValueError as exc:
        raise PFIError(
            "PFI_PREFLIGHT_FAILED",
            message=str(exc),
            recovery=f"pfi verify --case {case_id}",
        ) from exc
    except OSError as exc:
        raise PFIError(
            "PFI_PERMISSION_DENIED",
            message=str(exc),
            recovery=f"pfi verify --case {case_id}",
        ) from exc
    transaction_id = result["transaction_id"]
    if result["state"] != "completed":
        error_text = str(result.get("error") or "")
        code = (
            "PFI_PERMISSION_DENIED" if "permission" in error_text.lower()
            else "PFI_PREFLIGHT_FAILED"
        )
        raise PFIError(
            code,
            message=(
                f"transaction {transaction_id} finished in state "
                f"{result['state']}: {error_text}"
            ),
            recovery=(
                f"pfi transaction-recovery {transaction_id}; pfi verify --case {case_id}"
            ),
        )
    link_case_object(
        ledger, case_id, link_type="transaction", target_id=transaction_id,
        actor=actor, note="apply approved plan",
    )
    totals = {
        str(row["action"]): {"items": int(row["items"]), "bytes": int(row["bytes"])}
        for row in ledger.connection.execute(
            """
            SELECT action, COUNT(*) AS items,
                   COALESCE(SUM(CASE WHEN state='completed' THEN expected_size ELSE 0 END), 0) AS bytes
            FROM operations WHERE transaction_id=? GROUP BY action
            """,
            (transaction_id,),
        ).fetchall()
    }
    digest_row = ledger.connection.execute(
        """
        SELECT COUNT(*) AS completed,
               COALESCE(SUM(CASE WHEN destination_sha256 IS NOT NULL THEN 1 ELSE 0 END), 0) AS verified
        FROM operations WHERE transaction_id=?
        """,
        (transaction_id,),
    ).fetchone()
    envelope = {
        "schema_version": TASK_SCHEMA_VERSION,
        "summary_type": "task-apply",
        "case_id": case_id,
        "transaction_id": transaction_id,
        "plan_hash": approved_plan,
        "actor": actor,
        "state": result["state"],
        "effect_totals": totals,
        "verification": {
            "completed_operations": int(digest_row["completed"]),
            "digest_verified_operations": int(digest_row["verified"]),
        },
        "next_actions": [
            _action("verify", case_id),
            _action("undo", case_id, suffix=f" --transaction {transaction_id} --approve"),
        ],
    }
    return _fit(envelope, max_bytes, sample_fields=("next_actions",))


# --------------------------------------------------------------------------
# verify (read-only)
# --------------------------------------------------------------------------


def verify_task(
    ledger: Ledger,
    case_id: str,
    *,
    deep: bool = False,
    max_bytes: int = DEFAULT_TASK_MAX_BYTES,
) -> dict[str, Any]:
    """Check the latest case transaction journal, sources, and destinations."""
    _case(ledger, case_id)
    transaction_id = _latest_case_target(ledger, case_id, "transaction")
    if transaction_id is None:
        raise PFIError(
            "PFI_STATE_MISMATCH",
            message="case has no transaction; run pfi apply first",
        )
    transaction = ledger.connection.execute(
        "SELECT * FROM transactions WHERE transaction_id=?", (transaction_id,)
    ).fetchone()
    operations = ledger.connection.execute(
        "SELECT * FROM operations WHERE transaction_id=? ORDER BY ordinal",
        (transaction_id,),
    ).fetchall()

    mismatches: list[dict[str, Any]] = []
    checked = 0
    for operation in operations:
        if operation["state"] != "completed":
            mismatches.append({
                "operation_id": operation["operation_id"],
                "kind": "incompleteOperation",
                "detail": operation["error"] or operation["state"],
            })
            continue
        source = Path(operation["source_path"])
        destination = Path(operation["destination_path"])
        checked += 1
        if operation["action"] in ("move", "trash", "quarantine") and source.exists():
            mismatches.append({
                "operation_id": operation["operation_id"],
                "kind": "sourceStillPresent",
                "detail": str(source),
            })
        if not destination.exists():
            mismatches.append({
                "operation_id": operation["operation_id"],
                "kind": "destinationMissing",
                "detail": str(destination),
            })
            continue
        try:
            stat = destination.stat()
            if int(stat.st_size) != int(operation["destination_size"] or 0):
                mismatches.append({
                    "operation_id": operation["operation_id"],
                    "kind": "destinationSizeMismatch",
                    "detail": str(destination),
                })
            if deep:
                if sha256_file(destination) != operation["destination_sha256"]:
                    mismatches.append({
                        "operation_id": operation["operation_id"],
                        "kind": "destinationContentMismatch",
                        "detail": str(destination),
                    })
        except OSError as exc:
            mismatches.append({
                "operation_id": operation["operation_id"],
                "kind": "destinationUnreadable",
                "detail": str(exc),
            })
    journal_complete = str(transaction["state"]) == "completed"
    ok = journal_complete and not mismatches
    if ok:
        next_actions = [_action("undo", case_id, suffix=" --approve")]
    else:
        next_actions = [
            {
                **_action("undo", case_id, suffix=" --approve"),
                "description": "undo unchanged completed operations",
            },
            {
                "id": "wait",
                "command": f"pfi transaction-recovery {transaction_id}",
                "mutates_filesystem": False,
                "writes_ledger": False,
                "description": "inspect partial transaction state and recovery choices",
            },
        ]
    envelope = {
        "schema_version": TASK_SCHEMA_VERSION,
        "summary_type": "task-verify",
        "case_id": case_id,
        "transaction_id": transaction_id,
        "state": str(transaction["state"]),
        "deep": bool(deep),
        "ok": ok,
        "journal_complete": journal_complete,
        "checked_operations": checked,
        "mismatch_count": len(mismatches),
        "mismatches": mismatches[:WARNING_LIMIT],
        "next_actions": next_actions,
    }
    return _fit(envelope, max_bytes, sample_fields=("mismatches", "next_actions"))


# --------------------------------------------------------------------------
# undo
# --------------------------------------------------------------------------


def undo_task(
    ledger: Ledger,
    case_id: str,
    *,
    transaction_id: str | None = None,
    approve: bool = False,
    actor: str = "owner",
    max_bytes: int = DEFAULT_TASK_MAX_BYTES,
) -> dict[str, Any]:
    """Reverse the latest (or named) case transaction through the journal."""
    if not approve:
        raise PFIError(
            "PFI_APPROVAL_REQUIRED",
            message="undo requires --approve to mirror the explicit owner act",
            recovery=f"pfi undo --case {case_id} --approve",
        )
    _require_open(ledger, case_id)
    target = transaction_id or _latest_case_target(ledger, case_id, "transaction")
    if target is None:
        raise PFIError(
            "PFI_STATE_MISMATCH",
            message="case has no transaction; run pfi apply first",
        )
    try:
        result = undo_transaction(ledger, target, target, actor=actor)
    except ValueError as exc:
        raise PFIError("PFI_STATE_MISMATCH", message=str(exc)) from exc
    restored_ok = result["state"] == "undone" and not result["errors"]
    envelope = {
        "schema_version": TASK_SCHEMA_VERSION,
        "summary_type": "task-undo",
        "case_id": case_id,
        "transaction_id": target,
        "state": result["state"],
        "restored_operations": result["restored"],
        "ok": restored_ok,
        "errors": result["errors"][:WARNING_LIMIT],
        "next_actions": (
            [_action("find", case_id, suffix=" --duplicates")]
            if restored_ok
            else [{
                "id": "wait",
                "command": f"pfi transaction-recovery {target}",
                "mutates_filesystem": False,
                "writes_ledger": False,
                "description": "inspect the undo errors before retrying",
            }]
        ),
    }
    return _fit(envelope, max_bytes, sample_fields=("errors", "next_actions"))


# --------------------------------------------------------------------------
# resume / enrich
# --------------------------------------------------------------------------


def resume_task(
    ledger: Ledger,
    case_id: str,
    *,
    actor: str = "owner",
    max_bytes: int = DEFAULT_TASK_MAX_BYTES,
) -> dict[str, Any]:
    """Append a resumed event and return the full agent continuation context."""
    try:
        resume_case(ledger, case_id, actor=actor, max_bytes=max_bytes)
    except ValueError as exc:
        message = str(exc)
        if "unknown case_id" in message:
            raise PFIError(
                "PFI_CASE_NOT_FOUND", message="no case exists with the given case_id"
            ) from exc
        raise PFIError("PFI_CASE_TERMINAL", message=message) from exc
    return case_context(ledger, case_id, max_bytes=max_bytes)


def enrich_task(ledger: Ledger, case_id: str, **_unused: Any) -> dict[str, Any]:
    """Honest stub: enrichment orchestration is not part of this build."""
    raise PFIError(
        "PFI_UNSUPPORTED_OPERATION",
        message=(
            "enrich orchestration is not implemented in this build; use the "
            "evidence job commands (pfi job-create, pfi job-run) directly"
        ),
    )
