from __future__ import annotations

import json
from pathlib import Path, PurePosixPath
from typing import Any

from .db import Ledger
from .evaluation import create_eval_set
from .search import resolve_root_id


def _relative(value: str) -> str:
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or not path.parts:
        raise ValueError(f"evaluation manifest path must be root-relative: {value}")
    return path.as_posix()


def import_retrieval_manifest(
    ledger: Ledger, source: str | Path | dict[str, Any], *, root: str
) -> dict[str, Any]:
    """Resolve a path-free owner manifest into a hash-pinned ledger evaluation set."""
    spec = source if isinstance(source, dict) else json.loads(
        Path(source).expanduser().read_text(encoding="utf-8")
    )
    if spec.get("schema_version") != 1:
        raise ValueError("retrieval manifest schema_version must be 1")
    candidates = spec.get("candidate_paths")
    queries = spec.get("queries")
    if not isinstance(candidates, list) or not candidates:
        raise ValueError("retrieval manifest requires candidate_paths")
    if not isinstance(queries, list) or not queries:
        raise ValueError("retrieval manifest requires queries")
    normalized = [_relative(str(value)) for value in candidates]
    if len(normalized) != len(set(normalized)):
        raise ValueError("retrieval manifest candidate_paths must be unique")
    root_id = resolve_root_id(ledger, root)
    placeholders = ",".join("?" for _ in normalized)
    rows = ledger.connection.execute(
        f"""
        SELECT file_id, relative_path, content_sha256 FROM files
        WHERE root_id=? AND status='active' AND relative_path IN ({placeholders})
        """,
        [root_id, *normalized],
    ).fetchall()
    by_path = {row["relative_path"]: row for row in rows}
    missing = [value for value in normalized if value not in by_path]
    unhashed = [value for value in normalized if value in by_path and not by_path[value]["content_sha256"]]
    if missing:
        raise ValueError(f"manifest candidates are not active in the indexed root: {missing[:10]}")
    if unhashed:
        raise ValueError(f"manifest candidates must be SHA-256 pinned: {unhashed[:10]}")
    candidate_ids = [by_path[value]["file_id"] for value in normalized]
    items = []
    for index, query in enumerate(queries):
        if not isinstance(query, dict) or not str(query.get("text", "")).strip():
            raise ValueError(f"retrieval query {index} requires text")
        relevant = query.get("relevant_paths")
        if not isinstance(relevant, dict) or not relevant:
            raise ValueError(f"retrieval query {index} requires graded relevant_paths")
        graded: dict[str, float] = {}
        for path_value, grade in relevant.items():
            relative = _relative(str(path_value))
            if relative not in by_path:
                raise ValueError(f"retrieval query {index} references a non-candidate path: {relative}")
            numeric = float(grade)
            if numeric <= 0:
                raise ValueError("retrieval relevance grades must be positive")
            graded[by_path[relative]["file_id"]] = numeric
        items.append(
            {
                "split": str(query.get("split", "test")),
                "input": {
                    "text": str(query["text"]).strip(),
                    "candidate_file_ids": candidate_ids,
                    "root_id": root_id,
                },
                "annotation": {"relevant_file_ids": graded},
            }
        )
    return create_eval_set(
        ledger,
        {
            "name": str(spec["name"]),
            "version": str(spec["version"]),
            "task": "retrieval",
            "evidence_kind": "embedding.text",
            "description": str(spec.get("description", "")),
            "metrics": {"k": spec.get("k", [1, 3, 5])},
            "actor": str(spec.get("actor", "human")),
            "reason": str(spec.get("reason", "owner retrieval manifest import")),
            "items": items,
        },
    )
