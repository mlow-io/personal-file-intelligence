from __future__ import annotations

import base64
import json
from typing import Any

from .db import Ledger
from .knowledge import evidence_coverage
from .util import canonical_json


def _encode_cursor(value: str) -> str:
    return base64.urlsafe_b64encode(value.encode("utf-8")).decode("ascii").rstrip("=")


def _decode_cursor(value: str | None) -> str:
    if not value:
        return ""
    try:
        return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4)).decode("utf-8")
    except (ValueError, UnicodeDecodeError) as exc:
        raise ValueError("invalid summary cursor") from exc


def _bounded(
    base: dict[str, Any], items: list[dict[str, Any]], *, more: bool,
    last_key: str | None, max_bytes: int,
) -> dict[str, Any]:
    if not 4096 <= max_bytes <= 1_048_576:
        raise ValueError("max_bytes must be between 4096 and 1048576")
    output = {**base, "items": items, "truncated": more, "next_cursor": None}
    while items:
        output["next_cursor"] = _encode_cursor(last_key) if more and last_key else None
        output["row_count"] = len(items)
        encoded = canonical_json(output).encode("utf-8")
        if len(encoded) <= max_bytes:
            output["byte_count"] = len(encoded)
            return output
        items.pop()
        more = True
        last_key = str(items[-1]["cursor_key"]) if items else None
        output["truncated"] = True
    encoded_size = len(canonical_json(output).encode("utf-8"))
    if encoded_size > max_bytes:
        raise ValueError(
            f"summary envelope is {encoded_size} bytes, above max_bytes {max_bytes}"
        )
    output.update({"row_count": 0, "byte_count": encoded_size})
    return output


def job_summary(
    ledger: Ledger, job_id: str, *, cursor: str | None = None,
    limit: int = 50, max_bytes: int = 131_072,
) -> dict[str, Any]:
    job = ledger.connection.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
    if job is None:
        raise ValueError(f"unknown job: {job_id}")
    limit = max(1, min(limit, 200))
    after = _decode_cursor(cursor)
    counts = {
        row["state"]: row["count"] for row in ledger.connection.execute(
            "SELECT state, COUNT(*) AS count FROM job_items WHERE job_id=? GROUP BY state", (job_id,)
        )
    }
    rows = ledger.connection.execute(
        """
        SELECT item_id, file_id, kind, state, provider_id, attempt_count,
               artifact_id, last_error, updated_at
        FROM job_items WHERE job_id=? AND item_id>?
        ORDER BY item_id LIMIT ?
        """,
        (job_id, after, limit + 1),
    ).fetchall()
    items = [{**dict(row), "cursor_key": row["item_id"]} for row in rows[:limit]]
    return _bounded(
        {
            "schema_version": 1, "summary_type": "job", "job_id": job_id,
            "state": job["state"], "total_items": job["total_items"],
            "state_counts": counts,
        },
        items, more=len(rows) > limit, last_key=items[-1]["cursor_key"] if items else None,
        max_bytes=max_bytes,
    )


def selection_summary(
    ledger: Ledger, selection_id: str, *, cursor: str | None = None,
    limit: int = 50, max_bytes: int = 131_072,
) -> dict[str, Any]:
    selection = ledger.connection.execute(
        "SELECT * FROM selections WHERE selection_id=?", (selection_id,)
    ).fetchone()
    if selection is None:
        raise ValueError(f"unknown selection: {selection_id}")
    aggregate = ledger.connection.execute(
        """
        SELECT COUNT(*) AS file_count, COALESCE(SUM(f.byte_size), 0) AS total_bytes,
               MIN(f.mtime_ns) AS oldest_mtime_ns, MAX(f.mtime_ns) AS newest_mtime_ns
        FROM selection_items si JOIN files f ON f.file_id=si.file_id
        WHERE si.selection_id=?
        """,
        (selection_id,),
    ).fetchone()
    facets = [dict(row) for row in ledger.connection.execute(
        """
        SELECT COALESCE(NULLIF(f.extension, ''), '[none]') AS value, COUNT(*) AS count
        FROM selection_items si JOIN files f ON f.file_id=si.file_id
        WHERE si.selection_id=? GROUP BY value ORDER BY count DESC, value LIMIT 50
        """,
        (selection_id,),
    )]
    limit = max(1, min(limit, 200))
    after = int(_decode_cursor(cursor) or -1)
    rows = ledger.connection.execute(
        """
        SELECT si.ordinal, si.file_id, si.relative_path, si.byte_size, f.mime_type,
               f.extension, f.content_sha256
        FROM selection_items si JOIN files f ON f.file_id=si.file_id
        WHERE si.selection_id=? AND si.ordinal>? ORDER BY si.ordinal LIMIT ?
        """,
        (selection_id, after, limit + 1),
    ).fetchall()
    items = [{**dict(row), "cursor_key": str(row["ordinal"])} for row in rows[:limit]]
    return _bounded(
        {
            "schema_version": 1, "summary_type": "selection", "selection_id": selection_id,
            "snapshot_hash": selection["snapshot_hash"], "profile": dict(aggregate),
            "extension_facets": facets,
        },
        items, more=len(rows) > limit, last_key=items[-1]["cursor_key"] if items else None,
        max_bytes=max_bytes,
    )


def query_summary(
    ledger: Ledger, result: dict[str, Any], *, cursor: str | None = None,
    limit: int = 50, max_bytes: int = 131_072,
) -> dict[str, Any]:
    """Render a QuerySpec result without expanding its selection manifest.

    ``query-run`` historically returns both its matched rows and a complete
    selection description (including absolute paths).  Agents normally only
    need the immutable selection handle and a small page of relative paths.
    """
    selection = result.get("selection")
    if selection is None:
        return _bounded({
            "schema_version": 1,
            "summary_type": "query",
            "query_spec_hash": result["query_spec_hash"],
            "match_count": result["count"],
            "selection_id": None,
        }, [], more=False, last_key=None, max_bytes=max_bytes)
    page = selection_summary(
        ledger, selection["selection_id"], cursor=cursor, limit=limit, max_bytes=max_bytes,
    )
    base = {
        "schema_version": 1,
        "summary_type": "query",
        "query_spec_hash": result["query_spec_hash"],
        "match_count": result["count"],
        "selection_id": selection["selection_id"],
        "snapshot_hash": page["snapshot_hash"],
        "profile": page["profile"],
        "extension_facets": page["extension_facets"],
        "refresh": result["refresh"],
    }
    return _bounded(
        base, page["items"], more=page["truncated"],
        last_key=page["items"][-1]["cursor_key"] if page["items"] else None,
        max_bytes=max_bytes,
    )


def bootstrap_summary(
    loaded: dict[str, list[dict[str, Any]]], *, cursor: str | None = None,
    limit: int = 50, max_bytes: int = 131_072,
) -> dict[str, Any]:
    """Page idempotent bootstrap registrations by durable handle, not paths."""
    after = _decode_cursor(cursor)
    limit = max(1, min(limit, 200))
    rows: list[dict[str, Any]] = []
    for category in sorted(loaded):
        for index, value in enumerate(loaded[category]):
            cursor_key = f"{category}\0{index:08d}"
            if cursor_key <= after:
                continue
            # Registration responses may carry a model/provider configuration.
            # The compact discovery path deliberately exposes handles and
            # releases only; callers can inspect a specific durable record
            # through its normal command when that detail is needed.
            compact_value = {
                key: item for key, item in value.items()
                if item is None or isinstance(item, (str, int, float, bool))
            }
            rows.append({"category": category, **compact_value, "cursor_key": cursor_key})
    items = rows[:limit]
    return _bounded(
        {
            "schema_version": 1,
            "summary_type": "bootstrap",
            "loaded_counts": {category: len(values) for category, values in sorted(loaded.items())},
        },
        items, more=len(rows) > limit,
        last_key=items[-1]["cursor_key"] if items else None, max_bytes=max_bytes,
    )


def duplicate_summary(
    ledger: Ledger, *, root_id: str | None = None, cursor: str | None = None,
    limit: int = 25, max_bytes: int = 131_072,
) -> dict[str, Any]:
    after = _decode_cursor(cursor)
    limit = max(1, min(limit, 100))
    params: list[Any] = [after]
    root_clause = ""
    if root_id:
        root_clause = " AND root_id=?"
        params.append(root_id)
    rows = ledger.connection.execute(
        f"""
        SELECT content_sha256, COUNT(*) AS item_count, MAX(byte_size) AS byte_size
        FROM files WHERE status='active' AND content_sha256 IS NOT NULL
          AND content_sha256>? {root_clause}
        GROUP BY content_sha256 HAVING COUNT(*)>1
        ORDER BY content_sha256 LIMIT ?
        """,
        (*params, limit + 1),
    ).fetchall()
    items: list[dict[str, Any]] = []
    for row in rows[:limit]:
        item_params: list[Any] = [row["content_sha256"]]
        item_root = ""
        if root_id:
            item_root = " AND root_id=?"
            item_params.append(root_id)
        samples = [dict(value) for value in ledger.connection.execute(
            f"""
            SELECT file_id, relative_path FROM files
            WHERE status='active' AND content_sha256=? {item_root}
            ORDER BY relative_path LIMIT 6
            """,
            item_params,
        ).fetchall()]
        items.append({
            "cursor_key": row["content_sha256"], "content_sha256": row["content_sha256"],
            "item_count": row["item_count"], "byte_size": row["byte_size"],
            "potential_redundant_bytes": (row["item_count"] - 1) * row["byte_size"],
            "samples": samples[:5], "samples_truncated": len(samples) > 5,
        })
    totals = ledger.connection.execute(
        f"""
        SELECT COUNT(*) AS group_count, COALESCE(SUM((item_count-1)*byte_size), 0) AS redundant_bytes
        FROM (
          SELECT COUNT(*) AS item_count, MAX(byte_size) AS byte_size FROM files
          WHERE status='active' AND content_sha256 IS NOT NULL {root_clause}
          GROUP BY content_sha256 HAVING COUNT(*)>1
        )
        """,
        ([root_id] if root_id else []),
    ).fetchone()
    return _bounded(
        {
            "schema_version": 1, "summary_type": "duplicates", "root_id": root_id,
            "group_count": totals["group_count"], "potential_redundant_bytes": totals["redundant_bytes"],
        },
        items, more=len(rows) > limit, last_key=items[-1]["cursor_key"] if items else None,
        max_bytes=max_bytes,
    )


def evidence_summary(
    ledger: Ledger, workflow: str, *, workflow_version: str | None = None,
    root_id: str | None = None, selection_id: str | None = None,
    cursor: str | None = None, limit: int = 25, max_bytes: int = 131_072,
) -> dict[str, Any]:
    coverage = evidence_coverage(
        ledger, workflow=workflow, workflow_version=workflow_version, root_id=root_id,
        selection_id=selection_id, include_files=False, need_limit=max(1, min(limit, 100)),
        need_after=_decode_cursor(cursor),
    )
    items = coverage["needs"]
    return _bounded(
        {
            "schema_version": 1, "summary_type": "evidence", "workflow": workflow,
            "version": coverage["version"], "file_count": coverage["file_count"],
            "ready_file_count": coverage["ready_file_count"], "need_count": coverage["need_count"],
            "state_counts": coverage["state_counts"],
        },
        items, more=coverage["needs_truncated"],
        last_key=items[-1]["cursor_key"] if items else None, max_bytes=max_bytes,
    )
