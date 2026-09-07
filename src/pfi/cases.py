"""Durable thin Case v1 envelope and bounded pre-registration root preview.

A case persists the owner's objective, operating mode, constraints, proposed
and admitted roots, append-only events, and typed links to existing durable
objects.  It references runs, jobs, selections, clusters, proposals, and
transactions without duplicating them and without granting any filesystem,
approval, or capability authority.
"""

from __future__ import annotations

import json
import os
import stat as stat_module
import uuid
from pathlib import Path
from typing import Any

from .contracts import validate_contract
from .db import Ledger
from .summaries import _bounded, _decode_cursor
from .util import canonical_json, normalized_path, stable_hash, utc_now


CASE_SCHEMA_VERSION = 1
CASE_STATUSES = ("open", "waiting-for-review", "ready", "completed", "abandoned")
STATUS_TRANSITIONS: dict[str, set[str]] = {
    "open": {"waiting-for-review", "ready", "completed", "abandoned"},
    "waiting-for-review": {"open", "ready", "completed", "abandoned"},
    "ready": {"waiting-for-review", "completed", "abandoned"},
    "completed": set(),
    "abandoned": set(),
}
LINK_TARGET_TABLES = {
    "root": "roots",
    "pipeline-run": "pipeline_runs",
    "job": "jobs",
    "selection": "selections",
    "cluster-run": "cluster_runs",
    "proposal": "proposals",
    "transaction": "transactions",
}
LINK_TARGET_COLUMNS = {
    "root": "root_id",
    "pipeline-run": "run_id",
    "job": "job_id",
    "selection": "selection_id",
    "cluster-run": "cluster_run_id",
    "proposal": "proposal_id",
    "transaction": "transaction_id",
}
STOP_BEFORE_ORDER = {"selection": 0, "proposal": 1, "approval": 2, "mutation": 3}

PREVIEW_DEFAULT_MAX_ENTRIES = 20_000
PREVIEW_HARD_MAX_ENTRIES = 100_000
PREVIEW_DEFAULT_MAX_DEPTH = 32
PREVIEW_HARD_MAX_DEPTH = 64
PREVIEW_FACET_LIMIT = 12
PREVIEW_SAMPLE_LIMIT = 10
PREVIEW_JSON_MAX_BYTES = 65_536

_PACKAGE_SUFFIXES = (
    ".app", ".bundle", ".framework", ".kext", ".workflow", ".action",
    ".photoslibrary", ".aplibrary", ".pkg", ".dsym",
)
_SIDECAR_EXTENSIONS = {
    ".xmp", ".thm", ".aae", ".lrv", ".srt", ".vtt", ".sub", ".sbv",
    ".itt", ".ctg",
}
_STOP_BEFORE_ERROR = (
    "RunSpec stop_before {runspec} is less restrictive than its case "
    "constraint stop_before {case}"
)


def _load_json(source: str | Path | dict[str, Any]) -> dict[str, Any]:
    if isinstance(source, dict):
        return source
    return json.loads(Path(source).expanduser().read_text(encoding="utf-8"))


def _placeholder_state(path: Path, file_stat: os.stat_result) -> bool:
    offline_flag = getattr(stat_module, "UF_OFFLINE", 0)
    if offline_flag and getattr(file_stat, "st_flags", 0) & offline_flag:
        return True
    return path.suffix.casefold() == ".icloud"


def preview_root(
    path: str | Path,
    *,
    max_entries: int = PREVIEW_DEFAULT_MAX_ENTRIES,
    max_depth: int = PREVIEW_DEFAULT_MAX_DEPTH,
    include_hidden: bool = False,
) -> dict[str, Any]:
    """Observe a directory tree without registering, indexing, or mutating it.

    The preview counts files and bytes, facets by extension, depth and
    fan-out, inaccessible entries, placeholder material, likely packages, and
    sidecars.  It never reads file content, so it cannot hydrate offline
    material, and it performs no ledger writes.
    """
    root = Path(path).expanduser().resolve(strict=True)
    if not root.is_dir():
        raise ValueError(f"preview root is not a directory: {root}")
    max_entries = int(max_entries)
    max_depth = int(max_depth)
    if not 1 <= max_entries <= PREVIEW_HARD_MAX_ENTRIES:
        raise ValueError(
            f"max_entries must be between 1 and {PREVIEW_HARD_MAX_ENTRIES}"
        )
    if not 1 <= max_depth <= PREVIEW_HARD_MAX_DEPTH:
        raise ValueError(f"max_depth must be between 1 and {PREVIEW_HARD_MAX_DEPTH}")

    entry_count = 0
    file_count = 0
    total_bytes = 0
    extension_facets: dict[str, int] = {}
    symlink_count = 0
    placeholder_count = 0
    sidecar_count = 0
    sidecar_facets: dict[str, int] = {}
    directory_count = 0
    max_observed_depth = 0
    max_fanout = 0
    max_fanout_path = ""
    inaccessible: list[dict[str, str]] = []
    inaccessible_count = 0
    packages: list[str] = []
    truncated = False

    def record_inaccessible(relative: str, error: BaseException | str) -> None:
        nonlocal inaccessible_count
        inaccessible_count += 1
        if len(inaccessible) < PREVIEW_SAMPLE_LIMIT:
            inaccessible.append({"relative_path": relative, "error": str(error)})

    def walk_error(error: OSError) -> None:
        location = getattr(error, "filename", None) or str(root)
        try:
            relative = str(Path(location).relative_to(root))
        except ValueError:
            relative = "."
        record_inaccessible(relative, error)

    for directory, dirnames, filenames in os.walk(
        root, followlinks=False, onerror=walk_error
    ):
        depth = len(Path(directory).relative_to(root).parts)
        max_observed_depth = max(max_observed_depth, depth)
        if not include_hidden:
            dirnames[:] = sorted(name for name in dirnames if not name.startswith("."))
            filenames = [name for name in filenames if not name.startswith(".")]
        else:
            dirnames[:] = sorted(dirnames)
        fanout = len(dirnames) + len(filenames)
        if fanout > max_fanout:
            max_fanout = fanout
            max_fanout_path = str(Path(directory).relative_to(root)) or "."
        traversable_dirs: list[str] = []
        for name in dirnames:
            if entry_count >= max_entries:
                truncated = True
                break
            entry_count += 1
            directory_count += 1
            absolute = Path(directory) / name
            try:
                directory_stat = absolute.stat(follow_symlinks=False)
            except OSError as exc:
                record_inaccessible(str(absolute.relative_to(root)), exc)
                continue
            if stat_module.S_ISLNK(directory_stat.st_mode):
                symlink_count += 1
                continue
            traversable_dirs.append(name)
            if name.casefold().endswith(_PACKAGE_SUFFIXES):
                relative = str((Path(directory) / name).relative_to(root))
                if len(packages) < PREVIEW_SAMPLE_LIMIT:
                    packages.append(relative)
        dirnames[:] = traversable_dirs
        if truncated:
            dirnames[:] = []
            break
        for name in filenames:
            if entry_count >= max_entries:
                truncated = True
                break
            entry_count += 1
            absolute = Path(directory) / name
            relative = str(absolute.relative_to(root))
            try:
                file_stat = absolute.stat(follow_symlinks=False)
                if stat_module.S_ISLNK(file_stat.st_mode):
                    symlink_count += 1
                    continue
                if not stat_module.S_ISREG(file_stat.st_mode):
                    continue
                byte_size = int(file_stat.st_size)
                if _placeholder_state(absolute, file_stat):
                    placeholder_count += 1
            except OSError as exc:
                record_inaccessible(relative, exc)
                continue
            extension = absolute.suffix.lower()
            extension_facets[extension or "[none]"] = (
                extension_facets.get(extension or "[none]", 0) + 1
            )
            if extension in _SIDECAR_EXTENSIONS:
                sidecar_count += 1
                sidecar_facets[extension] = sidecar_facets.get(extension, 0) + 1
            file_count += 1
            total_bytes += byte_size
        if truncated:
            break
        if depth >= max_depth and dirnames:
            if len(inaccessible) < PREVIEW_SAMPLE_LIMIT:
                inaccessible.append({
                    "relative_path": str(Path(directory).relative_to(root)) or ".",
                    "error": f"depth limit {max_depth} reached; subtree not traversed",
                })
            inaccessible_count += 1
            dirnames[:] = []

    preview = {
        "schema_version": 1,
        "summary_type": "case-root-preview",
        "root": str(root),
        "observation": "preview is an observation, not catalog truth",
        "entry_count": entry_count,
        "file_count": file_count,
        "total_bytes": total_bytes,
        "truncated": truncated,
        "entry_limit": max_entries,
        "extension_facets": sorted(
            ({"extension": key, "count": value} for key, value in extension_facets.items()),
            key=lambda facet: (-facet["count"], facet["extension"]),
        )[:PREVIEW_FACET_LIMIT],
        "extension_facet_count": len(extension_facets),
        "directory_count": directory_count,
        "max_depth": max_observed_depth,
        "depth_limit": max_depth,
        "max_fanout": max_fanout,
        "max_fanout_path": max_fanout_path,
        "symlink_count": symlink_count,
        "placeholder_count": placeholder_count,
        "inaccessible_count": inaccessible_count,
        "inaccessible": inaccessible,
        "likely_packages": packages,
        "sidecar_count": sidecar_count,
        "sidecar_facets": {key: sidecar_facets[key] for key in sorted(sidecar_facets)},
    }
    encoded = canonical_json(preview).encode("utf-8")
    if len(encoded) > PREVIEW_JSON_MAX_BYTES:
        raise ValueError(
            f"root preview is {len(encoded)} bytes, above the {PREVIEW_JSON_MAX_BYTES}-byte storage limit"
        )
    return preview


def _case_row(ledger: Ledger, case_id: str) -> dict[str, Any]:
    row = ledger.connection.execute(
        "SELECT * FROM cases WHERE case_id=?", (case_id,)
    ).fetchone()
    if row is None:
        raise ValueError(f"unknown case_id: {case_id}")
    return dict(row)


def _event(
    connection: Any, case_id: str, event_type: str, actor: str, payload: dict[str, Any]
) -> None:
    connection.execute(
        """
        INSERT INTO case_events(case_event_id, case_id, event_type, actor, payload_json, created_at)
        VALUES(?, ?, ?, ?, ?, ?)
        """,
        (str(uuid.uuid4()), case_id, event_type, actor, canonical_json(payload), utc_now()),
    )


def create_case(
    ledger: Ledger, source: str | Path | dict[str, Any]
) -> dict[str, Any]:
    """Create a thin durable case envelope with proposed roots and previews."""
    spec = validate_contract("case-spec", _load_json(source))
    if spec.get("schema_version") != CASE_SCHEMA_VERSION:
        raise ValueError(f"CaseSpec schema_version must be {CASE_SCHEMA_VERSION}")
    objective = str(spec["objective"])
    operating_mode = spec["operating_mode"]
    constraints = dict(spec.get("constraints", {}))
    actor = str(spec.get("actor", "owner"))
    roots = list(spec.get("roots", []))
    max_roots = int(constraints.get("max_roots", 16))
    if len(roots) > max_roots:
        raise ValueError(
            f"case proposes {len(roots)} roots, above its constraint max_roots {max_roots}"
        )
    resolved_roots: list[Path] = []
    for value in roots:
        candidate = Path(value).expanduser()
        try:
            resolved = candidate.resolve(strict=True)
        except OSError as exc:
            raise ValueError(f"case root is not accessible: {candidate}") from exc
        if not resolved.is_dir():
            raise ValueError(f"case root is not a directory: {resolved}")
        if resolved in resolved_roots:
            raise ValueError(f"case root proposed twice: {resolved}")
        resolved_roots.append(resolved)
    previews = [
        preview_root(resolved, max_entries=PREVIEW_DEFAULT_MAX_ENTRIES, max_depth=PREVIEW_DEFAULT_MAX_DEPTH)
        for resolved in resolved_roots
    ]
    case_id = str(uuid.uuid4())
    now = utc_now()
    with ledger.transaction() as connection:
        connection.execute(
            """
            INSERT INTO cases(case_id, schema_version, objective, operating_mode,
                              constraints_json, status, created_at, updated_at)
            VALUES(?, ?, ?, ?, ?, 'open', ?, ?)
            """,
            (case_id, CASE_SCHEMA_VERSION, objective, operating_mode,
             canonical_json(constraints), now, now),
        )
        _event(connection, case_id, "created", actor, {
            "objective": objective,
            "operating_mode": operating_mode,
            "constraints": constraints,
            "proposed_root_count": len(resolved_roots),
        })
        for resolved, preview in zip(resolved_roots, previews):
            case_root_id = str(uuid.uuid4())
            connection.execute(
                """
                INSERT INTO case_roots(case_root_id, case_id, path, root_id, preview_json, created_at)
                VALUES(?, ?, ?, NULL, ?, ?)
                """,
                (case_root_id, case_id, str(resolved), canonical_json(preview), now),
            )
            _event(connection, case_id, "root-proposed", actor, {
                "path": str(resolved),
                "file_count": preview["file_count"],
                "total_bytes": preview["total_bytes"],
                "truncated": preview["truncated"],
                "inaccessible_count": preview["inaccessible_count"],
            })
    return {
        "case_id": case_id,
        "status": "open",
        "objective": objective,
        "operating_mode": operating_mode,
        "constraints": constraints,
        "proposed_roots": [
            {
                "path": preview["root"],
                "file_count": preview["file_count"],
                "total_bytes": preview["total_bytes"],
                "truncated": preview["truncated"],
                "inaccessible_count": preview["inaccessible_count"],
                "placeholder_count": preview["placeholder_count"],
            }
            for preview in previews
        ],
    }


def _link_counts(ledger: Ledger, case_id: str) -> dict[str, int]:
    return {
        str(row["link_type"]): row["count"]
        for row in ledger.connection.execute(
            "SELECT link_type, COUNT(*) AS count FROM case_links WHERE case_id=? GROUP BY link_type",
            (case_id,),
        )
    }


def _case_roots(ledger: Ledger, case_id: str) -> list[dict[str, Any]]:
    rows = []
    for raw in ledger.connection.execute(
        "SELECT * FROM case_roots WHERE case_id=? ORDER BY path", (case_id,)
    ).fetchall():
        row = dict(raw)
        preview = json.loads(row.pop("preview_json"))
        rows.append({
            "case_root_id": row["case_root_id"],
            "path": row["path"],
            "root_id": row["root_id"],
            "state": "admitted" if row["root_id"] else "proposed",
            "file_count": preview["file_count"],
            "total_bytes": preview["total_bytes"],
            "truncated": preview["truncated"],
            "inaccessible_count": preview["inaccessible_count"],
            "placeholder_count": preview["placeholder_count"],
        })
    return rows


def _event_page(
    ledger: Ledger, case_id: str, *, cursor: str | None, limit: int,
    max_bytes: int, base: dict[str, Any],
) -> dict[str, Any]:
    try:
        after = int(_decode_cursor(cursor) or 0)
    except ValueError as exc:
        raise ValueError("invalid summary cursor") from exc
    limit = max(1, min(limit, 200))
    rows = ledger.connection.execute(
        """
        SELECT rowid, event_type, actor, payload_json, created_at
        FROM case_events WHERE case_id=? AND rowid>? ORDER BY rowid LIMIT ?
        """,
        (case_id, after, limit + 1),
    ).fetchall()
    items = [
        {
            "cursor_key": str(row["rowid"]),
            "event_type": row["event_type"],
            "actor": row["actor"],
            "payload": json.loads(row["payload_json"]),
            "created_at": row["created_at"],
        }
        for row in rows[:limit]
    ]
    return _bounded(
        base, items, more=len(rows) > limit,
        last_key=items[-1]["cursor_key"] if items else None, max_bytes=max_bytes,
    )


def case_summary(
    ledger: Ledger, case_id: str, *, cursor: str | None = None,
    limit: int = 25, max_bytes: int = 131_072,
) -> dict[str, Any]:
    """Compact bounded default view of one case."""
    case = _case_row(ledger, case_id)
    return _event_page(
        ledger, case_id, cursor=cursor, limit=limit, max_bytes=max_bytes,
        base={
            "schema_version": 1,
            "summary_type": "case",
            "case_id": case_id,
            "status": case["status"],
            "objective": case["objective"],
            "operating_mode": case["operating_mode"],
            "constraints": json.loads(case["constraints_json"]),
            "created_at": case["created_at"],
            "updated_at": case["updated_at"],
            "roots": _case_roots(ledger, case_id),
            "link_counts": _link_counts(ledger, case_id),
        },
    )


def case_details(
    ledger: Ledger, case_id: str, *, cursor: str | None = None,
    limit: int = 50, max_bytes: int = 131_072,
) -> dict[str, Any]:
    """Case envelope with its full append-only event history page."""
    case = _case_row(ledger, case_id)
    link_rows = ledger.connection.execute(
        "SELECT * FROM case_links WHERE case_id=? ORDER BY created_at, case_link_id LIMIT 501",
        (case_id,),
    ).fetchall()
    links = [
        {
            "link_type": row["link_type"],
            "target_id": row["target_id"],
            "actor": row["actor"],
            "note": row["note"],
            "created_at": row["created_at"],
        }
        for row in link_rows[:500]
    ]
    base = {
        "schema_version": 1,
        "summary_type": "case-details",
        "case_id": case_id,
        "status": case["status"],
        "objective": case["objective"],
        "operating_mode": case["operating_mode"],
        "constraints": json.loads(case["constraints_json"]),
        "created_at": case["created_at"],
        "updated_at": case["updated_at"],
        "roots": _case_roots(ledger, case_id),
        "link_counts": _link_counts(ledger, case_id),
        "links_truncated": len(link_rows) > 500,
        "links": links,
    }
    # Links live in the envelope while events use the shared cursor. Trim the
    # link sample first so the event pager can always honor its byte ceiling.
    while links:
        probe = {
            **base, "items": [], "truncated": True, "next_cursor": None,
            "row_count": 0, "byte_count": 0,
        }
        if len(canonical_json(probe).encode("utf-8")) <= max_bytes:
            break
        links.pop()
        base["links_truncated"] = True
    return _event_page(
        ledger, case_id, cursor=cursor, limit=limit, max_bytes=max_bytes, base=base,
    )


def link_case_object(
    ledger: Ledger, case_id: str, *, link_type: str, target_id: str,
    actor: str = "owner", note: str | None = None,
) -> dict[str, Any]:
    """Append one typed link to an existing durable object."""
    case = _case_row(ledger, case_id)
    if case["status"] in ("completed", "abandoned"):
        raise ValueError(f"case {case_id} is {case['status']}; it cannot accept new links")
    if not 1 <= len(actor) <= 200:
        raise ValueError("case link actor must be between 1 and 200 characters")
    if note is not None and len(note) > 2000:
        raise ValueError("case link note must not exceed 2000 characters")
    if link_type not in LINK_TARGET_TABLES:
        choices = ", ".join(sorted(LINK_TARGET_TABLES))
        raise ValueError(f"case link_type must be one of: {choices}")
    table = LINK_TARGET_TABLES[link_type]
    target = ledger.connection.execute(
        f"SELECT * FROM {table} WHERE {LINK_TARGET_COLUMNS[link_type]}=?", (target_id,)
    ).fetchone()
    if target is None:
        raise ValueError(f"unknown {link_type} target: {target_id}")
    if link_type == "root":
        proposed = ledger.connection.execute(
            "SELECT 1 FROM case_roots WHERE case_id=? AND path=?",
            (case_id, target["path"]),
        ).fetchone()
        if proposed is None:
            raise ValueError(
                f"root {target_id} is outside the paths proposed by case {case_id}"
            )
    existing = ledger.connection.execute(
        "SELECT * FROM case_links WHERE case_id=? AND link_type=? AND target_id=?",
        (case_id, link_type, target_id),
    ).fetchone()
    if existing is not None:
        return {
            "case_id": case_id, "link_type": link_type, "target_id": target_id,
            "reused": True,
        }
    now = utc_now()
    with ledger.transaction() as connection:
        connection.execute(
            """
            INSERT INTO case_links(case_link_id, case_id, link_type, target_id, actor, note, created_at)
            VALUES(?, ?, ?, ?, ?, ?, ?)
            """,
            (str(uuid.uuid4()), case_id, link_type, target_id, actor, note, now),
        )
        if link_type == "root":
            admitted = connection.execute(
                """
                UPDATE case_roots SET root_id=?
                WHERE case_id=? AND path=? AND root_id IS NULL
                """,
                (target_id, case_id, target["path"]),
            ).rowcount
            if admitted:
                _event(connection, case_id, "root-admitted", actor, {
                    "path": target["path"], "root_id": target_id,
                })
        _event(connection, case_id, "linked", actor, {
            "link_type": link_type, "target_id": target_id,
            "status": case["status"],
        })
    return {
        "case_id": case_id, "link_type": link_type, "target_id": target_id,
        "reused": False,
    }


def set_case_status(
    ledger: Ledger, case_id: str, status: str, *, actor: str = "owner",
    reason: str | None = None,
) -> dict[str, Any]:
    """Transition case status with an append-only event; no authority granted."""
    if status not in CASE_STATUSES:
        choices = ", ".join(CASE_STATUSES)
        raise ValueError(f"case status must be one of: {choices}")
    case = _case_row(ledger, case_id)
    if status == case["status"]:
        raise ValueError(f"case is already {status}")
    allowed = STATUS_TRANSITIONS[case["status"]]
    if status not in allowed:
        raise ValueError(
            f"case status {case['status']} cannot transition to {status}"
        )
    now = utc_now()
    with ledger.transaction() as connection:
        connection.execute(
            "UPDATE cases SET status=?, updated_at=? WHERE case_id=?",
            (status, now, case_id),
        )
        _event(connection, case_id, "status-changed", actor, {
            "from": case["status"], "to": status, "reason": reason,
        })
    return {"case_id": case_id, "status": status, "previous_status": case["status"]}


def resume_case(
    ledger: Ledger, case_id: str, *, actor: str = "owner",
    set_status: str | None = None, max_bytes: int = 131_072,
) -> dict[str, Any]:
    """Return everything needed to continue one case from its handle alone."""
    if not 4096 <= max_bytes <= 1_048_576:
        raise ValueError("max_bytes must be between 4096 and 1048576")
    if not 1 <= len(actor) <= 200:
        raise ValueError("case resume actor must be between 1 and 200 characters")
    case = _case_row(ledger, case_id)
    if set_status:
        set_case_status(ledger, case_id, set_status, actor=actor)
        case = _case_row(ledger, case_id)
    elif case["status"] in ("completed", "abandoned"):
        raise ValueError(
            f"case is {case['status']}; reopen it explicitly rather than resuming"
        )
    with ledger.transaction() as connection:
        _event(connection, case_id, "resumed", actor, {"status": case["status"]})
    links: dict[str, list[str]] = {}
    link_rows = ledger.connection.execute(
        "SELECT link_type, target_id FROM case_links WHERE case_id=? "
        "ORDER BY created_at, case_link_id LIMIT 101",
        (case_id,),
    ).fetchall()
    for row in link_rows[:100]:
        links.setdefault(str(row["link_type"]), []).append(str(row["target_id"]))
    recent_rows = ledger.connection.execute(
        """
        SELECT rowid, event_type, actor, payload_json, created_at
        FROM case_events WHERE case_id=? ORDER BY rowid DESC LIMIT 5
        """,
        (case_id,),
    ).fetchall()
    recent_events = [
        {
            "cursor_key": str(row["rowid"]),
            "event_type": row["event_type"],
            "actor": row["actor"],
            "payload": json.loads(row["payload_json"]),
            "created_at": row["created_at"],
        }
        for row in reversed(recent_rows)
    ]
    output = {
        "schema_version": 1,
        "summary_type": "case-resume",
        "case_id": case_id,
        "status": case["status"],
        "objective": case["objective"],
        "operating_mode": case["operating_mode"],
        "constraints": json.loads(case["constraints_json"]),
        "roots": _case_roots(ledger, case_id),
        "links": links,
        "links_truncated": len(link_rows) > 100,
        "recent_events": recent_events,
        "truncated": len(link_rows) > 100,
        "byte_count": 0,
        "note": "case state is connective only; it cannot approve a proposal, mint a capability, or mutate files",
    }
    while len(canonical_json(output).encode("utf-8")) > max_bytes:
        populated_types = [key for key, values in links.items() if values]
        if populated_types:
            links[populated_types[-1]].pop()
            if not links[populated_types[-1]]:
                del links[populated_types[-1]]
            output["links_truncated"] = True
            output["truncated"] = True
            continue
        if recent_events:
            recent_events.pop(0)
            output["truncated"] = True
            continue
        raise ValueError(
            f"case resume envelope exceeds max_bytes {max_bytes} without optional rows"
        )
    for _ in range(3):
        output["byte_count"] = len(canonical_json(output).encode("utf-8"))
    if output["byte_count"] > max_bytes:
        raise ValueError(f"case resume envelope exceeds max_bytes {max_bytes}")
    return output


def verify_case_for_run_spec(ledger: Ledger, case_id: str, spec: dict[str, Any]) -> dict[str, Any]:
    """Refuse a RunSpec whose scope is broader than its declared case."""
    case = _case_row(ledger, case_id)
    if case["status"] in ("completed", "abandoned"):
        raise ValueError(f"case {case_id} is {case['status']}; attach work to an open case")
    constraints = json.loads(case["constraints_json"])
    case_stop = constraints.get("stop_before")
    runspec_stop = spec.get("stop_before")
    if case_stop and runspec_stop and (
        STOP_BEFORE_ORDER[runspec_stop] > STOP_BEFORE_ORDER[case_stop]
    ):
        raise ValueError(
            _STOP_BEFORE_ERROR.format(runspec=runspec_stop, case=case_stop)
        )
    max_roots = constraints.get("max_roots")
    if max_roots is not None and len(spec.get("roots", [])) > int(max_roots):
        raise ValueError(
            f"RunSpec names {len(spec['roots'])} roots, above case constraint max_roots {max_roots}"
        )
    case_paths = {
        str(row["path"])
        for row in ledger.connection.execute(
            "SELECT path FROM case_roots WHERE case_id=?", (case_id,)
        ).fetchall()
    }
    run_paths: list[str] = []
    for value in spec.get("roots", []):
        registered = ledger.connection.execute(
            "SELECT path FROM roots WHERE root_id=?", (value,)
        ).fetchone()
        run_paths.append(
            str(registered["path"]) if registered is not None else str(normalized_path(value))
        )
    outside = sorted(set(run_paths) - case_paths)
    if outside:
        raise ValueError(
            "RunSpec roots are outside the case's proposed scope: " + ", ".join(outside)
        )
    run_limits = spec.get("limits", {})
    for key in ("max_files", "max_input_bytes"):
        case_limit = constraints.get(key)
        if case_limit is None:
            continue
        run_limit = run_limits.get(key)
        if run_limit is None:
            raise ValueError(
                f"RunSpec must declare {key} no greater than case constraint {case_limit}"
            )
        if int(run_limit) > int(case_limit):
            raise ValueError(
                f"RunSpec {key} {run_limit} exceeds case constraint {case_limit}"
            )
    return case


def attach_run_to_case(
    ledger: Ledger, case_id: str, run_id: str, *, actor: str = "pfi-runspec",
) -> dict[str, Any]:
    """Record a pipeline-run link and event for one attached RunSpec run."""
    return link_case_object(
        ledger, case_id, link_type="pipeline-run", target_id=run_id, actor=actor,
        note="runspec-run",
    )
