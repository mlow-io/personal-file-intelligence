from __future__ import annotations

import json
import math
from pathlib import Path, PurePosixPath
from typing import Any

from .db import Ledger
from .evaluation import create_eval_set
from .search import create_selection, resolve_root_id
from .util import stable_hash


# Gate 0 limits intentionally match the M9 private-corpus plan.  A manifest may
# tighten these values, never relax them.  New corpus sizes require an explicit
# later gate rather than a larger accidental CLI invocation.
MAX_MANIFEST_BYTES = 256 * 1024
HARD_LIMITS = {
    "max_candidates": 12,
    "max_candidate_bytes": 50 * 1024 * 1024,
    "max_queries": 8,
    "max_query_bytes": 4 * 1024,
    "max_total_query_bytes": 16 * 1024,
    "max_k": 12,
}


def _relative(value: str) -> str:
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or not path.parts:
        raise ValueError(f"evaluation manifest path must be root-relative: {value}")
    return path.as_posix()


def _positive_int(value: Any, *, name: str, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"retrieval manifest {name} must be a positive integer")
    if value > maximum:
        raise ValueError(f"retrieval manifest {name} exceeds hard maximum {maximum}")
    return value


def _limits(spec: dict[str, Any]) -> dict[str, int]:
    supplied = spec.get("limits", {})
    if supplied is None:
        supplied = {}
    if not isinstance(supplied, dict):
        raise ValueError("retrieval manifest limits must be an object")
    unknown = set(supplied) - set(HARD_LIMITS)
    if unknown:
        raise ValueError(f"retrieval manifest limits contain unknown keys: {sorted(unknown)}")
    resolved = dict(HARD_LIMITS)
    for name, value in supplied.items():
        limit = _positive_int(value, name=name, maximum=HARD_LIMITS[name])
        resolved[name] = limit
    return resolved


def _load_manifest(source: str | Path | dict[str, Any]) -> dict[str, Any]:
    if isinstance(source, dict):
        return source
    path = Path(source).expanduser()
    if path.stat().st_size > MAX_MANIFEST_BYTES:
        raise ValueError(
            f"retrieval manifest exceeds {MAX_MANIFEST_BYTES}-byte hard maximum"
        )
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("retrieval manifest must be a JSON object")
    return value


def import_retrieval_manifest(
    ledger: Ledger, source: str | Path | dict[str, Any], *, root: str
) -> dict[str, Any]:
    """Resolve a path-free owner manifest into a hash-pinned ledger evaluation set."""
    spec = _load_manifest(source)
    if spec.get("schema_version") != 1:
        raise ValueError("retrieval manifest schema_version must be 1")
    name = str(spec.get("name", "")).strip()
    version = str(spec.get("version", "")).strip()
    if not name or not version:
        raise ValueError("retrieval manifest requires a name and version")
    evidence_kind = str(spec.get("evidence_kind", "embedding.text"))
    if evidence_kind not in {"embedding.text", "embedding.text.segment", "embedding.visual"}:
        raise ValueError("retrieval manifest evidence_kind is unsupported")
    limits = _limits(spec)
    candidates = spec.get("candidate_paths")
    queries = spec.get("queries")
    if not isinstance(candidates, list) or not candidates:
        raise ValueError("retrieval manifest requires candidate_paths")
    if not isinstance(queries, list) or not queries:
        raise ValueError("retrieval manifest requires queries")
    if len(candidates) > limits["max_candidates"]:
        raise ValueError("retrieval manifest candidate count exceeds declared limit")
    if len(queries) > limits["max_queries"]:
        raise ValueError("retrieval manifest query count exceeds declared limit")
    normalized = [_relative(str(value)) for value in candidates]
    if len(normalized) != len(set(normalized)):
        raise ValueError("retrieval manifest candidate_paths must be unique")
    root_id = resolve_root_id(ledger, root)
    placeholders = ",".join("?" for _ in normalized)
    rows = ledger.connection.execute(
        f"""
        SELECT file_id, relative_path, content_sha256, byte_size FROM files
        WHERE root_id=? AND status='active' AND relative_path IN ({placeholders})
        """,
        [root_id, *normalized],
    ).fetchall()
    by_path = {row["relative_path"]: row for row in rows}
    missing = [value for value in normalized if value not in by_path]
    unhashed = [
        value for value in normalized
        if value in by_path and (
            not by_path[value]["content_sha256"]
            or by_path[value]["content_sha256"].startswith("probe:")
        )
    ]
    if missing:
        raise ValueError(f"manifest candidates are not active in the indexed root: {missing[:10]}")
    if unhashed:
        raise ValueError(f"manifest candidates must be SHA-256 pinned: {unhashed[:10]}")
    candidate_bytes = sum(int(by_path[value]["byte_size"]) for value in normalized)
    if candidate_bytes > limits["max_candidate_bytes"]:
        raise ValueError("retrieval manifest candidate source bytes exceed declared limit")
    candidate_ids = [by_path[value]["file_id"] for value in normalized]
    # Keep the complete owner-selected corpus snapshot with every query.  File IDs
    # are durable occurrence identities, but are not content identities: a later
    # rescan can retain an ID while the bytes (or the relative location) change.
    # Evaluation must never quietly substitute those later bytes for the owner
    # labels that were attached to this manifest.
    candidate_snapshot = {
        by_path[value]["file_id"]: {
            "content_sha256": by_path[value]["content_sha256"],
            "relative_path": value,
        }
        for value in normalized
    }
    k_values = spec.get("k", [1, 3, 5])
    if not isinstance(k_values, list) or not k_values:
        raise ValueError("retrieval manifest k must be a non-empty list")
    ks = [_positive_int(value, name="k", maximum=limits["max_k"]) for value in k_values]
    if len(ks) != len(set(ks)):
        raise ValueError("retrieval manifest k values must be unique")

    prepared_queries = []
    total_query_bytes = 0
    for index, query in enumerate(queries):
        if not isinstance(query, dict) or not str(query.get("text", "")).strip():
            raise ValueError(f"retrieval query {index} requires text")
        text = str(query["text"]).strip()
        query_bytes = len(text.encode("utf-8"))
        if query_bytes > limits["max_query_bytes"]:
            raise ValueError(f"retrieval query {index} exceeds declared byte limit")
        total_query_bytes += query_bytes
        if total_query_bytes > limits["max_total_query_bytes"]:
            raise ValueError("retrieval manifest total query bytes exceed declared limit")
        relevant = query.get("relevant_paths")
        if not isinstance(relevant, dict) or not relevant:
            raise ValueError(f"retrieval query {index} requires graded relevant_paths")
        graded: dict[str, float] = {}
        for path_value, grade in relevant.items():
            relative = _relative(str(path_value))
            if relative not in by_path:
                raise ValueError(f"retrieval query {index} references a non-candidate path: {relative}")
            numeric = float(grade)
            if not math.isfinite(numeric) or numeric <= 0:
                raise ValueError("retrieval relevance grades must be finite and positive")
            graded[by_path[relative]["file_id"]] = numeric
        prepared_queries.append(
            {"split": str(query.get("split", "test")), "text": text, "graded": graded}
        )

    existing = ledger.connection.execute(
        "SELECT eval_set_id FROM eval_sets WHERE name=? AND version=?", (name, version)
    ).fetchone()
    if existing is not None:
        existing_input = ledger.connection.execute(
            "SELECT input_json FROM eval_items WHERE eval_set_id=? ORDER BY ordinal LIMIT 1",
            (existing["eval_set_id"],),
        ).fetchone()
        if existing_input is None:
            raise ValueError("existing retrieval evaluation has no items")
        existing_input_json = json.loads(existing_input["input_json"])
        if existing_input_json.get("candidate_snapshot") != candidate_snapshot:
            raise ValueError(
                f"evaluation set {name}@{version} already exists with a different candidate snapshot"
            )
        selection_id = existing_input_json.get("selection_id")
        if not isinstance(selection_id, str) or ledger.connection.execute(
            "SELECT 1 FROM selections WHERE selection_id=?", (selection_id,)
        ).fetchone() is None:
            raise ValueError("existing retrieval evaluation has no valid candidate selection")
        selection = {"selection_id": selection_id}
    else:
        selection = create_selection(
            ledger,
            file_ids=candidate_ids,
            root_id=root_id,
            query={
                "type": "retrieval-evaluation-manifest",
                "name": name,
                "version": version,
                "candidate_snapshot_hash": stable_hash(candidate_snapshot),
                "evidence_kind": evidence_kind,
            },
        )
    items = []
    for query in prepared_queries:
        items.append(
            {
                "split": query["split"],
                "input": {
                    "text": query["text"],
                    "candidate_file_ids": candidate_ids,
                    "candidate_snapshot": candidate_snapshot,
                    "root_id": root_id,
                    "selection_id": selection["selection_id"],
                },
                "annotation": {"relevant_file_ids": query["graded"]},
            }
        )
    evaluation = create_eval_set(
        ledger,
        {
            "name": name,
            "version": version,
            "task": "retrieval",
            "evidence_kind": evidence_kind,
            "description": str(spec.get("description", "")),
            "metrics": {"k": ks},
            "actor": str(spec.get("actor", "human")),
            "reason": str(spec.get("reason", "owner retrieval manifest import")),
            "items": items,
        },
    )
    return {
        **evaluation,
        "selection_id": selection["selection_id"],
        "candidate_count": len(candidate_ids),
        "candidate_source_bytes": candidate_bytes,
        "limits": limits,
    }
