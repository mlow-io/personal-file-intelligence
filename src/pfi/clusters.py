"""Bounded, versioned clustering over immutable selections and current ledger evidence.

This module intentionally keeps clustering derived and inspectable.  It never
opens source paths, invokes a provider, or writes a relationship, artifact, or
organization record.  The only durable writes are immutable cluster records.
"""

from __future__ import annotations

from array import array
from collections import defaultdict
import heapq
import json
import math
import platform
import random
import resource
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Iterable

from .contracts import validate_contract
from .db import Ledger
from .search import create_selection
from .summaries import _bounded, _decode_cursor
from .util import canonical_json, stable_hash, utc_now


CLUSTER_SCHEMA_VERSION = 1
_ALGORITHMS = {
    "exact_components", "near_components", "vector_communities",
    "vector_density", "vector_fixed_count", "late_fusion",
}
_VECTOR_KINDS = {"embedding.text", "embedding.text.segment", "embedding.visual"}
_MAX_SEGMENTS_PER_CLUSTER_FILE = 64


def _load_json(source: str | Path | dict[str, Any]) -> dict[str, Any]:
    if isinstance(source, dict):
        return source
    return json.loads(Path(source).expanduser().read_text(encoding="utf-8"))


def validate_cluster_spec(spec: dict[str, Any]) -> dict[str, Any]:
    """Validate and normalize the small, non-executable ClusterSpec boundary."""
    validate_contract("cluster-spec", spec)
    if spec.get("schema_version") != CLUSTER_SCHEMA_VERSION:
        raise ValueError(f"ClusterSpec schema_version must be {CLUSTER_SCHEMA_VERSION}")
    algorithm = spec["algorithm"]
    if algorithm not in _ALGORITHMS:
        raise ValueError(f"unsupported clustering algorithm: {algorithm}")
    signals = [dict(signal) for signal in spec["signals"]]
    kinds = [signal["kind"] for signal in signals]
    if len(set((kind, signal.get("release_id"), signal.get("vector_kind")) for kind, signal in zip(kinds, signals))) != len(signals):
        raise ValueError("ClusterSpec repeats a signal binding")
    for signal in signals:
        kind = signal["kind"]
        weight = float(signal.get("weight", 1.0))
        if weight <= 0:
            raise ValueError("cluster signal weights must be positive")
        signal["weight"] = weight
        if kind == "vector":
            if not isinstance(signal.get("release_id"), str) or not signal["release_id"]:
                raise ValueError("vector signals require a pinned release_id")
            if signal.get("vector_kind") not in _VECTOR_KINDS:
                raise ValueError("vector signals require a supported pinned embedding kind")
        elif "release_id" in signal or "vector_kind" in signal:
            raise ValueError(f"{kind} signal must not name a model release")
    if algorithm == "exact_components" and kinds != ["exact-content"]:
        raise ValueError("exact_components requires exactly one exact-content signal")
    if algorithm == "near_components" and kinds != ["near-visual"]:
        raise ValueError("near_components requires exactly one near-visual signal")
    if algorithm in {"vector_communities", "vector_density", "vector_fixed_count"}:
        if len(signals) != 1 or kinds != ["vector"]:
            raise ValueError(f"{algorithm} requires exactly one vector signal")
    if algorithm == "vector_fixed_count" and not spec.get("parameters", {}).get("approximate_category_count"):
        raise ValueError("vector_fixed_count requires approximate_category_count")
    if algorithm == "late_fusion" and len(signals) < 2:
        raise ValueError("late_fusion requires at least two independent signals")
    parameters = dict(spec.get("parameters", {}))
    parameters.setdefault("cosine_threshold", 0.70)
    parameters.setdefault("fusion_threshold", 0.70)
    parameters.setdefault("min_cluster_size", 2)
    parameters.setdefault("max_iterations", 20)
    parameters.setdefault("metadata_threshold", 0.50)
    limits = dict(spec["limits"])
    for name in ("max_items", "max_vector_bytes", "max_neighbors", "max_comparisons", "max_runtime_seconds", "max_candidate_configurations"):
        limits[name] = int(limits[name])
    normalized = {
        "schema_version": CLUSTER_SCHEMA_VERSION,
        "selection_id": str(spec["selection_id"]),
        "algorithm": algorithm,
        "signals": signals,
        "parameters": parameters,
        "outlier_policy": spec.get("outlier_policy", "noise"),
        "seed": int(spec.get("seed", 0)),
        "limits": limits,
    }
    # Keep the owner's stated intent with the immutable configuration. The
    # aliases accept early role-play payloads while persistence has one stable
    # vocabulary.
    if spec.get("objective"):
        normalized["objective"] = str(spec["objective"])
    granularity = spec.get("granularity_preference", spec.get("granularity"))
    if granularity:
        normalized["granularity_preference"] = str(granularity)
    signal_preferences = spec.get("signal_preferences", spec.get("signal_preference"))
    if signal_preferences:
        normalized["signal_preferences"] = sorted(str(value) for value in signal_preferences)
    ambiguity = spec.get("ambiguity_preference", spec.get("ambiguity_policy"))
    if ambiguity:
        normalized["ambiguity_preference"] = str(ambiguity)
    return normalized


def _selection_rows(ledger: Ledger, selection_id: str) -> tuple[Any, list[dict[str, Any]]]:
    selection = ledger.connection.execute(
        "SELECT * FROM selections WHERE selection_id=?", (selection_id,)
    ).fetchone()
    if selection is None:
        raise ValueError(f"unknown selection_id: {selection_id}")
    rows = [dict(row) for row in ledger.connection.execute(
        """
        SELECT si.ordinal, si.file_id, f.root_id, f.relative_path, f.content_sha256,
               f.status, f.byte_size, f.mtime_ns, f.mime_type, f.extension
        FROM selection_items si JOIN files f ON f.file_id=si.file_id
        WHERE si.selection_id=? ORDER BY si.ordinal, si.file_id
        """,
        (selection_id,),
    ).fetchall()]
    if len(rows) != selection["item_count"] or any(row["status"] != "active" for row in rows):
        raise ValueError("cluster input selection is no longer fully active; create a refreshed immutable selection")
    return selection, rows


def _release(ledger: Ledger, release_id: str) -> dict[str, Any]:
    row = ledger.connection.execute(
        "SELECT * FROM model_releases WHERE release_id=?", (release_id,)
    ).fetchone()
    if row is None:
        raise ValueError(f"unknown pinned model release: {release_id}")
    data = dict(row)
    try:
        data["config"] = json.loads(data["config_json"])
    except json.JSONDecodeError as exc:
        raise ValueError("model release has invalid pinned configuration") from exc
    if not data.get("provider_release_id") or not data["config"].get("provider_config_hash"):
        raise ValueError("model release does not pin provider release/configuration identity")
    return data


def _vector_binding(
    ledger: Ledger, rows: list[dict[str, Any]], signal: dict[str, Any], max_vector_bytes: int,
) -> tuple[dict[str, array], dict[str, Any]]:
    if signal["vector_kind"] == "embedding.text.segment":
        return _segment_vector_binding(ledger, rows, signal, max_vector_bytes)
    release = _release(ledger, signal["release_id"])
    file_ids = [row["file_id"] for row in rows]
    placeholders = ",".join("?" for _ in file_ids)
    params: list[Any] = [
        signal["vector_kind"], release["provider_id"], release["model_id"], release["revision"],
        release["provider_release_id"], release["config"]["provider_config_hash"], *file_ids,
    ]
    result_rows = ledger.connection.execute(
        f"""
        SELECT a.file_id, a.artifact_id, a.input_hash, a.content_sha256,
               v.dims, v.dtype, v.normalization, v.vector_blob
        FROM vector_artifacts v JOIN artifacts a ON a.artifact_id=v.artifact_id
        WHERE a.kind=? AND a.provider=? AND a.model=? AND a.version=?
          AND a.provider_release_id=? AND a.config_hash=? AND a.status='completed'
          AND a.file_id IN ({placeholders})
          AND a.artifact_id=(
              SELECT a2.artifact_id FROM artifacts a2
              WHERE a2.file_id=a.file_id AND a2.kind=a.kind AND a2.provider=a.provider
                AND a2.model=a.model AND a2.version=a.version
                AND a2.provider_release_id=a.provider_release_id AND a2.config_hash=a.config_hash
                AND a2.status='completed'
              ORDER BY a2.created_at DESC, a2.artifact_id DESC LIMIT 1
          )
        """,
        params,
    ).fetchall()
    current_sha = {row["file_id"]: row["content_sha256"] for row in rows}
    vectors: dict[str, array] = {}
    artifacts: list[dict[str, Any]] = []
    byte_count = 0
    dimensions: int | None = None
    for raw in result_rows:
        row = dict(raw)
        if not current_sha[row["file_id"]] or row["input_hash"] != current_sha[row["file_id"]] or row["content_sha256"] != current_sha[row["file_id"]]:
            continue
        vector = array("f")
        vector.frombytes(row["vector_blob"])
        if row["dtype"] != "float32" or row["normalization"] != "l2":
            raise ValueError("pinned cluster vectors must be normalized float32 embeddings")
        if len(vector) != row["dims"] or len(row["vector_blob"]) != row["dims"] * 4:
            raise ValueError("stored vector dimensions do not match its declared dimensions")
        norm = math.sqrt(math.fsum(value * value for value in vector))
        if not math.isfinite(norm) or not math.isclose(norm, 1.0, rel_tol=1e-4, abs_tol=1e-4):
            raise ValueError("pinned cluster vectors must have finite l2-normalized values")
        if dimensions is None:
            dimensions = row["dims"]
        elif dimensions != row["dims"]:
            raise ValueError("pinned vector release contains incompatible dimensions")
        byte_count += len(row["vector_blob"])
        if byte_count > max_vector_bytes:
            raise ValueError(f"cluster vector bytes exceed explicit limit {max_vector_bytes}")
        vectors[row["file_id"]] = vector
        artifacts.append({"file_id": row["file_id"], "artifact_id": row["artifact_id"], "input_hash": row["input_hash"]})
    missing = sorted(set(file_ids) - set(vectors))
    return vectors, {
        "kind": "vector", "release_id": release["release_id"], "release_hash": release["release_hash"],
        "vector_kind": signal["vector_kind"], "dimensions": dimensions,
        "vector_bytes": byte_count, "aggregation": {"kind": "identity"},
        "artifact_inputs": sorted(artifacts, key=lambda item: item["file_id"]),
        "missing_file_ids": missing,
    }


def _segment_vector_binding(
    ledger: Ledger, rows: list[dict[str, Any]], signal: dict[str, Any], max_vector_bytes: int,
) -> tuple[dict[str, array], dict[str, Any]]:
    """Build bounded file centroids from current, pinned segment vectors.

    Segment vectors remain the only stored representation.  The temporary
    centroid is a deterministic l2-normalized mean used solely to generate
    this cluster run's neighbors.
    """
    release = _release(ledger, signal["release_id"])
    file_ids = [row["file_id"] for row in rows]
    placeholders = ",".join("?" for _ in file_ids)
    params: list[Any] = [
        "embedding.text.segment", release["provider_id"], release["model_id"], release["revision"],
        release["provider_release_id"], release["config"]["provider_config_hash"], *file_ids,
    ]
    result_rows = ledger.connection.execute(
        f"""
        SELECT a.file_id, a.artifact_id, a.input_hash, a.content_sha256,
               sv.segment_vector_id, sv.ordinal, sv.source_kind,
               sv.character_start, sv.character_end, sv.text_sha256, sv.token_count,
               sv.dims, sv.dtype, sv.normalization, sv.vector_blob
        FROM segment_vector_artifacts sv JOIN artifacts a ON a.artifact_id=sv.artifact_id
        WHERE a.kind=? AND a.provider=? AND a.model=? AND a.version=?
          AND a.provider_release_id=? AND a.config_hash=? AND a.status='completed'
          AND a.file_id IN ({placeholders})
          AND a.input_hash=(SELECT f.content_sha256 FROM files f WHERE f.file_id=a.file_id)
          AND a.content_sha256=(SELECT f.content_sha256 FROM files f WHERE f.file_id=a.file_id)
          AND a.artifact_id=(
              SELECT a2.artifact_id FROM artifacts a2
              WHERE a2.file_id=a.file_id AND a2.kind=a.kind AND a2.provider=a.provider
                AND a2.model=a.model AND a2.version=a.version
                AND a2.provider_release_id=a.provider_release_id AND a2.config_hash=a.config_hash
                AND a2.status='completed'
                AND a2.input_hash=(SELECT f2.content_sha256 FROM files f2 WHERE f2.file_id=a2.file_id)
                AND a2.content_sha256=(SELECT f2.content_sha256 FROM files f2 WHERE f2.file_id=a2.file_id)
              ORDER BY a2.created_at DESC, a2.artifact_id DESC LIMIT 1
          )
        ORDER BY a.file_id, a.artifact_id, sv.ordinal
        """,
        params,
    ).fetchall()
    current_sha = {row["file_id"]: row["content_sha256"] for row in rows}
    sums: dict[str, list[float]] = {}
    artifact_inputs: dict[str, dict[str, Any]] = {}
    segment_counts: dict[str, int] = defaultdict(int)
    byte_count = 0
    dimensions: int | None = None
    for raw in result_rows:
        row = dict(raw)
        if not current_sha[row["file_id"]] or row["input_hash"] != current_sha[row["file_id"]] or row["content_sha256"] != current_sha[row["file_id"]]:
            continue
        if row["dtype"] != "float32" or row["normalization"] != "l2":
            raise ValueError("pinned cluster segment vectors must be normalized float32 embeddings")
        vector = array("f")
        vector.frombytes(row["vector_blob"])
        if len(vector) != row["dims"] or len(row["vector_blob"]) != row["dims"] * 4:
            raise ValueError("stored segment vector dimensions do not match their declared dimensions")
        norm = math.sqrt(math.fsum(value * value for value in vector))
        if not math.isfinite(norm) or not math.isclose(norm, 1.0, rel_tol=1e-4, abs_tol=1e-4):
            raise ValueError("pinned cluster segment vectors must have finite l2-normalized values")
        if dimensions is None:
            dimensions = row["dims"]
        elif dimensions != row["dims"]:
            raise ValueError("pinned segment vector release contains incompatible dimensions")
        segment_counts[row["file_id"]] += 1
        if segment_counts[row["file_id"]] > _MAX_SEGMENTS_PER_CLUSTER_FILE:
            raise ValueError(f"cluster segment aggregation exceeds {_MAX_SEGMENTS_PER_CLUSTER_FILE} segments for one file")
        byte_count += len(row["vector_blob"])
        if byte_count > max_vector_bytes:
            raise ValueError(f"cluster vector bytes exceed explicit limit {max_vector_bytes}")
        values = sums.setdefault(row["file_id"], [0.0] * row["dims"])
        for index, value in enumerate(vector):
            values[index] += value
        entry = artifact_inputs.setdefault(
            row["file_id"],
            {"file_id": row["file_id"], "artifact_id": row["artifact_id"], "input_hash": row["input_hash"], "segment_inputs": []},
        )
        entry["segment_inputs"].append({
            "segment_vector_id": row["segment_vector_id"], "ordinal": row["ordinal"],
            "source_kind": row["source_kind"], "character_start": row["character_start"],
            "character_end": row["character_end"], "text_sha256": row["text_sha256"],
            "token_count": row["token_count"],
        })
    vectors: dict[str, array] = {}
    for file_id, values in sums.items():
        norm = math.sqrt(math.fsum(value * value for value in values))
        if not math.isfinite(norm) or norm == 0.0:
            raise ValueError("segment vectors for one file cannot form a finite non-zero centroid")
        vectors[file_id] = array("f", (value / norm for value in values))
    missing = sorted(set(file_ids) - set(vectors))
    return vectors, {
        "kind": "vector", "release_id": release["release_id"], "release_hash": release["release_hash"],
        "vector_kind": signal["vector_kind"], "dimensions": dimensions, "vector_bytes": byte_count,
        "segment_count": sum(segment_counts.values()),
        "aggregation": {"kind": "l2_normalized_mean_centroid", "max_segments_per_file": _MAX_SEGMENTS_PER_CLUSTER_FILE},
        "artifact_inputs": [artifact_inputs[file_id] for file_id in sorted(artifact_inputs)],
        "missing_file_ids": missing,
    }


def _check_deadline(deadline: float) -> None:
    if time.monotonic() > deadline:
        raise ValueError("cluster runtime exceeded its explicit limit before persistence")


def _process_peak_rss_bytes() -> int:
    """Return the platform-normalized process peak RSS for reproducibility records."""
    peak = int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    return peak if sys.platform == "darwin" else peak * 1024


def _edge_key(left: str, right: str) -> tuple[str, str]:
    return (left, right) if left < right else (right, left)


def _put_edge(edges: dict[tuple[str, str], dict[str, float]], left: str, right: str, signal: str, score: float) -> None:
    if left == right:
        return
    edges.setdefault(_edge_key(left, right), {})[signal] = max(0.0, min(1.0, float(score)))


def _exact_edges(rows: list[dict[str, Any]], edges: dict[tuple[str, str], dict[str, float]]) -> dict[str, list[str]]:
    groups: dict[str, list[str]] = defaultdict(list)
    for row in rows:
        # Only a verified full SHA-256 is exact content identity; probe keys
        # remain heuristic and must never form an exact-content edge.
        if row["content_sha256"] and not row["content_sha256"].startswith("probe:"):
            groups[row["content_sha256"]].append(row["file_id"])
    for members in groups.values():
        members.sort()
        for member in members[1:]:
            _put_edge(edges, members[0], member, "exact-content", 1.0)
    return {key: value for key, value in groups.items() if len(value) > 1}


def _near_edges(
    ledger: Ledger, file_ids: list[str], edges: dict[tuple[str, str], dict[str, float]], *, remaining: int,
) -> tuple[list[dict[str, Any]], int]:
    values = set(file_ids)
    placeholders = ",".join("?" for _ in values)
    rows = ledger.connection.execute(
        f"""
        SELECT * FROM relationships
        WHERE relation_type='near-visual-duplicate-of' AND authority='inferred'
          AND review_status!='rejected'
          AND source_file_id IN ({placeholders}) AND target_file_id IN ({placeholders})
        ORDER BY relationship_id
        """,
        [*sorted(values), *sorted(values)],
    ).fetchall()
    if len(rows) > remaining:
        raise ValueError(
            f"near-visual clustering has {len(rows)} current relationship candidates above the remaining explicit budget {remaining}"
        )
    bindings: list[dict[str, Any]] = []
    accepted = 0
    for raw in rows:
        row = dict(raw)
        payload = json.loads(row["payload_json"])
        artifact_pairs = (
            (payload.get("source_artifact_id"), row["source_file_id"]),
            (payload.get("target_artifact_id"), row["target_file_id"]),
        )
        current = True
        for artifact_id, file_id in artifact_pairs:
            artifact = ledger.connection.execute(
                """
                SELECT a.artifact_id FROM artifacts a JOIN files f ON f.file_id=a.file_id
                WHERE a.artifact_id=? AND a.file_id=? AND a.kind='media.perceptual-hash'
                  AND a.status='completed' AND f.status='active' AND f.content_sha256 IS NOT NULL
                  AND a.input_hash=f.content_sha256 AND a.content_sha256=f.content_sha256
                """,
                (artifact_id, file_id),
            ).fetchone()
            if artifact is None:
                current = False
                break
        if not current:
            continue
        distances = [value for key, value in payload.items() if key in {"phash_distance", "dhash_distance"} and isinstance(value, (int, float))]
        score = float(row["confidence"] if row["confidence"] is not None else (1.0 - (max(distances) / 64.0) if distances else 0.5))
        _put_edge(edges, row["source_file_id"], row["target_file_id"], "near-visual", score)
        bindings.append({
            "relationship_id": row["relationship_id"], "payload_hash": stable_hash(payload),
            "confidence": row["confidence"], "source_artifact_id": payload.get("source_artifact_id"),
            "target_artifact_id": payload.get("target_artifact_id"),
        })
        accepted += 1
    return bindings, accepted


def _metadata_tokens(path: str) -> set[str]:
    stem = Path(path).stem.lower()
    token = ""
    tokens: set[str] = set()
    for char in stem:
        if char.isalnum():
            token += char
        else:
            if len(token) > 1:
                tokens.add(token)
            token = ""
    if len(token) > 1:
        tokens.add(token)
    return tokens


def _metadata_or_temporal_edges(
    rows: list[dict[str, Any]], *, kind: str, threshold: float, window_seconds: int,
    edges: dict[tuple[str, str], dict[str, float]], remaining: int, deadline: float,
) -> int:
    needed = len(rows) * (len(rows) - 1) // 2
    if needed > remaining:
        raise ValueError(f"{kind} clustering requires {needed} comparisons above the remaining explicit budget {remaining}")
    comparisons = 0
    metadata = {row["file_id"]: _metadata_tokens(row["relative_path"]) for row in rows}
    for left_index, left in enumerate(rows):
        for right in rows[left_index + 1:]:
            comparisons += 1
            if comparisons % 1024 == 0:
                _check_deadline(deadline)
            if kind == "metadata":
                union = metadata[left["file_id"]] | metadata[right["file_id"]]
                score = len(metadata[left["file_id"]] & metadata[right["file_id"]]) / len(union) if union else 0.0
            else:
                distance_seconds = abs(int(left["mtime_ns"]) - int(right["mtime_ns"])) / 1_000_000_000
                score = max(0.0, 1.0 - distance_seconds / window_seconds)
            if score >= threshold:
                _put_edge(edges, left["file_id"], right["file_id"], kind, score)
    return comparisons


def _vector_edges(
    vectors: dict[str, array], *, threshold: float, max_neighbors: int, remaining: int,
    deadline: float,
) -> tuple[dict[tuple[str, str], float], int]:
    identifiers = sorted(vectors)
    needed = len(identifiers) * (len(identifiers) - 1) // 2
    if needed > remaining:
        raise ValueError(f"vector neighbor generation requires {needed} comparisons above the remaining explicit budget {remaining}")
    heaps: dict[str, list[tuple[float, str]]] = {file_id: [] for file_id in identifiers}
    comparisons = 0
    # Fixed blocks bound loop-local bookkeeping without materializing a matrix.
    block_size = 128
    for start in range(0, len(identifiers), block_size):
        for left_index in range(start, min(start + block_size, len(identifiers))):
            left_id = identifiers[left_index]
            for right_index in range(left_index + 1, len(identifiers)):
                comparisons += 1
                if comparisons % 1024 == 0:
                    _check_deadline(deadline)
                right_id = identifiers[right_index]
                score = math.fsum(a * b for a, b in zip(vectors[left_id], vectors[right_id], strict=True))
                if score < threshold:
                    continue
                for owner, other in ((left_id, right_id), (right_id, left_id)):
                    heap = heaps[owner]
                    entry = (score, other)
                    if len(heap) < max_neighbors:
                        heapq.heappush(heap, entry)
                    elif entry > heap[0]:
                        heapq.heapreplace(heap, entry)
    selected: dict[tuple[str, str], float] = {}
    for left, heap in heaps.items():
        for score, right in heap:
            key = _edge_key(left, right)
            selected[key] = max(selected.get(key, -1.0), score)
    return selected, comparisons


class _UnionFind:
    def __init__(self, values: Iterable[str]):
        self.parent = {value: value for value in values}

    def find(self, value: str) -> str:
        while self.parent[value] != value:
            self.parent[value] = self.parent[self.parent[value]]
            value = self.parent[value]
        return value

    def union(self, left: str, right: str) -> None:
        left_root, right_root = self.find(left), self.find(right)
        if left_root != right_root:
            if left_root < right_root:
                self.parent[right_root] = left_root
            else:
                self.parent[left_root] = right_root

    def components(self) -> list[list[str]]:
        groups: dict[str, list[str]] = defaultdict(list)
        for value in self.parent:
            groups[self.find(value)].append(value)
        return sorted((sorted(group) for group in groups.values()), key=lambda group: (group[0], len(group)))


def _components(file_ids: list[str], edges: dict[tuple[str, str], dict[str, float]], *, threshold: float) -> list[list[str]]:
    union = _UnionFind(file_ids)
    for (left, right), signal_scores in edges.items():
        if max(signal_scores.values()) >= threshold:
            union.union(left, right)
    return union.components()


def _kmeans_groups(
    vectors: dict[str, array], *, category_count: int, seed: int, iterations: int,
    remaining: int, deadline: float,
) -> tuple[list[list[str]], dict[str, float], int]:
    identifiers = sorted(vectors)
    if category_count > len(identifiers):
        raise ValueError("approximate_category_count cannot exceed available vector evidence")
    required = len(identifiers) * category_count * iterations
    if required > remaining:
        raise ValueError(f"fixed-count clustering requires {required} comparisons above the explicit budget {remaining}")
    randomizer = random.Random(seed)
    initial = list(identifiers)
    randomizer.shuffle(initial)
    centroids = [[float(value) for value in vectors[file_id]] for file_id in initial[:category_count]]
    assignments: dict[str, int] = {}
    comparisons = 0
    for _ in range(iterations):
        changed = False
        buckets: list[list[str]] = [[] for _ in range(category_count)]
        for file_id in identifiers:
            scores = []
            for centroid in centroids:
                comparisons += 1
                scores.append(math.fsum(left * right for left, right in zip(vectors[file_id], centroid, strict=True)))
            choice = max(range(category_count), key=lambda index: (scores[index], -index))
            changed = changed or assignments.get(file_id) != choice
            assignments[file_id] = choice
            buckets[choice].append(file_id)
        for index, bucket in enumerate(buckets):
            if not bucket:
                continue
            values = [0.0] * len(centroids[index])
            for file_id in bucket:
                for dimension, value in enumerate(vectors[file_id]):
                    values[dimension] += value
            norm = math.sqrt(math.fsum(value * value for value in values))
            centroids[index] = [value / norm for value in values] if norm else values
        _check_deadline(deadline)
        if not changed:
            break
    confidence = {
        file_id: max(0.0, min(1.0, math.fsum(left * right for left, right in zip(vectors[file_id], centroids[assignments[file_id]], strict=True))))
        for file_id in identifiers
    }
    return [sorted(bucket) for bucket in buckets if bucket], confidence, comparisons


def _group_result(
    file_ids: list[str], components: list[list[str]], *, edges: dict[tuple[str, str], dict[str, float]],
    exact_groups: dict[str, list[str]], outlier_policy: str, explicit_confidence: dict[str, float] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    exact_sets = {frozenset(values) for values in exact_groups.values()}
    group_rows: list[dict[str, Any]] = []
    members: dict[str, dict[str, Any]] = {}
    ordinal = 0
    for component in components:
        if len(component) == 1 and outlier_policy == "noise":
            file_id = component[0]
            members[file_id] = {"state": "noise", "group_ordinal": None, "confidence": 0.0, "signals": {}, "reason": "no sufficient cluster edge"}
            continue
        kind = "exact" if frozenset(component) in exact_sets else "inferred"
        group_rows.append({"ordinal": ordinal, "members": component, "group_kind": kind})
        for file_id in component:
            incident = [scores for (left, right), scores in edges.items() if file_id in {left, right} and left in component and right in component]
            signals: dict[str, float] = {}
            for scores in incident:
                for name, score in scores.items():
                    signals[name] = max(signals.get(name, 0.0), score)
            confidence = explicit_confidence.get(file_id) if explicit_confidence else None
            if confidence is None:
                confidence = 1.0 if kind == "exact" else (sum(max(scores.values()) for scores in incident) / len(incident) if incident else 0.0)
            members[file_id] = {
                "state": "member", "group_ordinal": ordinal, "confidence": max(0.0, min(1.0, confidence)),
                "signals": signals, "reason": "exact content identity" if kind == "exact" else "bounded evidence-neighbor community",
            }
        ordinal += 1
    for file_id in file_ids:
        members.setdefault(file_id, {"state": "noise", "group_ordinal": None, "confidence": 0.0, "signals": {}, "reason": "no compatible evidence"})
    return group_rows, members


def _validation(
    rows: list[dict[str, Any]], group_rows: list[dict[str, Any]], memberships: dict[str, dict[str, Any]],
    edges: dict[tuple[str, str], dict[str, float]], exact_groups: dict[str, list[str]],
    near_count: int, vector_bindings: list[dict[str, Any]] | None,
) -> dict[str, dict[str, Any]]:
    vector_bindings = vector_bindings or []
    total = len(rows)
    clustered = sum(1 for item in memberships.values() if item["state"] == "member")
    confidences = [item["confidence"] for item in memberships.values() if item["state"] == "member"]
    group_by_file = {file_id: item.get("group_ordinal") for file_id, item in memberships.items()}
    exact_pairs = [pair for values in exact_groups.values() for pair in zip(sorted(values), sorted(values)[1:])]
    exact_consistent = sum(group_by_file[left] is not None and group_by_file[left] == group_by_file[right] for left, right in exact_pairs)
    near_pairs = [pair for pair, scores in edges.items() if "near-visual" in scores]
    near_consistent = sum(group_by_file[left] is not None and group_by_file[left] == group_by_file[right] for left, right in near_pairs)
    cross_scores = [max(scores.values()) for (left, right), scores in edges.items() if group_by_file.get(left) != group_by_file.get(right)]
    intra_scores = [max(scores.values()) for (left, right), scores in edges.items() if group_by_file.get(left) is not None and group_by_file.get(left) == group_by_file.get(right)]
    vector_missing = sum(len(binding["missing_file_ids"]) for binding in vector_bindings)
    return {
        "clustered_coverage": {"applicability": "applicable", "value": clustered / total if total else 0.0, "details": {"clustered": clustered, "total": total}},
        "noise_rate": {"applicability": "applicable", "value": (total - clustered) / total if total else 0.0, "details": {"noise": total - clustered}},
        "cluster_size_distribution": {"applicability": "applicable", "value": None, "details": {"sizes": sorted([len(group["members"]) for group in group_rows], reverse=True)}},
        "cohesion": {"applicability": "applicable" if intra_scores else "insufficient-evidence", "value": sum(intra_scores) / len(intra_scores) if intra_scores else None, "details": {"edge_count": len(intra_scores), "membership_mean": sum(confidences) / len(confidences) if confidences else None}},
        "separation": {"applicability": "applicable" if cross_scores else "insufficient-evidence", "value": 1.0 - (sum(cross_scores) / len(cross_scores)) if cross_scores else None, "details": {"cross_edge_count": len(cross_scores)}},
        "configuration_stability": {"applicability": "inapplicable", "value": None, "details": {"reason": "requires a separately declared comparable rerun"}},
        "exact_duplicate_consistency": {"applicability": "applicable" if exact_pairs else "inapplicable", "value": exact_consistent / len(exact_pairs) if exact_pairs else None, "details": {"pair_count": len(exact_pairs)}},
        "near_duplicate_consistency": {"applicability": "applicable" if near_pairs else "inapplicable", "value": near_consistent / len(near_pairs) if near_pairs else None, "details": {"pair_count": len(near_pairs)}},
        "exemplar_member_consistency": {"applicability": "applicable" if confidences else "insufficient-evidence", "value": sum(confidences) / len(confidences) if confidences else None, "details": {"member_count": len(confidences)}},
        "ambiguous_membership_rate": {"applicability": "applicable", "value": sum(value < 0.60 for value in confidences) / len(confidences) if confidences else 0.0, "details": {"threshold": 0.60}},
        "evidence_availability": {"applicability": "applicable", "value": max(0.0, (total - vector_missing) / total) if vector_bindings and total else (1.0 if total else 0.0), "details": {"vector_missing": vector_missing, "vector_signal_count": len(vector_bindings), "total": total}},
    }


def _persist_run(
    ledger: Ledger, *, selection: Any, spec: dict[str, Any], input_hash: str, signal_bindings: dict[str, Any],
    group_rows: list[dict[str, Any]], memberships: dict[str, dict[str, Any]], validation: dict[str, dict[str, Any]],
    measurements: dict[str, Any], base_cluster_run_id: str | None = None,
) -> dict[str, Any]:
    spec_hash = stable_hash(spec)
    existing = ledger.connection.execute(
        "SELECT * FROM cluster_runs WHERE selection_id=? AND spec_hash=? AND input_hash=? AND state='completed'",
        (selection["selection_id"], spec_hash, input_hash),
    ).fetchone()
    if existing:
        return {"cluster_run_id": existing["cluster_run_id"], "reused": True, "state": "completed", "summary": _run_summary(ledger, existing["cluster_run_id"])}
    run_id = str(uuid.uuid4())
    created = utc_now()
    group_ids = {group["ordinal"]: str(uuid.uuid4()) for group in group_rows}
    file_paths = {row["file_id"]: row["relative_path"] for row in ledger.connection.execute(
        "SELECT f.file_id, f.relative_path FROM selection_items si JOIN files f ON f.file_id=si.file_id WHERE si.selection_id=?",
        (selection["selection_id"],),
    )}
    group_by_ordinal = {group["ordinal"]: group for group in group_rows}
    # Add deterministic representative and boundary handles without persisting file text.
    for ordinal, group in group_by_ordinal.items():
        ordered = sorted(group["members"], key=lambda file_id: (-memberships[file_id]["confidence"], file_paths.get(file_id, ""), file_id))
        boundary = sorted(group["members"], key=lambda file_id: (memberships[file_id]["confidence"], file_paths.get(file_id, ""), file_id))[:3]
        group["exemplar_file_id"] = ordered[0] if ordered else None
        group["payload"] = {
            "representative_file_ids": ordered[:3], "boundary_file_ids": boundary,
            "nearest_group_ordinals": group.get("nearest_group_ordinals", []),
            "member_file_ids_truncated": max(0, len(group["members"]) - 3),
            "derived_label": group.get("derived_label"),
            "base_interpretations": group.get("base_interpretations", []),
        }
    clustered = sum(item["state"] == "member" for item in memberships.values())
    validation_json = {metric: {"applicability": item["applicability"], "value": item["value"], "details": item["details"]} for metric, item in validation.items()}
    with ledger.transaction() as connection:
        connection.execute(
            """
            INSERT INTO cluster_runs(cluster_run_id, selection_id, base_cluster_run_id, schema_version, algorithm,
                spec_json, spec_hash, input_hash, signal_bindings_json, state, item_count, clustered_item_count,
                noise_item_count, group_count, measurements_json, validation_json, created_at, completed_at, error)
            VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, 'completed', ?, ?, ?, ?, ?, ?, ?, ?, NULL)
            """,
            (run_id, selection["selection_id"], base_cluster_run_id, CLUSTER_SCHEMA_VERSION, spec["algorithm"],
             canonical_json(spec), spec_hash, input_hash, canonical_json(signal_bindings), len(memberships), clustered,
             len(memberships) - clustered, len(group_rows), canonical_json(measurements), canonical_json(validation_json), created, created),
        )
        for group in group_rows:
            connection.execute(
                """
                INSERT INTO cluster_groups(cluster_group_id, cluster_run_id, ordinal, group_kind, member_count,
                    cohesion, exemplar_file_id, payload_json, created_at)
                VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (group_ids[group["ordinal"]], run_id, group["ordinal"], group["group_kind"], len(group["members"]),
                 group.get("cohesion", sum(memberships[file_id]["confidence"] for file_id in group["members"]) / len(group["members"]) if group["members"] else None),
                 group["exemplar_file_id"], canonical_json(group["payload"]), created),
            )
        for file_id, member in sorted(memberships.items()):
            group_id = group_ids.get(member["group_ordinal"])
            connection.execute(
                """
                INSERT INTO cluster_memberships(cluster_membership_id, cluster_run_id, cluster_group_id, file_id,
                    state, confidence, signals_json, explanation_json, created_at)
                VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (str(uuid.uuid4()), run_id, group_id, file_id, member["state"], member["confidence"],
                 canonical_json(member["signals"]), canonical_json({"reason": member["reason"]}), created),
            )
        for metric, value in validation.items():
            connection.execute(
                """INSERT INTO cluster_validations(cluster_validation_id, cluster_run_id, metric, applicability, value, details_json, created_at)
                   VALUES(?, ?, ?, ?, ?, ?, ?)""",
                (str(uuid.uuid4()), run_id, metric, value["applicability"], value["value"], canonical_json(value["details"]), created),
            )
    return {"cluster_run_id": run_id, "reused": False, "state": "completed", "summary": _run_summary(ledger, run_id)}


def run_cluster(ledger: Ledger, source: str | Path | dict[str, Any]) -> dict[str, Any]:
    spec = validate_cluster_spec(_load_json(source))
    selection, rows = _selection_rows(ledger, spec["selection_id"])
    limits = spec["limits"]
    if len(rows) > limits["max_items"]:
        raise ValueError(f"cluster selection has {len(rows)} items above explicit limit {limits['max_items']}")
    started = time.monotonic()
    deadline = started + limits["max_runtime_seconds"]
    edges: dict[tuple[str, str], dict[str, float]] = {}
    exact_groups: dict[str, list[str]] = {}
    bindings: dict[str, Any] = {"selection_snapshot_hash": selection["snapshot_hash"], "signals": []}
    vector_bindings: list[dict[str, Any]] = []
    vector_signal_values: list[tuple[str, dict[str, array], dict[str, Any]]] = []
    comparisons = 0
    for signal in spec["signals"]:
        kind = signal["kind"]
        if kind == "exact-content":
            exact_groups = _exact_edges(rows, edges)
            bindings["signals"].append({"kind": kind, "content_hash_groups": sorted((digest, sorted(values)) for digest, values in exact_groups.items())})
        elif kind == "near-visual":
            relationships, used = _near_edges(
                ledger, [row["file_id"] for row in rows], edges,
                remaining=limits["max_comparisons"] - comparisons,
            )
            comparisons += used
            bindings["signals"].append({"kind": kind, "relationships": relationships})
        elif kind == "vector":
            consumed_vector_bytes = sum(binding["vector_bytes"] for binding in vector_bindings)
            values, binding = _vector_binding(
                ledger, rows, signal, limits["max_vector_bytes"] - consumed_vector_bytes,
            )
            signal_name = "vector" if spec["algorithm"] != "late_fusion" else f"vector:{len(vector_bindings)}"
            binding["signal_name"] = signal_name
            vector_bindings.append(binding)
            vector_signal_values.append((signal_name, values, binding))
            bindings["signals"].append(binding)
        elif kind in {"metadata", "temporal"}:
            threshold = float(signal.get("threshold", spec["parameters"]["metadata_threshold"] if kind == "metadata" else 0.50))
            used = _metadata_or_temporal_edges(
                rows, kind=kind, threshold=threshold, window_seconds=int(signal.get("window_seconds", 30 * 86400)),
                edges=edges, remaining=limits["max_comparisons"] - comparisons, deadline=deadline,
            )
            comparisons += used
            bindings["signals"].append({"kind": kind, "threshold": threshold, "comparisons": used})
        _check_deadline(deadline)
    if vector_signal_values and spec["algorithm"] != "vector_fixed_count":
        for signal_name, values, _ in vector_signal_values:
            vector_edges, used = _vector_edges(
                values, threshold=float(spec["parameters"]["cosine_threshold"]), max_neighbors=limits["max_neighbors"],
                remaining=limits["max_comparisons"] - comparisons, deadline=deadline,
            )
            comparisons += used
            for (left, right), score in vector_edges.items():
                _put_edge(edges, left, right, signal_name, score)
    if spec["algorithm"] == "vector_fixed_count":
        vectors = vector_signal_values[0][1]
        components, explicit_confidence, used = _kmeans_groups(
            vectors, category_count=int(spec["parameters"]["approximate_category_count"]), seed=spec["seed"],
            iterations=int(spec["parameters"]["max_iterations"]), remaining=limits["max_comparisons"] - comparisons, deadline=deadline,
        )
        comparisons += used
    else:
        if spec["algorithm"] == "late_fusion":
            weighted: dict[tuple[str, str], dict[str, float]] = {}
            weights = {
                ("vector" if spec["algorithm"] != "late_fusion" else f"vector:{sum(1 for prior in spec["signals"][:index] if prior["kind"] == "vector")}") if signal["kind"] == "vector" else signal["kind"]: signal["weight"]
                for index, signal in enumerate(spec["signals"])
            }
            total_weight = sum(weights.values())
            for pair, scores in edges.items():
                value = sum(weights.get(name, 0.0) * score for name, score in scores.items()) / total_weight
                if value >= float(spec["parameters"]["fusion_threshold"]):
                    weighted[pair] = {"late-fusion": value, **scores}
            components = _components([row["file_id"] for row in rows], weighted, threshold=float(spec["parameters"]["fusion_threshold"]))
            edges = weighted
        else:
            threshold = 1.0 if spec["algorithm"] == "exact_components" else (0.0 if spec["algorithm"] == "near_components" else float(spec["parameters"]["cosine_threshold"]))
            components = _components([row["file_id"] for row in rows], edges, threshold=threshold)
        explicit_confidence = None
    if spec["algorithm"] == "vector_density":
        minimum = int(spec["parameters"]["min_cluster_size"])
        components = [component for component in components if len(component) >= minimum] + [[file_id] for component in components if len(component) < minimum for file_id in component]
    _check_deadline(deadline)
    group_rows, memberships = _group_result(
        [row["file_id"] for row in rows], components, edges=edges, exact_groups=exact_groups,
        outlier_policy=spec["outlier_policy"], explicit_confidence=explicit_confidence,
    )
    nearest_scores: dict[int, dict[int, float]] = defaultdict(dict)
    for (left, right), scores in edges.items():
        left_group = memberships[left]["group_ordinal"]
        right_group = memberships[right]["group_ordinal"]
        if left_group is None or right_group is None or left_group == right_group:
            continue
        score = max(scores.values())
        nearest_scores[left_group][right_group] = max(nearest_scores[left_group].get(right_group, 0.0), score)
        nearest_scores[right_group][left_group] = max(nearest_scores[right_group].get(left_group, 0.0), score)
    for group in group_rows:
        group["nearest_group_ordinals"] = [
            ordinal for ordinal, _ in sorted(
                nearest_scores.get(group["ordinal"], {}).items(), key=lambda item: (-item[1], item[0])
            )[:3]
        ]
    validation = _validation(rows, group_rows, memberships, edges, exact_groups, sum("near-visual" in scores for scores in edges.values()), vector_bindings)
    measurements = {
        "algorithm": spec["algorithm"], "seed": spec["seed"],
        "runtime": {"engine": "python-standard-library", "implementation": platform.python_implementation(), "version": platform.python_version()},
        "candidate_count": len(rows), "edge_count": len(edges), "comparisons": comparisons,
        "vector_bytes_read": sum(binding["vector_bytes"] for binding in vector_bindings),
        "dimensions": [binding["dimensions"] for binding in vector_bindings],
        "vector_aggregations": [binding["aggregation"] for binding in vector_bindings],
        "segment_vector_count": sum(int(binding.get("segment_count", 0)) for binding in vector_bindings),
        "peak_working_set_estimate_bytes": sum(binding["vector_bytes"] for binding in vector_bindings) + len(edges) * 160,
        "process_peak_rss_bytes": _process_peak_rss_bytes(),
        "latency_ms": (time.monotonic() - started) * 1000,
        "neighbor_strategy": "blockwise-cosine-top-k" if vector_signal_values else "ledger-relationship/components",
    }
    input_hash = stable_hash({"selection_snapshot_hash": selection["snapshot_hash"], "signal_bindings": bindings})
    return _persist_run(
        ledger, selection=selection, spec=spec, input_hash=input_hash, signal_bindings=bindings,
        group_rows=group_rows, memberships=memberships, validation=validation, measurements=measurements,
    )


def _run_summary(ledger: Ledger, cluster_run_id: str) -> dict[str, Any]:
    run = ledger.connection.execute("SELECT * FROM cluster_runs WHERE cluster_run_id=?", (cluster_run_id,)).fetchone()
    if run is None:
        raise ValueError(f"unknown cluster_run_id: {cluster_run_id}")
    validation = json.loads(run["validation_json"])
    return {
        "cluster_run_id": run["cluster_run_id"], "selection_id": run["selection_id"], "state": run["state"],
        "algorithm": run["algorithm"], "item_count": run["item_count"], "clustered_item_count": run["clustered_item_count"],
        "noise_item_count": run["noise_item_count"], "group_count": run["group_count"], "spec_hash": run["spec_hash"],
        "input_hash": run["input_hash"], "validation": {name: {"applicability": value["applicability"], "value": value["value"]} for name, value in validation.items()},
        "measurements": json.loads(run["measurements_json"]),
    }


def cluster_summary(ledger: Ledger, cluster_run_id: str, *, cursor: str | None = None, limit: int = 25, max_bytes: int = 131_072) -> dict[str, Any]:
    summary = _run_summary(ledger, cluster_run_id)
    after = int(_decode_cursor(cursor) or -1)
    limit = max(1, min(limit, 100))
    rows = ledger.connection.execute(
        """
        SELECT g.*, f.relative_path AS exemplar_path,
          (SELECT ci.label FROM cluster_interpretations ci WHERE ci.cluster_group_id=g.cluster_group_id
             ORDER BY CASE ci.authority WHEN 'owner-confirmed' THEN 0 ELSE 1 END, ci.created_at DESC LIMIT 1) AS interpretation_label
        FROM cluster_groups g LEFT JOIN files f ON f.file_id=g.exemplar_file_id
        WHERE g.cluster_run_id=? AND g.ordinal>? ORDER BY g.ordinal LIMIT ?
        """,
        (cluster_run_id, after, limit + 1),
    ).fetchall()
    items = []
    for raw in rows[:limit]:
        row = dict(raw)
        payload = json.loads(row.pop("payload_json"))
        items.append({
            "cursor_key": str(row["ordinal"]), "cluster_group_id": row["cluster_group_id"], "ordinal": row["ordinal"],
            "group_kind": row["group_kind"], "member_count": row["member_count"], "cohesion": row["cohesion"],
            "label": row["interpretation_label"] or payload.get("derived_label"), "exemplar_file_id": row["exemplar_file_id"], "exemplar_path": row["exemplar_path"],
            "representative_file_ids": payload.get("representative_file_ids", []), "boundary_file_ids": payload.get("boundary_file_ids", []),
            "nearest_group_ordinals": payload.get("nearest_group_ordinals", []),
            "base_interpretations": payload.get("base_interpretations", []),
        })
    return _bounded({"schema_version": 1, "summary_type": "cluster", **summary}, items, more=len(rows) > limit, last_key=items[-1]["cursor_key"] if items else None, max_bytes=max_bytes)


def cluster_show(ledger: Ledger, cluster_run_id: str, *, cluster_group_id: str | None = None, cursor: str | None = None, limit: int = 50, max_bytes: int = 131_072) -> dict[str, Any]:
    if not cluster_group_id:
        return cluster_summary(ledger, cluster_run_id, cursor=cursor, limit=limit, max_bytes=max_bytes)
    group = ledger.connection.execute("SELECT * FROM cluster_groups WHERE cluster_group_id=? AND cluster_run_id=?", (cluster_group_id, cluster_run_id)).fetchone()
    if group is None:
        raise ValueError("unknown cluster group for this run")
    after = _decode_cursor(cursor)
    limit = max(1, min(limit, 200))
    rows = ledger.connection.execute(
        """
        SELECT cm.*, f.relative_path FROM cluster_memberships cm JOIN files f ON f.file_id=cm.file_id
        WHERE cm.cluster_run_id=? AND cm.cluster_group_id=? AND cm.file_id>? ORDER BY cm.file_id LIMIT ?
        """, (cluster_run_id, cluster_group_id, after, limit + 1),
    ).fetchall()
    items = [{"cursor_key": row["file_id"], "file_id": row["file_id"], "relative_path": row["relative_path"], "state": row["state"], "confidence": row["confidence"], "signals": json.loads(row["signals_json"]), "reason": json.loads(row["explanation_json"]).get("reason")} for row in rows[:limit]]
    interpretations = [dict(row) for row in ledger.connection.execute("SELECT * FROM cluster_interpretations WHERE cluster_group_id=? ORDER BY created_at DESC LIMIT 25", (cluster_group_id,)).fetchall()]
    for item in interpretations:
        for name in ("supporting_file_ids_json", "alternatives_json", "operations_json", "missing_evidence_json"):
            item[name.removesuffix("_json")] = json.loads(item.pop(name))
    return _bounded({"schema_version": 1, "summary_type": "cluster-group", "cluster_run_id": cluster_run_id, "cluster_group_id": cluster_group_id, "ordinal": group["ordinal"], "member_count": group["member_count"], "interpretations": interpretations}, items, more=len(rows) > limit, last_key=items[-1]["cursor_key"] if items else None, max_bytes=max_bytes)


def cluster_selection(ledger: Ledger, cluster_run_id: str, *, group_ids: list[str] | None = None, mode: str = "groups", limit: int = 5000) -> dict[str, Any]:
    run = ledger.connection.execute("SELECT * FROM cluster_runs WHERE cluster_run_id=?", (cluster_run_id,)).fetchone()
    if run is None:
        raise ValueError(f"unknown cluster_run_id: {cluster_run_id}")
    if mode not in {"groups", "ambiguous", "noise"}:
        raise ValueError("cluster selection mode must be groups, ambiguous, or noise")
    params: list[Any] = [cluster_run_id]
    sql = "SELECT file_id FROM cluster_memberships WHERE cluster_run_id=?"
    if mode == "groups":
        if not group_ids:
            raise ValueError("group selection requires one or more cluster_group_id values")
        placeholders = ",".join("?" for _ in group_ids)
        sql += f" AND cluster_group_id IN ({placeholders}) AND state='member'"
        params.extend(group_ids)
    elif mode == "ambiguous":
        sql += " AND state='member' AND confidence < 0.60"
    else:
        sql += " AND state='noise'"
    sql += " ORDER BY file_id"
    file_ids = [row["file_id"] for row in ledger.connection.execute(sql, params).fetchall()]
    if not file_ids:
        raise ValueError("cluster selection has no matching files")
    if len(file_ids) > limit:
        raise ValueError(f"cluster selection has {len(file_ids)} items above explicit limit {limit}")
    selection = create_selection(
        ledger, file_ids=file_ids, root_id=None,
        query={"type": "cluster", "cluster_run_id": cluster_run_id, "mode": mode, "cluster_group_ids": sorted(group_ids or [])},
    )
    return {"cluster_run_id": cluster_run_id, "mode": mode, "source_group_ids": sorted(group_ids or []), "selection": selection}


def import_cluster_interpretation(ledger: Ledger, source: str | Path | dict[str, Any]) -> dict[str, Any]:
    spec = validate_contract("cluster-interpretation", _load_json(source))
    run = ledger.connection.execute("SELECT 1 FROM cluster_runs WHERE cluster_run_id=?", (spec["cluster_run_id"],)).fetchone()
    if run is None:
        raise ValueError("unknown cluster run")
    group_id = spec.get("cluster_group_id")
    if group_id and ledger.connection.execute("SELECT 1 FROM cluster_groups WHERE cluster_group_id=? AND cluster_run_id=?", (group_id, spec["cluster_run_id"])).fetchone() is None:
        raise ValueError("interpretation references a group outside the cluster run")
    supporting = list(dict.fromkeys(spec.get("supporting_file_ids", [])))
    if supporting:
        placeholders = ",".join("?" for _ in supporting)
        group_condition = " AND cluster_group_id=?" if group_id else ""
        params = [spec["cluster_run_id"], *supporting]
        if group_id:
            params.append(group_id)
        count = ledger.connection.execute(
            f"SELECT COUNT(*) FROM cluster_memberships WHERE cluster_run_id=? AND file_id IN ({placeholders}){group_condition}", params,
        ).fetchone()[0]
        if count != len(supporting):
            raise ValueError("interpretation supporting files must belong to its cluster group or run")
    supersedes = spec.get("supersedes_interpretation_id")
    if supersedes:
        prior = ledger.connection.execute(
            "SELECT authority, cluster_group_id FROM cluster_interpretations WHERE cluster_interpretation_id=? AND cluster_run_id=?",
            (supersedes, spec["cluster_run_id"]),
        ).fetchone()
        if prior is None or prior["cluster_group_id"] != group_id:
            raise ValueError("interpretation supersedes a record outside its cluster group or run")
        if spec["authority"] == "agent-suggested":
            raise ValueError("agent-suggested interpretations cannot supersede recorded interpretations")
    if spec["authority"] == "agent-suggested" and not (spec.get("provider") and spec.get("model") and spec.get("version")):
        raise ValueError("agent-suggested interpretations require provider, model, and version provenance")
    interpretation_id = str(uuid.uuid4())
    ledger.connection.execute(
        """
        INSERT INTO cluster_interpretations(cluster_interpretation_id, cluster_run_id, cluster_group_id, authority, actor,
          provider, model, version, label, category, description, confidence, labelability, organization_utility, supporting_file_ids_json, alternatives_json,
          operations_json, missing_evidence_json, supersedes_interpretation_id, created_at)
        VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (interpretation_id, spec["cluster_run_id"], group_id, spec["authority"], spec["actor"], spec.get("provider"), spec.get("model"), spec.get("version"),
         spec.get("label"), spec.get("category"), spec.get("description"), spec.get("confidence"), spec.get("labelability"), spec.get("organization_utility"), canonical_json(supporting),
         canonical_json(spec.get("alternatives", [])), canonical_json(spec.get("operations", [])), canonical_json(spec.get("missing_evidence", [])), supersedes, utc_now()),
    )
    ledger.connection.commit()
    return {"cluster_interpretation_id": interpretation_id, "cluster_run_id": spec["cluster_run_id"], "authority": spec["authority"], "group_id": group_id}


def _base_group_interpretations(ledger: Ledger, cluster_run_id: str) -> dict[str, dict[str, Any]]:
    """Return the applicable recorded label/provenance for each base group."""
    rows = ledger.connection.execute(
        """
        SELECT * FROM cluster_interpretations
        WHERE cluster_run_id=? AND cluster_group_id IS NOT NULL AND label IS NOT NULL
        ORDER BY cluster_group_id,
          CASE authority WHEN 'owner-confirmed' THEN 0 ELSE 1 END,
          created_at DESC, cluster_interpretation_id DESC
        """,
        (cluster_run_id,),
    ).fetchall()
    chosen: dict[str, dict[str, Any]] = {}
    for raw in rows:
        row = dict(raw)
        group_id = str(row["cluster_group_id"])
        if group_id in chosen:
            continue
        chosen[group_id] = {
            "cluster_group_id": group_id,
            "cluster_interpretation_id": row["cluster_interpretation_id"],
            "authority": row["authority"], "actor": row["actor"],
            "label": row["label"], "category": row["category"],
            "provider": row["provider"], "model": row["model"], "version": row["version"],
            "created_at": row["created_at"],
        }
    return chosen


def _derived_validation(base_validation: dict[str, Any], group_rows: list[dict[str, Any]], memberships: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Describe a ledger-only revision without pretending it recalculated geometry."""
    total = len(memberships)
    clustered = sum(item["state"] == "member" for item in memberships.values())
    reason = "derived revision changed memberships without a similarity computation"
    validation: dict[str, dict[str, Any]] = {
        "clustered_coverage": {"applicability": "applicable", "value": clustered / total if total else 0.0,
                               "details": {"clustered": clustered, "total": total, "source": "derived-membership-structure"}},
        "noise_rate": {"applicability": "applicable", "value": (total - clustered) / total if total else 0.0,
                       "details": {"noise": total - clustered, "source": "derived-membership-structure"}},
        "cluster_size_distribution": {"applicability": "applicable", "value": None,
                                      "details": {"sizes": sorted((len(group["members"]) for group in group_rows), reverse=True), "source": "derived-membership-structure"}},
    }
    for metric in (
        "cohesion", "separation", "configuration_stability", "exact_duplicate_consistency",
        "near_duplicate_consistency", "exemplar_member_consistency", "ambiguous_membership_rate",
    ):
        validation[metric] = {"applicability": "inapplicable", "value": None, "details": {"reason": reason}}
    base_evidence = base_validation.get("evidence_availability")
    validation["evidence_availability"] = {
        "applicability": "inapplicable",
        "value": base_evidence.get("value") if base_evidence else None,
        "details": {"reason": "inherited from unchanged base-run inputs; not recomputed for the revision", "base_cluster_run_metric": base_evidence} if base_evidence else {"reason": reason},
    }
    return validation


def import_cluster_revision(ledger: Ledger, source: str | Path | dict[str, Any]) -> dict[str, Any]:
    spec = validate_contract("cluster-revision", _load_json(source))
    base = ledger.connection.execute("SELECT * FROM cluster_runs WHERE cluster_run_id=?", (spec["base_cluster_run_id"],)).fetchone()
    if base is None:
        raise ValueError("unknown base cluster run")
    operations = spec["operations"]
    if any(operation.get("kind") == "reweight" for operation in operations):
        rerun_spec = spec.get("rerun_spec")
        if not rerun_spec:
            raise ValueError("a reweight revision requires an explicit rerun_spec; it cannot rewrite a completed run")
        normalized = validate_cluster_spec(rerun_spec)
        if normalized["selection_id"] != base["selection_id"]:
            raise ValueError("reweight rerun_spec must use the base run's immutable selection")
        derived = run_cluster(ledger, normalized)
        revision_hash = stable_hash({"base": base["cluster_run_id"], "operations": operations, "derived": derived["cluster_run_id"]})
    else:
        group_rows = ledger.connection.execute("SELECT * FROM cluster_groups WHERE cluster_run_id=? ORDER BY ordinal", (base["cluster_run_id"],)).fetchall()
        groups = {row["cluster_group_id"]: [member["file_id"] for member in ledger.connection.execute("SELECT file_id FROM cluster_memberships WHERE cluster_group_id=? AND state='member' ORDER BY file_id", (row["cluster_group_id"],)).fetchall()] for row in group_rows}
        origins = {group_id: [group_id] for group_id in groups}
        base_interpretations = _base_group_interpretations(ledger, base["cluster_run_id"])
        selection, rows = _selection_rows(ledger, base["selection_id"])
        selection_file_ids = {row["file_id"] for row in rows}
        excluded: set[str] = set()
        labels: dict[str, str] = {}
        for operation in operations:
            kind = operation.get("kind")
            if kind == "merge":
                targets = operation.get("group_ids", [])
                if len(targets) < 2 or any(target not in groups for target in targets):
                    raise ValueError("merge revision requires two base-run group IDs")
                merged = sorted({file_id for target in targets for file_id in groups.pop(target)})
                key = "merge:" + stable_hash(targets)
                groups[key] = merged
                origins[key] = [origin for target in targets for origin in origins.pop(target)]
            elif kind == "split":
                target = operation.get("group_id")
                partitions = operation.get("partitions")
                if target not in groups or not isinstance(partitions, list) or len(partitions) < 2:
                    raise ValueError("split revision requires one group and at least two partitions")
                original = set(groups.pop(target))
                seen: set[str] = set()
                target_origins = origins.pop(target)
                for index, partition in enumerate(partitions):
                    values = set(partition)
                    if not values or not values <= original or seen & values:
                        raise ValueError("split partitions must be disjoint non-empty base members")
                    seen |= values
                    key = f"split:{target}:{index}"
                    groups[key] = sorted(values)
                    origins[key] = target_origins
                if original - seen:
                    key = f"split:{target}:remainder"
                    groups[key] = sorted(original - seen)
                    origins[key] = target_origins
            elif kind == "exclude":
                values = set(operation.get("file_ids", []))
                if not values:
                    raise ValueError("exclude revision requires file_ids")
                if not values <= selection_file_ids:
                    raise ValueError("exclude revision files must belong to the base run selection")
                excluded |= values
                for key in list(groups):
                    groups[key] = [file_id for file_id in groups[key] if file_id not in values]
                    if not groups[key]:
                        del groups[key]
                        origins.pop(key, None)
            elif kind == "relabel":
                target, label = operation.get("group_id"), operation.get("label")
                if target not in groups or not isinstance(label, str) or not label:
                    raise ValueError("relabel revision requires a current group_id and label")
                labels[target] = label
            else:
                raise ValueError("revision operations must be merge, split, exclude, relabel, or reweight")
        group_data = []
        members: dict[str, dict[str, Any]] = {}
        for ordinal, (key, file_ids) in enumerate(sorted(groups.items(), key=lambda item: (item[1][0], item[0]))):
            inherited = [base_interpretations[origin] for origin in origins.get(key, []) if origin in base_interpretations]
            inherited_label = inherited[0]["label"] if len(inherited) == 1 else None
            group_data.append({
                "ordinal": ordinal, "members": file_ids, "group_kind": "derived", "cohesion": None,
                "derived_label": labels.get(key) or inherited_label, "base_interpretations": inherited,
            })
            for file_id in file_ids:
                members[file_id] = {"state": "member", "group_ordinal": ordinal, "confidence": 1.0, "signals": {"derived-revision": 1.0}, "reason": "explicit immutable cluster revision"}
        for row in rows:
            if row["file_id"] in excluded:
                members[row["file_id"]] = {"state": "excluded", "group_ordinal": None, "confidence": 0.0, "signals": {}, "reason": "explicit revision exclusion"}
            else:
                members.setdefault(row["file_id"], {"state": "noise", "group_ordinal": None, "confidence": 0.0, "signals": {}, "reason": "not retained by revision"})
        revision_spec = {"schema_version": 1, "algorithm": "derived_revision", "base_cluster_run_id": base["cluster_run_id"], "operations": operations}
        input_hash = stable_hash({"base_cluster_run_id": base["cluster_run_id"], "base_input_hash": base["input_hash"], "operations": operations})
        validation = _derived_validation(json.loads(base["validation_json"]), group_data, members)
        derived = _persist_run(ledger, selection=selection, spec=revision_spec, input_hash=input_hash, signal_bindings={"base_cluster_run_id": base["cluster_run_id"], "operations": operations, "labels": labels, "base_interpretations": base_interpretations}, group_rows=group_data, memberships=members, validation=validation, measurements={"algorithm": "derived_revision", "base_cluster_run_id": base["cluster_run_id"], "latency_ms": 0.0, "comparisons": 0, "vector_bytes_read": 0, "dimensions": None, "runtime": "ledger-only", "similarity_computation": "not-run"}, base_cluster_run_id=base["cluster_run_id"])
        revision_hash = stable_hash({"base": base["cluster_run_id"], "operations": operations, "derived": derived["cluster_run_id"]})
    existing = ledger.connection.execute("SELECT * FROM cluster_revisions WHERE revision_hash=?", (revision_hash,)).fetchone()
    if existing:
        return {"cluster_revision_id": existing["cluster_revision_id"], "base_cluster_run_id": base["cluster_run_id"], "derived_cluster_run_id": existing["derived_cluster_run_id"], "reused": True}
    revision_id = str(uuid.uuid4())
    ledger.connection.execute("INSERT INTO cluster_revisions(cluster_revision_id, base_cluster_run_id, derived_cluster_run_id, revision_hash, authority, actor, operations_json, created_at) VALUES(?, ?, ?, ?, ?, ?, ?, ?)", (revision_id, base["cluster_run_id"], derived["cluster_run_id"], revision_hash, spec["authority"], spec["actor"], canonical_json(operations), utc_now()))
    ledger.connection.commit()
    return {"cluster_revision_id": revision_id, "base_cluster_run_id": base["cluster_run_id"], "derived_cluster_run_id": derived["cluster_run_id"], "reused": False}


def _membership_partition(ledger: Ledger, cluster_run_id: str) -> dict[str, tuple[str, str]]:
    """Return a run-local partition without treating noise as one semantic group."""
    rows = ledger.connection.execute(
        """SELECT file_id, state, cluster_group_id FROM cluster_memberships
           WHERE cluster_run_id=? ORDER BY file_id""",
        (cluster_run_id,),
    ).fetchall()
    partition: dict[str, tuple[str, str]] = {}
    for row in rows:
        state = str(row["state"])
        file_id = str(row["file_id"])
        label = f"group:{row['cluster_group_id']}" if state == "member" and row["cluster_group_id"] else f"{state}:{file_id}"
        partition[file_id] = (state, label)
    return partition


def _partition_stability(
    left: dict[str, tuple[str, str]], right: dict[str, tuple[str, str]],
) -> dict[str, Any]:
    """Compute an O(n) Rand-style agreement over groups and singleton noise."""
    if set(left) != set(right):
        raise ValueError("cluster comparison runs do not share one immutable membership snapshot")
    count = len(left)
    if count < 2:
        return {
            "applicability": "insufficient-evidence", "value": None,
            "details": {"item_count": count, "reason": "requires at least two shared files"},
        }
    left_sizes: dict[str, int] = defaultdict(int)
    right_sizes: dict[str, int] = defaultdict(int)
    intersections: dict[tuple[str, str], int] = defaultdict(int)
    matching_states = 0
    for file_id in sorted(left):
        left_state, left_label = left[file_id]
        right_state, right_label = right[file_id]
        left_sizes[left_label] += 1
        right_sizes[right_label] += 1
        intersections[(left_label, right_label)] += 1
        matching_states += left_state == right_state
    pairs = count * (count - 1) // 2
    same_left = sum(size * (size - 1) // 2 for size in left_sizes.values())
    same_right = sum(size * (size - 1) // 2 for size in right_sizes.values())
    same_both = sum(size * (size - 1) // 2 for size in intersections.values())
    agreeing_pairs = pairs - same_left - same_right + 2 * same_both
    return {
        "applicability": "applicable", "value": agreeing_pairs / pairs,
        "details": {
            "item_count": count, "pair_count": pairs, "agreeing_pair_count": agreeing_pairs,
            "same_group_pairs_left": same_left, "same_group_pairs_right": same_right,
            "same_group_pairs_both": same_both, "state_agreement": matching_states / count,
            "noise_is_singleton": True,
        },
    }


def cluster_compare(ledger: Ledger, source: str | Path | dict[str, Any]) -> dict[str, Any]:
    payload = _load_json(source)
    candidates = payload.get("candidates") if isinstance(payload, dict) else None
    if not isinstance(candidates, list) or not candidates:
        raise ValueError("cluster comparison requires a non-empty candidates list")
    specs = [validate_cluster_spec(candidate) for candidate in candidates]
    selection_ids = {spec["selection_id"] for spec in specs}
    if len(selection_ids) != 1:
        raise ValueError("cluster comparison refuses candidates with different immutable selections")
    ceiling = min(spec["limits"]["max_candidate_configurations"] for spec in specs)
    if len(specs) > ceiling:
        raise ValueError(f"cluster comparison has {len(specs)} candidates above explicit limit {ceiling}")
    signatures = {canonical_json([{key: signal.get(key) for key in ("kind", "release_id", "vector_kind")} for signal in spec["signals"]]) for spec in specs}
    if len(signatures) != 1:
        raise ValueError("cluster comparison refuses candidates with incompatible evidence/release bindings")
    # A comparison can state the delegated owner preference once; otherwise a
    # common value already pinned in every candidate is still recoverable from
    # the immutable specs. Candidate-local granularity identifies broad,
    # balanced, and fine alternatives rather than being a geometric score.
    common_preferences: dict[str, Any] = {}
    for name in ("objective", "granularity_preference", "signal_preferences", "ambiguity_preference"):
        values = {canonical_json(spec.get(name)) for spec in specs if spec.get(name) is not None}
        if len(values) == 1:
            common_preferences[name] = json.loads(values.pop())
    requested_granularity = payload.get("granularity_preference", payload.get("granularity", common_preferences.get("granularity_preference")))
    if requested_granularity is not None and requested_granularity not in {"broad", "balanced", "fine"}:
        raise ValueError("cluster comparison granularity_preference must be broad, balanced, or fine")
    requested_ambiguity = payload.get("ambiguity_preference", payload.get("ambiguity_policy", common_preferences.get("ambiguity_preference")))
    if requested_ambiguity is not None and requested_ambiguity not in {"minimize", "surface", "preserve"}:
        raise ValueError("cluster comparison ambiguity_preference must be minimize, surface, or preserve")
    results = [run_cluster(ledger, spec) for spec in specs]
    partitions = [_membership_partition(ledger, result["cluster_run_id"]) for result in results]
    rows = []
    for index, result in enumerate(results):
        summary = result["summary"]
        validation = summary["validation"]
        coverage = validation["clustered_coverage"]["value"] or 0.0
        ambiguity = validation["ambiguous_membership_rate"]["value"] or 0.0
        cohesion = validation["cohesion"]["value"] or 0.0
        score = coverage * 0.45 + cohesion * 0.35 + (1.0 - ambiguity) * 0.20
        candidate_granularity = specs[index].get("granularity_preference")
        rows.append({"candidate_index": index, "cluster_run_id": result["cluster_run_id"], "reused": result["reused"], "algorithm": specs[index]["algorithm"], "objective": specs[index].get("objective"), "granularity_preference": candidate_granularity, "granularity_match": requested_granularity is not None and candidate_granularity == requested_granularity, "group_count": summary["group_count"], "noise_item_count": summary["noise_item_count"], "coverage": coverage, "cohesion": validation["cohesion"], "ambiguity": ambiguity, "diagnostic_score": score})
    stability_by_candidate: list[list[dict[str, Any]]] = [[] for _ in rows]
    for left_index in range(len(partitions)):
        for right_index in range(left_index + 1, len(partitions)):
            stability = _partition_stability(partitions[left_index], partitions[right_index])
            stability_by_candidate[left_index].append({"compared_candidate_index": right_index, **stability})
            stability_by_candidate[right_index].append({"compared_candidate_index": left_index, **stability})
    for index, row in enumerate(rows):
        comparisons = stability_by_candidate[index]
        values = [comparison["value"] for comparison in comparisons if comparison["value"] is not None]
        row["configuration_stability"] = {
            "applicability": "applicable" if values else "inapplicable",
            "value": sum(values) / len(values) if values else None,
            "comparisons": comparisons,
            "reason": None if values else "requires at least two comparable candidate configurations",
        }
    matching = [row for row in rows if row["granularity_match"]]
    if len(matching) == 1:
        recommendation = matching[0]["cluster_run_id"]
        basis = f"matches the recorded {requested_granularity} granularity preference; geometry remains diagnostic and representatives still require inspection"
    else:
        ordered = sorted(rows, key=lambda row: (-row["diagnostic_score"], row["candidate_index"]))
        recommendation = ordered[0]["cluster_run_id"] if len(ordered) == 1 or ordered[0]["diagnostic_score"] - ordered[1]["diagnostic_score"] >= 0.03 else None
        basis = "transparent diagnostic only; inspect representatives and labelability before choosing" if recommendation else "no clear diagnostic winner; inspect bounded representatives or request targeted evidence"
    return {"schema_version": 1, "selection_id": specs[0]["selection_id"], "candidate_count": len(rows), "recorded_preferences": {**common_preferences, "granularity_preference": requested_granularity, "ambiguity_preference": requested_ambiguity}, "candidates": rows, "recommended_cluster_run_id": recommendation, "recommendation_basis": basis}
