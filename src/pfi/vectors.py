from __future__ import annotations

import math
from array import array
from pathlib import Path
from typing import Any

from .db import Ledger
from .jobs import execute_provider_request
from .search import create_selection


def _release(ledger: Ledger, value: str) -> Any:
    row = ledger.connection.execute(
        "SELECT * FROM model_releases WHERE release_id=?", (value,)
    ).fetchone()
    if row is None and "@" in value:
        name, version = value.rsplit("@", 1)
        row = ledger.connection.execute(
            "SELECT * FROM model_releases WHERE name=? AND version=?", (name, version)
        ).fetchone()
    if row is None:
        row = ledger.connection.execute(
            "SELECT * FROM model_releases WHERE name=? ORDER BY created_at DESC LIMIT 1", (value,)
        ).fetchone()
    if row is None:
        raise ValueError(f"unknown model release: {value}")
    return row


def vector_search(
    ledger: Ledger, *, query: str, release_value: str, kind: str,
    root_id: str | None = None, limit: int = 25, save_selection: bool = False,
) -> dict[str, Any]:
    if kind not in {"embedding.text", "embedding.visual"}:
        raise ValueError("vector search kind must be embedding.text or embedding.visual")
    release = _release(ledger, release_value)
    response = execute_provider_request(
        ledger, release["provider_id"],
        {"kind": kind, "text": query, "task": "search_query"},
    )
    embedding = response.get("payload", {}).get("embedding")
    if not isinstance(embedding, list) or not embedding:
        raise ValueError("query provider did not return an embedding")
    query_vector = [float(value) for value in embedding]
    params: list[Any] = [kind, release["provider_id"], release["model_id"], release["revision"]]
    sql = """
        SELECT a.file_id, a.artifact_id, a.model, a.version, v.dims, v.vector_blob,
            f.relative_path, f.byte_size, f.mime_type, r.path AS root_path
        FROM vector_artifacts v JOIN artifacts a ON a.artifact_id=v.artifact_id
        JOIN files f ON f.file_id=a.file_id JOIN roots r ON r.root_id=f.root_id
        WHERE a.kind=? AND a.provider=? AND a.model=? AND a.version=?
            AND a.status='completed' AND f.status='active'
    """
    if root_id:
        sql += " AND f.root_id=?"
        params.append(root_id)
    scored = []
    for row in ledger.connection.execute(sql, params).fetchall():
        candidate = array("f")
        candidate.frombytes(row["vector_blob"])
        if len(candidate) != len(query_vector):
            continue
        score = math.fsum(left * right for left, right in zip(query_vector, candidate, strict=True))
        scored.append((score, row))
    scored.sort(key=lambda item: item[0], reverse=True)
    items = [
        {
            "file_id": row["file_id"], "artifact_id": row["artifact_id"],
            "relative_path": row["relative_path"],
            "absolute_path": str(Path(row["root_path"]) / row["relative_path"]),
            "mime_type": row["mime_type"], "byte_size": row["byte_size"],
            "score": score,
            "why": f"cosine similarity via pinned {release['name']}@{release['version']}",
        }
        for score, row in scored[: max(1, min(limit, 200))]
    ]
    result: dict[str, Any] = {
        "query": query, "kind": kind, "release_id": release["release_id"],
        "release_hash": release["release_hash"], "count": len(items), "items": items,
    }
    if save_selection and items:
        result["selection"] = create_selection(
            ledger, file_ids=[item["file_id"] for item in items],
            query={"type": "vector", "query": query, "kind": kind, "release_hash": release["release_hash"]},
            root_id=root_id,
        )
    return result
