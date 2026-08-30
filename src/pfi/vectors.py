from __future__ import annotations

import json
import math
import heapq
import time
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
        {
            "schema_version": 1,
            "request_id": f"vector-query:{release['release_id']}",
            "kind": kind,
            "text": query,
            "task": "search_query",
            "requirement": {},
            "evidence_inputs": [],
        },
        provider_release_id=release["provider_release_id"],
    )
    embedding = response.get("payload", {}).get("embedding")
    if not isinstance(embedding, list) or not embedding:
        raise ValueError("query provider did not return an embedding")
    query_vector = [float(value) for value in embedding]
    ranked = rank_vector(
        ledger,
        query_vector=query_vector,
        release=release,
        kind=kind,
        root_id=root_id,
        limit=limit,
    )
    items = ranked["items"]
    result: dict[str, Any] = {
        "query": query, "kind": kind, "release_id": release["release_id"],
        "release_hash": release["release_hash"], "count": len(items), "items": items,
        "scan_metrics": ranked["scan_metrics"],
    }
    if save_selection and items:
        result["selection"] = create_selection(
            ledger, file_ids=[item["file_id"] for item in items],
            query={"type": "vector", "query": query, "kind": kind, "release_hash": release["release_hash"]},
            root_id=root_id,
        )
    return result


def rank_vector(
    ledger: Ledger,
    *,
    query_vector: list[float],
    release: Any,
    kind: str,
    root_id: str | None = None,
    candidate_file_ids: list[str] | None = None,
    candidate_snapshot: dict[str, dict[str, str]] | None = None,
    limit: int = 25,
) -> dict[str, Any]:
    """Rank one already-computed query vector against canonical artifact vectors."""
    if kind not in {"embedding.text", "embedding.visual"}:
        raise ValueError("vector ranking kind must be embedding.text or embedding.visual")
    if not query_vector or not all(math.isfinite(float(value)) for value in query_vector):
        raise ValueError("query vector must contain finite values")
    try:
        release_config = json.loads(release["config_json"])
    except (KeyError, TypeError, json.JSONDecodeError) as exc:
        raise ValueError("model release has no valid pinned configuration") from exc
    provider_release_id = release["provider_release_id"]
    provider_config_hash = release_config.get("provider_config_hash")
    if not provider_release_id or not isinstance(provider_config_hash, str) or not provider_config_hash:
        raise ValueError("model release must pin a provider release and provider configuration hash")
    if candidate_snapshot is not None:
        if not isinstance(candidate_snapshot, dict) or not candidate_snapshot:
            raise ValueError("candidate snapshot must be a non-empty file-id mapping")
        snapshot_ids = set(candidate_snapshot)
        if candidate_file_ids is not None and set(candidate_file_ids) != snapshot_ids:
            raise ValueError("candidate file IDs do not match the candidate snapshot")
        for file_id, snapshot in candidate_snapshot.items():
            if not isinstance(file_id, str) or not isinstance(snapshot, dict):
                raise ValueError("candidate snapshot is invalid")
            if not isinstance(snapshot.get("content_sha256"), str):
                raise ValueError("candidate snapshot requires SHA-256 identities")
    params: list[Any] = [
        kind, release["provider_id"], release["model_id"], release["revision"],
        provider_release_id, provider_config_hash,
    ]
    sql = """
        SELECT a.file_id, a.artifact_id, a.model, a.version, v.dims, v.vector_blob,
            f.relative_path, f.byte_size, f.mime_type, f.content_sha256, r.path AS root_path
        FROM vector_artifacts v JOIN artifacts a ON a.artifact_id=v.artifact_id
        JOIN files f ON f.file_id=a.file_id JOIN roots r ON r.root_id=f.root_id
        WHERE a.kind=? AND a.provider=? AND a.model=? AND a.version=?
            AND a.provider_release_id=? AND a.config_hash=?
            AND a.status='completed' AND f.status='active'
            AND a.input_hash=f.content_sha256 AND a.content_sha256=f.content_sha256
            AND a.artifact_id=(
                SELECT a2.artifact_id FROM artifacts a2
                WHERE a2.file_id=a.file_id AND a2.kind=a.kind AND a2.provider=a.provider
                  AND a2.model=a.model AND a2.version=a.version
                  AND a2.provider_release_id=a.provider_release_id
                  AND a2.config_hash=a.config_hash AND a2.status='completed'
                  AND a2.input_hash=f.content_sha256 AND a2.content_sha256=f.content_sha256
                ORDER BY a2.created_at DESC, a2.artifact_id DESC LIMIT 1
            )
    """
    if root_id:
        sql += " AND f.root_id=?"
        params.append(root_id)
    if candidate_file_ids is not None:
        candidates = sorted(set(candidate_file_ids))
        if not candidates:
            return {
                "items": [],
                "scan_metrics": {
                    "strategy": "bounded-linear-top-k", "candidate_count": 0,
                    "dimensions": len(query_vector), "vector_bytes_read": 0, "latency_ms": 0.0,
                },
            }
        if len(candidates) > 10_000:
            raise ValueError("retrieval evaluation candidate set exceeds 10000 files")
        sql += f" AND f.file_id IN ({','.join('?' for _ in candidates)})"
        params.extend(candidates)
    started = time.perf_counter()
    requested_limit = max(1, min(limit, 200))
    scored: list[tuple[float, str, dict[str, Any]]] = []
    candidate_count = 0
    vector_bytes = 0
    for row in ledger.connection.execute(sql, params):
        if candidate_snapshot is not None:
            expected = candidate_snapshot.get(row["file_id"])
            if expected is None or expected["content_sha256"] != row["content_sha256"]:
                continue
        candidate_count += 1
        vector_bytes += len(row["vector_blob"])
        candidate = array("f")
        candidate.frombytes(row["vector_blob"])
        if len(candidate) != len(query_vector):
            continue
        score = math.fsum(left * right for left, right in zip(query_vector, candidate, strict=True))
        entry = (score, row["artifact_id"], dict(row))
        if len(scored) < requested_limit:
            heapq.heappush(scored, entry)
        elif entry[:2] > scored[0][:2]:
            heapq.heapreplace(scored, entry)
    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    items = [
        {
            "file_id": row["file_id"], "artifact_id": row["artifact_id"],
            "relative_path": row["relative_path"],
            "absolute_path": str(Path(row["root_path"]) / row["relative_path"]),
            "mime_type": row["mime_type"], "byte_size": row["byte_size"],
            "score": score,
            "why": f"cosine similarity via pinned {release['name']}@{release['version']}",
        }
        for score, _, row in scored
    ]
    return {
        "items": items,
        "scan_metrics": {
            "strategy": "bounded-linear-top-k",
            "candidate_count": candidate_count,
            "dimensions": len(query_vector),
            "vector_bytes_read": vector_bytes,
            "latency_ms": (time.perf_counter() - started) * 1000,
        },
    }
