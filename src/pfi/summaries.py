from __future__ import annotations

import base64
import collections
from datetime import datetime, timezone
import json
from pathlib import Path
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
          AND content_sha256 NOT LIKE 'probe:%' AND content_sha256>? {root_clause}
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
          WHERE status='active' AND content_sha256 IS NOT NULL
            AND content_sha256 NOT LIKE 'probe:%' {root_clause}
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


def _format_size(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    num = float(num_bytes)
    for unit in ["KB", "MB", "GB", "TB"]:
        num /= 1024.0
        if num < 1024.0 or unit == "TB":
            if num >= 100:
                return f"{num:.0f} {unit}"
            elif num >= 10:
                return f"{num:.1f} {unit}"
            else:
                return f"{num:.1f} {unit}"
    return f"{num:.1f} TB"


def _format_extensions(exts: dict[str, int], total_files: int) -> str:
    if not exts or total_files == 0:
        return ""
    sorted_exts = sorted(exts.items(), key=lambda x: x[1], reverse=True)
    parts = []
    for ext, count in sorted_exts[:3]:
        pct = round((count / total_files) * 100)
        if pct >= 15:
            parts.append(f"{pct}% {ext}")
        else:
            parts.append(ext)
    return f" [{', '.join(parts)}]" if parts else ""


def directory_tree_summary(
    ledger: Ledger,
    root_id: str,
    *,
    path: str | None = None,
    depth: int | None = None,
    compact: bool = False,
    max_bytes: int = 32768,
) -> dict[str, Any]:
    root_row = ledger.connection.execute(
        "SELECT * FROM roots WHERE root_id=?", (root_id,)
    ).fetchone()
    if root_row is None:
        raise ValueError(f"unknown root: {root_id}")
    root_path = Path(root_row["path"])

    if path is None or path == "" or path == ".":
        target_rel = ""
    else:
        target_rel = Path(path).as_posix().strip("/")

    target_dir = ledger.connection.execute(
        "SELECT * FROM directories WHERE root_id=? AND relative_path=?",
        (root_id, target_rel),
    ).fetchone()
    if target_dir is None:
        raise ValueError(f"directory '{target_rel}' not found in root '{root_id}'")

    base_depth = int(target_dir["depth"])
    query_sql = "SELECT * FROM directories WHERE root_id=?"
    params: list[Any] = [root_id]
    if target_rel == "":
        if depth is not None:
            query_sql += " AND depth <= ?"
            params.append(base_depth + depth)
    else:
        query_sql += " AND (relative_path=? OR relative_path LIKE ?)"
        params.extend([target_rel, f"{target_rel}/%"])
        if depth is not None:
            query_sql += " AND depth <= ?"
            params.append(base_depth + depth)

    query_sql += " ORDER BY relative_path"
    rows = ledger.connection.execute(query_sql, params).fetchall()

    file_rows = ledger.connection.execute(
        "SELECT relative_path, extension FROM files WHERE root_id=? AND status='active'",
        (root_id,),
    ).fetchall()

    dir_ext_counts: dict[str, dict[str, int]] = collections.defaultdict(lambda: collections.defaultdict(int))
    for f in file_rows:
        ext = (f["extension"] or "").lstrip(".").upper()
        if not ext:
            continue
        rel_p = Path(f["relative_path"])
        curr = rel_p.parent
        while True:
            curr_str = "" if curr == Path(".") else curr.as_posix()
            dir_ext_counts[curr_str][ext] += 1
            if curr == Path(".") or curr_str == "":
                break
            curr = curr.parent

    nodes_by_id = {}
    children_by_parent: dict[str | None, list[str]] = collections.defaultdict(list)
    for r in rows:
        nodes_by_id[r["dir_id"]] = dict(r)
        if r["dir_id"] != target_dir["dir_id"]:
            children_by_parent[r["parent_dir_id"]].append(r["dir_id"])

    for pid in children_by_parent:
        children_by_parent[pid].sort(key=lambda did: nodes_by_id[did]["name"].lower())

    lines: list[str] = []
    truncated = False

    def add_line(text: str) -> bool:
        nonlocal truncated
        current_bytes = sum(len(l.encode("utf-8")) + 1 for l in lines)
        line_bytes = len(text.encode("utf-8")) + 1
        if current_bytes + line_bytes > max_bytes - 100:
            truncated = True
            return False
        lines.append(text)
        return True

    if compact:
        for r in rows:
            size_str = _format_size(r["cached_byte_size"])
            f_count = r["cached_file_count"]
            files_str = f"{f_count} file" if f_count == 1 else f"{f_count} files"
            ext_str = _format_extensions(dir_ext_counts[r["relative_path"]], f_count)
            display_path = (r["relative_path"] or "/") + "/"
            line = f"{display_path} | {size_str} | {files_str}{ext_str}"
            if not add_line(line):
                break
    else:
        root_node = dict(target_dir)
        root_name = root_node["name"]
        root_size = _format_size(root_node["cached_byte_size"])
        r_count = root_node["cached_file_count"]
        root_files = f"{r_count} file" if r_count == 1 else f"{r_count} files"
        root_ext = _format_extensions(dir_ext_counts[root_node["relative_path"]], r_count)
        label = "[root] " if target_rel == "" else ""
        if add_line(f"{label}{root_name}/ ({root_size}, {root_files}){root_ext}"):
            def render_children(parent_id: str, prefix: str) -> None:
                children = children_by_parent.get(parent_id, [])
                for idx, cid in enumerate(children):
                    is_last = (idx == len(children) - 1)
                    connector = "└── " if is_last else "├── "
                    node = nodes_by_id[cid]
                    n_size = _format_size(node["cached_byte_size"])
                    n_count = node["cached_file_count"]
                    n_files = f"{n_count} file" if n_count == 1 else f"{n_count} files"
                    n_ext = _format_extensions(dir_ext_counts[node["relative_path"]], n_count)
                    line = f"{prefix}{connector}{node['name']}/ ({n_size}, {n_files}){n_ext}"
                    if not add_line(line):
                        return
                    child_prefix = prefix + ("    " if is_last else "│   ")
                    render_children(cid, child_prefix)

            render_children(target_dir["dir_id"], "  ")

    if truncated:
        lines.append("... [truncated to fit within max_bytes limit]")

    return {
        "schema_version": 1,
        "summary_type": "directory_tree",
        "root_id": root_id,
        "root_path": str(root_path),
        "path": target_rel,
        "depth": depth,
        "compact": compact,
        "total_files": target_dir["cached_file_count"],
        "total_bytes": target_dir["cached_byte_size"],
        "rendered": "\n".join(lines),
        "node_count": len(rows),
        "truncated": truncated,
    }


def format_compact_table(
    ledger: Ledger,
    query_result: dict[str, Any],
    *,
    max_bytes: int = 32768,
) -> str:
    raw_items = query_result.get("items") or []
    selection = query_result.get("selection")
    if selection and selection.get("items"):
        items_source = selection["items"]
    else:
        items_source = raw_items

    if not items_source:
        return "ID | PATH | SIZE | MODIFIED | EVIDENCE"

    file_ids = [item["file_id"] for item in items_source]
    files_by_id: dict[str, Any] = {}
    if file_ids:
        placeholders = ",".join("?" * len(file_ids))
        rows = ledger.connection.execute(
            f"SELECT file_id, relative_path, byte_size, mtime_ns FROM files WHERE file_id IN ({placeholders})",
            file_ids,
        ).fetchall()
        for r in rows:
            files_by_id[r["file_id"]] = dict(r)

    rows_data: list[tuple[str, str, str, str, str]] = []
    for item in items_source:
        fid = item["file_id"]
        f_info = files_by_id.get(fid, item)
        short_id = f"f-{fid[:6]}" if not fid.startswith("f-") else fid[:8]
        rel_path = f_info.get("relative_path", "")
        size_bytes = f_info.get("byte_size", 0)
        size_str = _format_size(size_bytes)
        mtime_ns = f_info.get("mtime_ns")
        if mtime_ns:
            mod_str = datetime.fromtimestamp(mtime_ns / 1e9, tz=timezone.utc).strftime("%Y-%m-%d")
        else:
            mod_str = "-"

        ev_rows = ledger.connection.execute(
            "SELECT kind, provider FROM artifacts WHERE file_id=? AND status='completed' ORDER BY created_at",
            (fid,),
        ).fetchall()
        if ev_rows:
            ev_list = []
            for ev in ev_rows:
                k = ev["kind"]
                p = ev["provider"]
                if k.startswith("document."):
                    k = k[len("document."):]
                elif k.startswith("text."):
                    k = k[len("text."):]
                elif k.startswith("embedding."):
                    k = k[len("embedding."):]
                ev_list.append(f"{k}:{p}" if p else k)
            ev_str = ", ".join(ev_list)
        else:
            ev_str = "-"

        rows_data.append((short_id, rel_path, size_str, mod_str, ev_str))

    headers = ("ID", "PATH", "SIZE", "MODIFIED", "EVIDENCE")
    col_widths = [len(h) for h in headers]
    for row in rows_data:
        for i, val in enumerate(row):
            col_widths[i] = max(col_widths[i], len(val))

    header_line = " | ".join(h.ljust(col_widths[i]) for i, h in enumerate(headers))
    lines = [header_line]

    truncated = False
    for row in rows_data:
        line = " | ".join(row[i].ljust(col_widths[i]) for i in range(len(row)))
        current_bytes = sum(len(l.encode("utf-8")) + 1 for l in lines)
        line_bytes = len(line.encode("utf-8")) + 1
        if current_bytes + line_bytes > max_bytes - 100:
            truncated = True
            break
        lines.append(line)

    if truncated:
        lines.append("... [truncated to fit within max_bytes limit]")

    return "\n".join(lines)
