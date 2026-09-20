from __future__ import annotations

import fnmatch
import json
import os
import shlex
import uuid
from pathlib import Path
from typing import Any

from .db import Ledger
from .plans import (
    _JPEG_EXTENSIONS,
    _LIVE_PHOTO_IMAGE,
    _LIVE_PHOTO_VIDEO,
    _RAW_EXTENSIONS,
    _SIDECAR_EXTENSIONS,
    create_proposal,
    ensure_absolute_destination,
)
from .contracts import validate_contract
from .search import create_selection, resolve_root_id, selection_details
from .util import canonical_json, ensure_relative_destination, fts_expression, stable_hash, utc_now


QUERY_SCHEMA_VERSION = 1
ORGANIZATION_SCHEMA_VERSION = 1
DESTINATION_MODES = {"flat", "preserve"}
COLLISION_POLICIES = {"error", "suffix"}
PREDICATE_OPS = {
    "extension_in", "mime_prefix", "path_glob", "lexical", "size_between",
    "modified_between", "evidence", "relationship",
}


def _load_json(source: str | Path | dict[str, Any]) -> dict[str, Any]:
    if isinstance(source, dict):
        return source
    return json.loads(Path(source).expanduser().read_text(encoding="utf-8"))


def validate_query_spec(spec: dict[str, Any]) -> dict[str, Any]:
    validate_contract("query-spec", spec)
    if spec.get("schema_version") != QUERY_SCHEMA_VERSION:
        raise ValueError(f"QuerySpec schema_version must be {QUERY_SCHEMA_VERSION}")
    include = spec.get("include", [])
    exclude = spec.get("exclude", [])
    if not isinstance(include, list) or not isinstance(exclude, list):
        raise ValueError("include and exclude must be predicate lists")
    if spec.get("include_mode", "all") not in {"all", "any"}:
        raise ValueError("include_mode must be all or any")
    for predicate in [*include, *exclude]:
        if not isinstance(predicate, dict) or predicate.get("op") not in PREDICATE_OPS:
            raise ValueError(f"unsupported predicate: {predicate}")
    limit = int(spec.get("limit", 10000))
    if limit < 1 or limit > 100000:
        raise ValueError("limit must be between 1 and 100000")
    normalized = dict(spec)
    normalized["include"] = include
    normalized["exclude"] = exclude
    normalized["include_mode"] = spec.get("include_mode", "all")
    normalized["limit"] = limit
    return normalized


def _parse_size(val: str) -> int:
    val = val.strip().upper()
    units = {
        "B": 1,
        "K": 1024,
        "KB": 1024,
        "M": 1024 * 1024,
        "MB": 1024 * 1024,
        "G": 1024 * 1024 * 1024,
        "GB": 1024 * 1024 * 1024,
        "T": 1024 * 1024 * 1024 * 1024,
        "TB": 1024 * 1024 * 1024 * 1024,
    }
    for unit, multiplier in sorted(units.items(), key=lambda x: len(x[0]), reverse=True):
        if val.endswith(unit):
            num_str = val[:-len(unit)].strip()
            return int(float(num_str) * multiplier)
    return int(val)


def parse_query_dsl(
    expression: str,
    *,
    root: str | None = None,
    limit: int = 10000,
) -> dict[str, Any]:
    include: list[dict[str, Any]] = []
    exclude: list[dict[str, Any]] = []
    lexical_tokens: list[str] = []

    tokens = shlex.split(expression)
    for token in tokens:
        if ":" not in token or token.startswith(":"):
            lexical_tokens.append(token)
            continue
        key, val = token.split(":", 1)
        key = key.lower()
        if key == "ext":
            exts = [e.strip().lstrip(".") for e in val.split(",") if e.strip()]
            include.append({"op": "extension_in", "values": exts})
        elif key == "size":
            if val.startswith(">="):
                include.append({"op": "size_between", "minimum": _parse_size(val[2:])})
            elif val.startswith(">"):
                include.append({"op": "size_between", "minimum": _parse_size(val[1:])})
            elif val.startswith("<="):
                include.append({"op": "size_between", "maximum": _parse_size(val[2:])})
            elif val.startswith("<"):
                include.append({"op": "size_between", "maximum": _parse_size(val[1:])})
            elif ".." in val:
                low, high = val.split("..", 1)
                pred: dict[str, Any] = {"op": "size_between"}
                if low:
                    pred["minimum"] = _parse_size(low)
                if high:
                    pred["maximum"] = _parse_size(high)
                include.append(pred)
            else:
                sz = _parse_size(val)
                include.append({"op": "size_between", "minimum": sz, "maximum": sz})
        elif key == "path":
            include.append({"op": "path_glob", "pattern": val})
        elif key == "evidence":
            include.append({"op": "evidence", "kind": val})
        elif key == "duplicate":
            if val.lower() in ("yes", "true", "1"):
                include.append({"op": "relationship", "relation_type": "exact_duplicate"})
            elif val.lower() in ("no", "false", "0"):
                exclude.append({"op": "relationship", "relation_type": "exact_duplicate"})
        elif key == "root":
            root = val
        elif key == "limit":
            limit = int(val)
        else:
            lexical_tokens.append(token)

    if lexical_tokens:
        include.append({"op": "lexical", "query": " ".join(lexical_tokens)})

    spec: dict[str, Any] = {
        "schema_version": 1,
        "include_mode": "all",
        "include": include,
        "exclude": exclude,
        "limit": limit,
    }
    if root is not None:
        spec["root"] = root
    return validate_query_spec(spec)


def _lexical_ids(ledger: Ledger, query: str, root_id: str | None) -> set[str]:
    expression = fts_expression(query)
    if not expression:
        return set()
    params: list[Any] = [expression]
    sql = """
        SELECT f.file_id FROM search_fts
        JOIN files f ON f.file_id=search_fts.file_id
        WHERE search_fts MATCH ? AND f.status='active'
    """
    if root_id:
        sql += " AND f.root_id=?"
        params.append(root_id)
    return {row["file_id"] for row in ledger.connection.execute(sql, params).fetchall()}


def _evidence_matches(ledger: Ledger, file_row: Any, predicate: dict[str, Any]) -> bool:
    kind = predicate.get("kind")
    correction = ledger.connection.execute(
        "SELECT value_json FROM user_corrections WHERE file_id=? AND (kind=? OR kind LIKE ? OR kind LIKE ?) AND state='active' LIMIT 1",
        (file_row["file_id"], kind, f"%.{kind}", f"{kind}.%"),
    ).fetchone()
    if correction:
        payload = json.loads(correction["value_json"])
        confidence = 1.0
        provider = "user-correction"
    else:
        params: list[Any] = [file_row["file_id"], kind, f"%.{kind}", f"{kind}.%"]
        sql = "SELECT * FROM artifacts WHERE file_id=? AND (kind=? OR kind LIKE ? OR kind LIKE ?) AND status='completed'"
        if predicate.get("provider"):
            sql += " AND provider=?"
            params.append(predicate["provider"])
        sql += " ORDER BY created_at DESC LIMIT 1"
        artifact = ledger.connection.execute(sql, params).fetchone()
        if artifact is None:
            return False
        current_hash = file_row["content_sha256"] or stable_hash(
            {"size": file_row["byte_size"], "mtime_ns": file_row["mtime_ns"]}
        )
        if artifact["input_hash"] != current_hash:
            return False
        payload = json.loads(artifact["payload_json"])
        confidence = artifact["confidence"]
        provider = artifact["provider"]
    if predicate.get("provider") and provider != predicate["provider"]:
        return False
    minimum = predicate.get("minimum_confidence")
    if minimum is not None and (confidence is None or confidence < float(minimum)):
        return False
    for key, expected in predicate.get("payload_equals", {}).items():
        if payload.get(key) != expected:
            return False
    contains = predicate.get("payload_contains", {})
    for key, expected in contains.items():
        actual = payload.get(key, [])
        if not isinstance(actual, list) or expected not in actual:
            return False
    return True


def _predicate_matches(
    ledger: Ledger, file_row: Any, predicate: dict[str, Any], lexical_cache: dict[str, set[str]]
) -> bool:
    op = predicate["op"]
    if op == "extension_in":
        values = {value.lower() if str(value).startswith(".") else "." + str(value).lower() for value in predicate.get("values", [])}
        return file_row["extension"].lower() in values
    if op == "mime_prefix":
        return file_row["mime_type"].startswith(str(predicate.get("value", "")))
    if op == "path_glob":
        return fnmatch.fnmatch(file_row["relative_path"], str(predicate.get("pattern", "")))
    if op == "lexical":
        query = str(predicate.get("query", ""))
        if query not in lexical_cache:
            lexical_cache[query] = _lexical_ids(ledger, query, file_row["root_id"])
        return file_row["file_id"] in lexical_cache[query]
    if op == "size_between":
        minimum = int(predicate.get("minimum", 0))
        maximum = int(predicate.get("maximum", 2**63 - 1))
        return minimum <= file_row["byte_size"] <= maximum
    if op == "modified_between":
        minimum = int(predicate.get("minimum_ns", 0))
        maximum = int(predicate.get("maximum_ns", 2**63 - 1))
        return minimum <= file_row["mtime_ns"] <= maximum
    if op == "evidence":
        return _evidence_matches(ledger, file_row, predicate)
    if op == "relationship":
        rel_type = predicate.get("relation_type")
        if rel_type == "exact_duplicate":
            relation = ledger.connection.execute(
                """
                SELECT 1 FROM relationships
                WHERE (source_file_id=? OR target_file_id=?)
                  AND relation_type IN ('exact_duplicate', 'exact-content-duplicate-of')
                  AND (? IS NULL OR authority=?) AND (? IS NULL OR review_status=?)
                LIMIT 1
                """,
                (file_row["file_id"], file_row["file_id"],
                 predicate.get("authority"), predicate.get("authority"),
                 predicate.get("review_status"), predicate.get("review_status")),
            ).fetchone()
        else:
            relation = ledger.connection.execute(
                """
                SELECT 1 FROM relationships
                WHERE (source_file_id=? OR target_file_id=?) AND relation_type=?
                  AND (? IS NULL OR authority=?) AND (? IS NULL OR review_status=?)
                LIMIT 1
                """,
                (file_row["file_id"], file_row["file_id"], rel_type,
                 predicate.get("authority"), predicate.get("authority"),
                 predicate.get("review_status"), predicate.get("review_status")),
            ).fetchone()
        return relation is not None
    raise ValueError(f"unsupported predicate op: {op}")


def _matches_group(
    ledger: Ledger,
    file_row: Any,
    predicates: list[dict[str, Any]],
    mode: str,
    lexical_cache: dict[str, set[str]],
) -> bool:
    if not predicates:
        return True
    values = [_predicate_matches(ledger, file_row, item, lexical_cache) for item in predicates]
    return all(values) if mode == "all" else any(values)


def run_query_spec(ledger: Ledger, source: str | Path | dict[str, Any]) -> dict[str, Any]:
    spec = validate_query_spec(_load_json(source))
    root_id = resolve_root_id(ledger, spec.get("root"))
    params: list[Any] = []
    sql = "SELECT * FROM files WHERE status='active'"
    if root_id:
        sql += " AND root_id=?"
        params.append(root_id)
    sql += " ORDER BY relative_path, file_id"
    rows = ledger.connection.execute(sql, params).fetchall()
    lexical_cache: dict[str, set[str]] = {}
    matches = []
    for row in rows:
        included = _matches_group(ledger, row, spec["include"], spec["include_mode"], lexical_cache)
        excluded = any(_predicate_matches(ledger, row, predicate, lexical_cache) for predicate in spec["exclude"])
        if included and not excluded:
            matches.append(row)
            if len(matches) >= spec["limit"]:
                break
    if not matches:
        return {"query_spec_hash": stable_hash(spec), "count": 0, "items": [], "selection": None, "refresh": None}
    file_ids = [row["file_id"] for row in matches]
    snapshot = [
        {"file_id": row["file_id"], "relative_path": row["relative_path"], "device": row["device"],
         "inode": row["inode"], "byte_size": row["byte_size"], "mtime_ns": row["mtime_ns"]}
        for row in matches
    ]
    snapshot_hash = stable_hash(snapshot)
    query_hash = stable_hash(spec)
    existing = ledger.connection.execute(
        """
        SELECT selection_id FROM selections
        WHERE query_spec_hash=? AND snapshot_hash=? ORDER BY created_at DESC LIMIT 1
        """,
        (query_hash, snapshot_hash),
    ).fetchone()
    previous = ledger.connection.execute(
        "SELECT selection_id FROM selections WHERE query_spec_hash=? ORDER BY created_at DESC LIMIT 1",
        (query_hash,),
    ).fetchone()
    refresh = None
    if existing:
        selection = selection_details(ledger, existing["selection_id"])
    else:
        created = create_selection(ledger, file_ids=file_ids, query=spec, root_id=root_id)
        previous_id = previous["selection_id"] if previous else None
        ledger.connection.execute(
            "UPDATE selections SET query_spec_hash=?, refreshed_from_selection_id=? WHERE selection_id=?",
            (query_hash, previous_id, created["selection_id"]),
        )
        if previous_id:
            old_ids = {
                row["file_id"] for row in ledger.connection.execute(
                    "SELECT file_id FROM selection_items WHERE selection_id=?", (previous_id,)
                ).fetchall()
            }
            new_ids = set(file_ids)
            refresh = {
                "refresh_id": str(uuid.uuid4()), "previous_selection_id": previous_id,
                "new_selection_id": created["selection_id"], "added": sorted(new_ids - old_ids),
                "removed": sorted(old_ids - new_ids), "unchanged_count": len(old_ids & new_ids),
            }
            ledger.connection.execute(
                """
                INSERT INTO selection_refreshes(
                    refresh_id, previous_selection_id, new_selection_id, query_spec_hash,
                    added_json, removed_json, unchanged_count, created_at
                ) VALUES(?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (refresh["refresh_id"], previous_id, created["selection_id"], query_hash,
                 canonical_json(refresh["added"]), canonical_json(refresh["removed"]),
                 refresh["unchanged_count"], utc_now()),
            )
        ledger.connection.commit()
        selection = selection_details(ledger, created["selection_id"])
    return {
        "query_spec_hash": query_hash,
        "count": len(matches),
        "items": [{"file_id": row["file_id"], "relative_path": row["relative_path"]} for row in matches],
        "selection": selection,
        "refresh": refresh,
    }


def file_matches_query_spec(ledger: Ledger, file_row: Any, spec: dict[str, Any]) -> bool:
    """Evaluate a stored QuerySpec against one current ``files`` row.

    Reuses the exact predicate machinery of ``run_query_spec`` (include/exclude
    groups, include_mode, root scoping) without creating a selection, so a
    caller can ask whether a single current row would be eligible today.
    """
    spec = validate_query_spec(spec)
    if file_row["status"] != "active":
        return False
    root_id = resolve_root_id(ledger, spec.get("root"))
    if root_id and file_row["root_id"] != root_id:
        return False
    lexical_cache: dict[str, set[str]] = {}
    included = _matches_group(ledger, file_row, spec["include"], spec["include_mode"], lexical_cache)
    excluded = any(_predicate_matches(ledger, file_row, predicate, lexical_cache) for predicate in spec["exclude"])
    return included and not excluded


def _structure_base_path(value: Any) -> Path:
    candidate = Path(str(value))
    if candidate.is_absolute() or ".." in candidate.parts:
        raise ValueError(f"structure_base must be a root-relative directory without '..': {value}")
    normalized = Path(os.path.normpath(str(candidate)))
    if str(normalized) in {"", "."}:
        raise ValueError("structure_base must name a subdirectory; omit it to preserve from the root")
    return normalized


def validate_organization_spec(spec: dict[str, Any]) -> dict[str, Any]:
    validate_contract("organization-spec", spec)
    if spec.get("schema_version") != ORGANIZATION_SCHEMA_VERSION:
        raise ValueError(f"OrganizationSpec schema_version must be {ORGANIZATION_SCHEMA_VERSION}")
    if not isinstance(spec.get("selection_id"), str):
        raise ValueError("OrganizationSpec requires selection_id")
    rules = spec.get("rules")
    if not isinstance(rules, list) or not rules:
        raise ValueError("OrganizationSpec requires non-empty rules")
    if spec.get("ambiguity_policy", "first_match") not in {"first_match", "error"}:
        raise ValueError("ambiguity_policy must be first_match or error")
    if spec.get("unmatched_policy", "leave") not in {"leave", "error"}:
        raise ValueError("unmatched_policy must be leave or error")
    destination_mode = spec.get("destination_mode", "flat")
    if destination_mode not in DESTINATION_MODES:
        raise ValueError(f"destination_mode must be one of {sorted(DESTINATION_MODES)}")
    collision_policy = spec.get("collision_policy", "error")
    if collision_policy not in COLLISION_POLICIES:
        raise ValueError(f"collision_policy must be one of {sorted(COLLISION_POLICIES)}")
    if "structure_base" in spec and spec["structure_base"] is not None:
        if destination_mode != "preserve":
            raise ValueError("structure_base requires destination_mode preserve")
        _structure_base_path(spec["structure_base"])
    for rule in rules:
        action = rule.get("action", "move")
        if action not in {"move", "copy", "quarantine", "trash"}:
            raise ValueError("organization rule action must be move, copy, quarantine, or trash")
        if not isinstance(rule.get("when", []), list) or (action not in {"quarantine", "trash"} and not rule.get("destination_folder")):
            raise ValueError("each organization rule requires a when list and non-quarantine/non-trash rules require destination_folder")
        if action == "copy" and rule.get("destination_folder") and Path(str(rule["destination_folder"])).is_absolute():
            raise ValueError("absolute destination_folder supports move rules only; copies must stay inside the root")
        for predicate in rule.get("when", []):
            if predicate.get("op") not in PREDICATE_OPS:
                raise ValueError(f"unsupported organization predicate: {predicate}")
        naming = rule.get("naming", {"strategy": "preserve"})
        if naming.get("strategy", "preserve") not in {"preserve", "prefix", "suffix"}:
            raise ValueError("naming strategy must be preserve, prefix, or suffix")
    return spec


class CompoundFileExpander:
    @staticmethod
    def find_companions(ledger: Ledger, root_id: str, relative_path: str) -> list[dict[str, Any]]:
        path = Path(relative_path)
        parent = str(path.parent)
        stem = path.stem.lower()
        ext = path.suffix.lower()

        rows = ledger.connection.execute(
            "SELECT * FROM files WHERE root_id=? AND status='active'",
            (root_id,),
        ).fetchall()

        companions = []
        for row in rows:
            r_path = Path(row["relative_path"])
            if str(r_path.parent) != parent or r_path.name == path.name:
                continue
            if r_path.stem.lower() != stem:
                continue
            c_ext = r_path.suffix.lower()

            is_companion = False
            if ext in _SIDECAR_EXTENSIONS or c_ext in _SIDECAR_EXTENSIONS:
                is_companion = True
            elif (ext in _LIVE_PHOTO_IMAGE and c_ext in _LIVE_PHOTO_VIDEO) or (
                ext in _LIVE_PHOTO_VIDEO and c_ext in _LIVE_PHOTO_IMAGE
            ):
                is_companion = True
            elif (ext in _RAW_EXTENSIONS and c_ext in _JPEG_EXTENSIONS) or (
                ext in _JPEG_EXTENSIONS and c_ext in _RAW_EXTENSIONS
            ):
                is_companion = True

            if is_companion:
                companions.append(dict(row))
        return companions


def _destination_name(source_name: str, naming: dict[str, Any]) -> str:
    strategy = naming.get("strategy", "preserve")
    path = Path(source_name)
    if strategy == "preserve":
        return source_name
    value = str(naming.get("value", ""))
    if not value:
        raise ValueError(f"{strategy} naming requires value")
    if strategy == "prefix":
        return value + source_name
    return path.stem + value + path.suffix


def _collision_suffix(name: str, occurrence: int) -> str:
    """macOS-style deterministic rename: ``name (2).ext``, ``name (3).ext`` ..."""
    path = Path(name)
    return str(path.parent / f"{path.stem} ({occurrence}){path.suffix}")


def _compile_destination(
    rule: dict[str, Any],
    *,
    destination_mode: str,
    structure_base: Path | None,
    collision_policy: str,
    relative_path: str,
    claimed: dict[str, int],
) -> tuple[str | None, str | None, bool]:
    """Compute one deterministic operation destination from a rule.

    Returns ``(destination_relative_path, destination_absolute, suffixed)``.
    ``destination_relative_path`` is the path relative to the rule's
    destination folder; ``destination_absolute`` is set only when the rule's
    ``destination_folder`` is absolute (an outside-root move target).  Colliding
    destinations either raise (``collision_policy=error``) or receive the
    deterministic ``name (N).ext`` suffixes in compilation order; the plan hash
    binds the exact names either way.
    """
    action = rule.get("action", "move")
    if action in {"quarantine", "trash"}:
        return None, None, False
    folder_value = str(rule["destination_folder"])
    source = Path(relative_path)
    if destination_mode == "preserve":
        base = structure_base if structure_base is not None else Path(".")
        try:
            tail = source.relative_to(base)
        except ValueError as exc:
            raise ValueError(
                f"selection member is outside structure_base {base}: {relative_path}"
            ) from exc
    else:
        tail = Path(_destination_name(source.name, rule.get("naming", {"strategy": "preserve"})))

    def claim(candidate: str, resuffix) -> tuple[str, bool]:
        occurrence = claimed.get(candidate, 0)
        if not occurrence:
            claimed[candidate] = 1
            return candidate, False
        if collision_policy != "suffix":
            raise ValueError(f"multiple selected files compile to destination {candidate}")
        attempt = occurrence + 1
        while True:
            suffix_value = resuffix(attempt)
            if suffix_value not in claimed:
                claimed[suffix_value] = 1
                return suffix_value, True
            attempt += 1

    if Path(folder_value).is_absolute():
        base_dir = Path(ensure_absolute_destination(folder_value))

        def absolute_candidate(attempt: int | None) -> str:
            value = str(tail) if attempt is None else _collision_suffix(str(tail), attempt)
            return ensure_absolute_destination(str(base_dir / value))

        absolute, suffixed = claim(absolute_candidate(None), absolute_candidate)
        return str(tail), absolute, suffixed

    folder = ensure_relative_destination(folder_value + "/placeholder").rsplit("/", 1)[0]

    def relative_candidate(attempt: int | None) -> str:
        value = str(tail) if attempt is None else _collision_suffix(str(tail), attempt)
        return ensure_relative_destination(str(Path(folder) / value))

    destination, suffixed = claim(relative_candidate(None), relative_candidate)
    return destination, None, suffixed


def compile_organization_spec(
    ledger: Ledger, source: str | Path | dict[str, Any], *, persist_proposal: bool = True
) -> dict[str, Any]:
    spec = validate_organization_spec(_load_json(source))
    selection = ledger.connection.execute(
        "SELECT * FROM selections WHERE selection_id=?", (spec["selection_id"],)
    ).fetchone()
    if selection is None or selection["root_id"] is None:
        raise ValueError("organization requires a known single-root selection")
    rows = ledger.connection.execute(
        """
        SELECT f.*, si.relative_path AS snapshot_path, si.device AS snapshot_device,
               si.inode AS snapshot_inode, si.byte_size AS snapshot_size,
               si.mtime_ns AS snapshot_mtime
        FROM selection_items si JOIN files f ON f.file_id=si.file_id
        WHERE si.selection_id=? ORDER BY si.ordinal
        """,
        (spec["selection_id"],),
    ).fetchall()
    lexical_cache: dict[str, set[str]] = {}
    operations = []
    unmatched = []
    claimed: dict[str, int] = {}
    collision_count = 0
    destination_mode = spec.get("destination_mode", "flat")
    collision_policy = spec.get("collision_policy", "error")
    structure_base = (
        _structure_base_path(spec["structure_base"])
        if spec.get("structure_base") is not None else None
    )
    for row in rows:
        # A selected member that already rides along as an earlier primary's
        # companion keeps that unit's action and destination; it must not also
        # compile as its own primary (duplicate destination).
        if row["file_id"] in {op["file_id"] for op in operations}:
            continue
        matching = [
            rule for rule in spec["rules"]
            if _matches_group(ledger, row, rule.get("when", []), "all", lexical_cache)
        ]
        if not matching:
            unmatched.append(row["file_id"])
            continue
        if len(matching) > 1 and spec.get("ambiguity_policy", "first_match") == "error":
            raise ValueError(f"multiple organization rules match file {row['file_id']}")
        rule = matching[0]
        destination, destination_absolute, suffixed = _compile_destination(
            rule,
            destination_mode=destination_mode,
            structure_base=structure_base,
            collision_policy=collision_policy,
            relative_path=row["snapshot_path"],
            claimed=claimed,
        )
        collision_count += int(suffixed)
        operation = {
            "file_id": row["file_id"], "action": rule.get("action", "move"),
            "reason": str(rule.get("reason", rule.get("name", "organization rule"))),
        }
        if destination is not None:
            operation["destination_relative_path"] = destination
        if destination_absolute is not None:
            operation["destination_absolute"] = destination_absolute
        if suffixed:
            operation["collision_suffix"] = True
        operations.append(operation)

        companions = CompoundFileExpander.find_companions(ledger, selection["root_id"], row["snapshot_path"])
        for comp in companions:
            if comp["file_id"] in {op["file_id"] for op in operations}:
                continue
            comp_destination, comp_absolute, comp_suffixed = _compile_destination(
                rule,
                destination_mode=destination_mode,
                structure_base=structure_base,
                collision_policy=collision_policy,
                relative_path=comp["relative_path"],
                claimed=claimed,
            )
            collision_count += int(comp_suffixed)
            comp_op = {
                "file_id": comp["file_id"],
                "action": rule.get("action", "move"),
                "reason": f"co-movement with {row['file_id']}",
                "co_movement_parent": row["file_id"],
            }
            if comp_destination is not None:
                comp_op["destination_relative_path"] = comp_destination
            if comp_absolute is not None:
                comp_op["destination_absolute"] = comp_absolute
            if comp_suffixed:
                comp_op["collision_suffix"] = True
            operations.append(comp_op)

    if unmatched and spec.get("unmatched_policy", "leave") == "error":
        raise ValueError(f"{len(unmatched)} selected files did not match an organization rule")
    if not operations:
        raise ValueError("organization spec produced no operations")

    selected = {row["file_id"]: row for row in rows}
    added_ids = [op["file_id"] for op in operations if op["file_id"] not in selected]
    if added_ids:
        for op in operations:
            if op["file_id"] not in selected:
                f_row = ledger.connection.execute(
                    "SELECT * FROM files WHERE file_id=?", (op["file_id"],)
                ).fetchone()
                selected[op["file_id"]] = {
                    "file_id": f_row["file_id"],
                    "snapshot_path": f_row["relative_path"],
                    "snapshot_device": f_row["device"],
                    "snapshot_inode": f_row["inode"],
                    "snapshot_size": f_row["byte_size"],
                    "snapshot_mtime": f_row["mtime_ns"],
                    "content_sha256": f_row["content_sha256"],
                }
        all_op_file_ids = [op["file_id"] for op in operations]
        expanded_selection = create_selection(
            ledger,
            file_ids=all_op_file_ids,
            query={"reason": "verified co-movement expansion", "source_selection_id": spec["selection_id"]},
            root_id=selection["root_id"],
        )
        spec["selection_id"] = expanded_selection["selection_id"]
        selection = expanded_selection

    proposal_spec = {
        "selection_id": spec["selection_id"],
        "summary": spec.get("summary", f"Organize {len(operations)} files by typed rules"),
        "operations": operations,
    }
    plan_operations = []
    for operation in operations:
        row = selected[operation["file_id"]]
        action = operation["action"]
        destination = (
            f"{selection['root_id']}/{row['file_id']}/{Path(row['snapshot_path']).name}"
            if action == "quarantine"
            else (f".Trash/{selection['root_id']}/{row['file_id']}/{Path(row['snapshot_path']).name}" if action == "trash" else operation["destination_relative_path"])
        )
        op_dict = {
            "file_id": row["file_id"], "action": action,
            "source_relative_path": row["snapshot_path"],
            "destination_relative_path": destination,
            "expected": {"device": row["snapshot_device"], "inode": row["snapshot_inode"],
                         "byte_size": row["snapshot_size"], "mtime_ns": row["snapshot_mtime"],
                         "content_sha256": row["content_sha256"]},
            "reason": operation["reason"],
        }
        if "co_movement_parent" in operation:
            op_dict["co_movement_parent"] = operation["co_movement_parent"]
        if "destination_absolute" in operation:
            op_dict["destination_absolute"] = operation["destination_absolute"]
        plan_operations.append(op_dict)
    plan = {
        "schema_version": 1, "selection_id": spec["selection_id"],
        "selection_snapshot_hash": selection["snapshot_hash"], "root_id": selection["root_id"],
        "operations": sorted(plan_operations, key=lambda item: (item["source_relative_path"], item["file_id"])),
    }
    result: dict[str, Any] = {
        "selection_id": spec["selection_id"], "operation_count": len(operations),
        "unmatched_file_ids": unmatched, "operations": operations, "plan_hash": stable_hash(plan),
        "destination_mode": destination_mode,
        "collision_count": collision_count,
        "proposal": None,
    }
    if persist_proposal:
        result["proposal"] = create_proposal(ledger, proposal_spec)
        if result["proposal"]["plan_hash"] != result["plan_hash"]:
            raise RuntimeError("organization compiler plan hash mismatch")
    return result


def save_rule(ledger: Ledger, source: str | Path | dict[str, Any]) -> dict[str, Any]:
    spec = _load_json(source)
    name = str(spec["name"]).strip()
    version = str(spec.get("version", "1")).strip()
    query = validate_query_spec(spec["query_spec"])
    organization = dict(spec["organization_spec"])
    organization.setdefault("selection_id", "__runtime_selection__")
    validate_organization_spec(organization)
    organization.pop("selection_id", None)
    normalized = {"name": name, "version": version, "query_spec": query, "organization_spec": organization}
    spec_hash = stable_hash(normalized)
    existing = ledger.connection.execute(
        "SELECT * FROM saved_rules WHERE name=? AND version=?", (name, version)
    ).fetchone()
    if existing and existing["spec_hash"] != spec_hash:
        raise ValueError(f"rule {name}@{version} already exists with different content")
    rule_id = existing["rule_id"] if existing else str(uuid.uuid4())
    now = utc_now()
    ledger.connection.execute(
        """
        INSERT OR IGNORE INTO saved_rules(
            rule_id, name, version, query_spec_json, organization_spec_json,
            spec_hash, state, created_at, updated_at
        ) VALUES(?, ?, ?, ?, ?, ?, 'active', ?, ?)
        """,
        (rule_id, name, version, canonical_json(query), canonical_json(organization), spec_hash, now, now),
    )
    ledger.connection.commit()
    return {"rule_id": rule_id, "name": name, "version": version, "spec_hash": spec_hash}


def shadow_rule(ledger: Ledger, rule: str) -> dict[str, Any]:
    if "@" in rule:
        name, version = rule.rsplit("@", 1)
        row = ledger.connection.execute("SELECT * FROM saved_rules WHERE name=? AND version=?", (name, version)).fetchone()
    else:
        row = ledger.connection.execute(
            "SELECT * FROM saved_rules WHERE name=? AND state='active' ORDER BY created_at DESC LIMIT 1", (rule,)
        ).fetchone()
    if row is None:
        raise ValueError(f"unknown rule: {rule}")
    query_result = run_query_spec(ledger, json.loads(row["query_spec_json"]))
    if query_result["selection"] is None:
        return {"rule_id": row["rule_id"], "state": "empty", "selection": None, "organization": None, "diff": None}
    organization = json.loads(row["organization_spec_json"])
    organization["selection_id"] = query_result["selection"]["selection_id"]
    compiled = compile_organization_spec(ledger, organization, persist_proposal=False)
    previous = ledger.connection.execute(
        "SELECT result_json FROM rule_runs WHERE rule_id=? ORDER BY created_at DESC LIMIT 1", (row["rule_id"],)
    ).fetchone()
    current_map = {
        item["file_id"]: item.get("destination_relative_path", "@quarantine")
        for item in compiled["operations"]
    }
    old_map: dict[str, str] = {}
    if previous:
        old_map = json.loads(previous["result_json"]).get("operation_map", {})
    diff = {
        "added": sorted(set(current_map) - set(old_map)),
        "removed": sorted(set(old_map) - set(current_map)),
        "changed": sorted(file_id for file_id in set(current_map) & set(old_map) if current_map[file_id] != old_map[file_id]),
        "unchanged_count": sum(1 for file_id in set(current_map) & set(old_map) if current_map[file_id] == old_map[file_id]),
    }
    run_id = str(uuid.uuid4())
    ledger.connection.execute(
        """
        INSERT INTO rule_runs(
            run_id, rule_id, mode, selection_id, snapshot_hash, plan_hash, result_json, created_at
        ) VALUES(?, ?, 'shadow', ?, ?, ?, ?, ?)
        """,
        (run_id, row["rule_id"], query_result["selection"]["selection_id"],
         query_result["selection"]["snapshot_hash"], compiled["plan_hash"],
         canonical_json({"operation_map": current_map, "diff": diff}), utc_now()),
    )
    ledger.connection.commit()
    return {"run_id": run_id, "rule_id": row["rule_id"], "selection": query_result["selection"],
            "organization": compiled, "diff": diff}


def list_rules(ledger: Ledger) -> dict[str, Any]:
    rows = ledger.connection.execute("SELECT * FROM saved_rules ORDER BY name, version").fetchall()
    return {"rules": [dict(row) for row in rows]}
