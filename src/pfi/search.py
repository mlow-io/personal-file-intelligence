from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any, Sequence

from .db import Ledger
from .util import canonical_json, fts_expression, stable_hash, utc_now


def resolve_root_id(ledger: Ledger, value: str | None) -> str | None:
    if value is None:
        return None
    row = ledger.connection.execute(
        "SELECT root_id FROM roots WHERE root_id=? OR path=?",
        (value, str(Path(value).expanduser().resolve())),
    ).fetchone()
    if row is None:
        raise ValueError(f"unknown root: {value}")
    return row["root_id"]


def search_files(
    ledger: Ledger,
    *,
    query: str = "",
    root_id: str | None = None,
    extensions: Sequence[str] = (),
    status: str = "active",
    limit: int = 100,
) -> dict[str, Any]:
    limit = max(1, min(limit, 500))
    params: list[Any] = []
    conditions = ["f.status=?"]
    params.append(status)
    if root_id:
        conditions.append("f.root_id=?")
        params.append(root_id)
    normalized_extensions = [ext.lower() if ext.startswith(".") else "." + ext.lower() for ext in extensions]
    if normalized_extensions:
        conditions.append("f.extension IN (" + ",".join("?" for _ in normalized_extensions) + ")")
        params.extend(normalized_extensions)

    expression = fts_expression(query)
    if expression:
        sql = f"""
            SELECT f.*, r.path AS root_path, bm25(search_fts) AS lexical_score
            FROM search_fts
            JOIN files f ON f.file_id=search_fts.file_id
            JOIN roots r ON r.root_id=f.root_id
            WHERE search_fts MATCH ? AND {' AND '.join(conditions)}
            ORDER BY lexical_score, f.relative_path
            LIMIT ?
        """
        params = [expression, *params, limit]
    else:
        sql = f"""
            SELECT f.*, r.path AS root_path, NULL AS lexical_score
            FROM files f JOIN roots r ON r.root_id=f.root_id
            WHERE {' AND '.join(conditions)}
            ORDER BY f.relative_path
            LIMIT ?
        """
        params.append(limit)
    rows = ledger.connection.execute(sql, params).fetchall()
    items: list[dict[str, Any]] = []
    for row in rows:
        artifact_rows = ledger.connection.execute(
            "SELECT kind, confidence, provider, model, payload_json FROM artifacts WHERE file_id=? ORDER BY created_at DESC",
            (row["file_id"],),
        ).fetchall()
        seen_kinds: set[str] = set()
        evidence: list[dict[str, Any]] = []
        for artifact in artifact_rows:
            if artifact["kind"] in seen_kinds:
                continue
            seen_kinds.add(artifact["kind"])
            payload = json.loads(artifact["payload_json"])
            summary = payload.get("decision") or payload.get("label") or payload.get("summary")
            evidence.append(
                {
                    "kind": artifact["kind"],
                    "provider": artifact["provider"],
                    "model": artifact["model"],
                    "confidence": artifact["confidence"],
                    "summary": summary,
                }
            )
        items.append(
            {
                "file_id": row["file_id"],
                "root_id": row["root_id"],
                "relative_path": row["relative_path"],
                "absolute_path": str(Path(row["root_path"]) / row["relative_path"]),
                "byte_size": row["byte_size"],
                "mtime_ns": row["mtime_ns"],
                "mime_type": row["mime_type"],
                "extension": row["extension"],
                "content_sha256": row["content_sha256"],
                "lexical_score": row["lexical_score"],
                "evidence": evidence,
                "why": "full-text/path match" if expression else "metadata filter",
            }
        )
    return {
        "schema_version": 1,
        "query": query,
        "root_id": root_id,
        "count": len(items),
        "items": items,
    }


def create_selection(
    ledger: Ledger,
    *,
    file_ids: Sequence[str],
    query: dict[str, Any],
    root_id: str | None = None,
) -> dict[str, Any]:
    unique_ids = list(dict.fromkeys(file_ids))
    if not unique_ids:
        raise ValueError("cannot create an empty selection")
    rows = []
    for file_id in unique_ids:
        row = ledger.connection.execute(
            "SELECT * FROM files WHERE file_id=? AND status='active'", (file_id,)
        ).fetchone()
        if row is None:
            raise ValueError(f"unknown or inactive file_id: {file_id}")
        if root_id and row["root_id"] != root_id:
            raise ValueError(f"file {file_id} is outside requested root")
        rows.append(row)
    inferred_roots = {row["root_id"] for row in rows}
    effective_root = root_id or (next(iter(inferred_roots)) if len(inferred_roots) == 1 else None)
    snapshot = [
        {
            "file_id": row["file_id"],
            "relative_path": row["relative_path"],
            "device": row["device"],
            "inode": row["inode"],
            "byte_size": row["byte_size"],
            "mtime_ns": row["mtime_ns"],
        }
        for row in rows
    ]
    selection_id = str(uuid.uuid4())
    snapshot_hash = stable_hash(snapshot)
    ledger.connection.execute(
        "INSERT INTO selections(selection_id, root_id, query_json, snapshot_hash, item_count, created_at) VALUES(?, ?, ?, ?, ?, ?)",
        (selection_id, effective_root, canonical_json(query), snapshot_hash, len(rows), utc_now()),
    )
    for ordinal, row in enumerate(rows):
        ledger.connection.execute(
            """
            INSERT INTO selection_items(
                selection_id, ordinal, file_id, relative_path, device, inode, byte_size, mtime_ns
            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                selection_id, ordinal, row["file_id"], row["relative_path"], row["device"],
                row["inode"], row["byte_size"], row["mtime_ns"],
            ),
        )
    ledger.connection.commit()
    return {
        "selection_id": selection_id,
        "root_id": effective_root,
        "count": len(rows),
        "snapshot_hash": snapshot_hash,
    }


def selection_details(ledger: Ledger, selection_id: str) -> dict[str, Any]:
    selection = ledger.connection.execute(
        "SELECT * FROM selections WHERE selection_id=?", (selection_id,)
    ).fetchone()
    if selection is None:
        raise ValueError(f"unknown selection_id: {selection_id}")
    rows = ledger.connection.execute(
        """
        SELECT si.*, r.path AS root_path FROM selection_items si
        JOIN files f ON f.file_id=si.file_id
        JOIN roots r ON r.root_id=f.root_id
        WHERE si.selection_id=? ORDER BY si.ordinal
        """,
        (selection_id,),
    ).fetchall()
    return {
        "selection_id": selection_id,
        "root_id": selection["root_id"],
        "snapshot_hash": selection["snapshot_hash"],
        "query": json.loads(selection["query_json"]),
        "count": len(rows),
        "items": [
            {
                "file_id": row["file_id"],
                "relative_path": row["relative_path"],
                "absolute_path": str(Path(row["root_path"]) / row["relative_path"]),
                "byte_size": row["byte_size"],
                "mtime_ns": row["mtime_ns"],
            }
            for row in rows
        ],
    }

