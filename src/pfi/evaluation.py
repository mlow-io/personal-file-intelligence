from __future__ import annotations

import json
import math
import os
import platform
import resource
import time
import uuid
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable

from .contracts import validate_contract
from .db import Ledger
from .jobs import execute_provider_request
from .util import canonical_json, stable_hash, utc_now
from .vectors import rank_vector
from .worker import PersistentJSONLWorker


VALID_TASKS = {"classification", "ocr", "retrieval", "semantic-document", "generic"}


def _load_json(source: str | Path | dict[str, Any]) -> dict[str, Any]:
    if isinstance(source, dict):
        return source
    return json.loads(Path(source).expanduser().read_text(encoding="utf-8"))


def _resolve_named_row(
    ledger: Ledger, table: str, id_column: str, value: str, *, name_column: str = "name"
) -> Any:
    row = ledger.connection.execute(
        f"SELECT * FROM {table} WHERE {id_column}=?", (value,)
    ).fetchone()
    if row is not None:
        return row
    if "@" in value:
        name, version = value.rsplit("@", 1)
        row = ledger.connection.execute(
            f"SELECT * FROM {table} WHERE {name_column}=? AND version=?", (name, version)
        ).fetchone()
    else:
        row = ledger.connection.execute(
            f"SELECT * FROM {table} WHERE {name_column}=? ORDER BY created_at DESC LIMIT 1",
            (value,),
        ).fetchone()
    if row is None:
        raise ValueError(f"unknown {table.replace('_', ' ')}: {value}")
    return row


def register_model_release(
    ledger: Ledger, source: str | Path | dict[str, Any]
) -> dict[str, Any]:
    spec = _load_json(source)
    required = ("provider_id", "name", "version", "model_id", "revision")
    missing = [key for key in required if not str(spec.get(key, "")).strip()]
    if missing:
        raise ValueError(f"model release missing required fields: {', '.join(missing)}")
    provider = ledger.connection.execute(
        "SELECT provider_id, config_hash, current_release_id FROM providers WHERE provider_id=?",
        (spec["provider_id"],),
    ).fetchone()
    if provider is None:
        raise ValueError(f"unknown provider: {spec['provider_id']}")
    existing = ledger.connection.execute(
        "SELECT * FROM model_releases WHERE provider_id=? AND name=? AND version=?",
        (spec["provider_id"], spec["name"], spec["version"]),
    ).fetchone()
    existing_config = json.loads(existing["config_json"]) if existing else None
    pinned_provider_config_hash = (
        existing_config["provider_config_hash"] if existing_config else provider["config_hash"]
    )
    pinned_provider_release_id = (
        existing["provider_release_id"]
        if existing and existing["provider_release_id"]
        else provider["current_release_id"]
    )
    immutable = {
        "provider_id": spec["provider_id"],
        "provider_config_hash": pinned_provider_config_hash,
        "provider_release_id": pinned_provider_release_id,
        "name": spec["name"],
        "version": spec["version"],
        "model_id": spec["model_id"],
        "revision": spec["revision"],
        "artifact_sha256": spec.get("artifact_sha256"),
        "license": spec.get("license"),
        "source_uri": spec.get("source_uri"),
        "config": spec.get("config", {}),
    }
    release_hash = stable_hash(immutable)
    if existing and not existing["provider_release_id"] and existing_config is not None:
        legacy_immutable = dict(immutable)
        legacy_immutable.pop("provider_release_id")
        if existing["release_hash"] == stable_hash(legacy_immutable):
            ledger.connection.execute(
                "UPDATE model_releases SET provider_release_id=? WHERE release_id=?",
                (pinned_provider_release_id, existing["release_id"]),
            )
            ledger.connection.commit()
            return {
                "release_id": existing["release_id"],
                "release_hash": existing["release_hash"],
                **legacy_immutable,
                "provider_release_id": pinned_provider_release_id,
            }
    if existing and existing["release_hash"] != release_hash:
        raise ValueError(
            f"model release {spec['name']}@{spec['version']} already exists with different content"
        )
    release_id = existing["release_id"] if existing else str(uuid.uuid4())
    ledger.connection.execute(
        """
        INSERT OR IGNORE INTO model_releases(
            release_id, provider_id, name, version, model_id, revision,
            artifact_sha256, license, source_uri, config_json, release_hash, state, created_at
            , provider_release_id
        ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            release_id, spec["provider_id"], spec["name"], spec["version"],
            spec["model_id"], spec["revision"], spec.get("artifact_sha256"),
            spec.get("license"), spec.get("source_uri"), canonical_json(immutable),
            release_hash, str(spec.get("state", "candidate")), utc_now(),
            pinned_provider_release_id,
        ),
    )
    ledger.connection.commit()
    return {"release_id": release_id, "release_hash": release_hash, **immutable}


def list_model_releases(ledger: Ledger) -> dict[str, Any]:
    rows = ledger.connection.execute(
        "SELECT * FROM model_releases ORDER BY name, version, created_at"
    ).fetchall()
    releases = []
    for row in rows:
        item = dict(row)
        item["config"] = json.loads(item.pop("config_json"))
        releases.append(item)
    return {"model_releases": releases}


def _file_snapshot(ledger: Ledger, item: dict[str, Any]) -> dict[str, Any]:
    file_id = item.get("file_id")
    if not file_id:
        return {"file_id": None, "content_sha256": item.get("content_sha256")}
    row = ledger.connection.execute(
        """
        SELECT f.*, r.path AS root_path FROM files f JOIN roots r ON r.root_id=f.root_id
        WHERE f.file_id=? AND f.status='active'
        """,
        (file_id,),
    ).fetchone()
    if row is None:
        raise ValueError(f"evaluation file is not active: {file_id}")
    if not row["content_sha256"] or row["content_sha256"].startswith("probe:"):
        raise ValueError(f"evaluation file must be SHA-256 pinned before use: {file_id}")
    expected = item.get("content_sha256")
    if expected and expected != row["content_sha256"]:
        raise ValueError(f"evaluation file hash does not match ledger: {file_id}")
    return {
        "file_id": file_id,
        "content_sha256": row["content_sha256"],
        "absolute_path": str(Path(row["root_path"]) / row["relative_path"]),
        "relative_path": row["relative_path"],
        "mime_type": row["mime_type"],
        "byte_size": row["byte_size"],
    }


def create_eval_set(ledger: Ledger, source: str | Path | dict[str, Any]) -> dict[str, Any]:
    spec = _load_json(source)
    name = str(spec.get("name", "")).strip()
    version = str(spec.get("version", "")).strip()
    task = str(spec.get("task", "")).strip()
    evidence_kind = str(spec.get("evidence_kind", "")).strip()
    raw_items = spec.get("items")
    if not name or not version or task not in VALID_TASKS or not evidence_kind:
        raise ValueError(
            f"evaluation set requires name, version, evidence_kind, and task in {sorted(VALID_TASKS)}"
        )
    if not isinstance(raw_items, list) or not raw_items:
        raise ValueError("evaluation set requires a non-empty items list")
    definition = {
        "name": name,
        "version": version,
        "task": task,
        "evidence_kind": evidence_kind,
        "metrics": spec.get("metrics", {}),
        "description": spec.get("description", ""),
    }
    items = []
    for ordinal, raw in enumerate(raw_items):
        if not isinstance(raw, dict):
            raise ValueError(f"evaluation item {ordinal} must be an object")
        snapshot = _file_snapshot(ledger, raw)
        annotation = raw.get("annotation")
        if not isinstance(annotation, dict):
            raise ValueError(f"evaluation item {ordinal} requires an annotation object")
        relevance_snapshot: dict[str, str] = {}
        if task == "retrieval":
            relevant = annotation.get("relevant_file_ids", {})
            relevant_ids = relevant if isinstance(relevant, list) else list(relevant)
            if not relevant_ids:
                raise ValueError(f"retrieval item {ordinal} requires relevant_file_ids")
            for relevant_id in relevant_ids:
                relevant_row = ledger.connection.execute(
                    "SELECT content_sha256 FROM files WHERE file_id=? AND status='active'",
                    (str(relevant_id),),
                ).fetchone()
                if (
                    relevant_row is None
                    or not relevant_row["content_sha256"]
                    or relevant_row["content_sha256"].startswith("probe:")
                ):
                    raise ValueError(
                        f"retrieval relevance file must be active and SHA-256 pinned: {relevant_id}"
                    )
                relevance_snapshot[str(relevant_id)] = relevant_row["content_sha256"]
        items.append(
            {
                "ordinal": ordinal,
                **snapshot,
                "split": str(raw.get("split", "test")),
                "input": raw.get("input", {}),
                "annotation": annotation,
                "annotation_kind": str(raw.get("annotation_kind", "ground-truth")),
                "relevance_snapshot": relevance_snapshot,
            }
        )
    definition_hash = stable_hash(definition)
    snapshot_hash = stable_hash(items)
    existing = ledger.connection.execute(
        "SELECT * FROM eval_sets WHERE name=? AND version=?", (name, version)
    ).fetchone()
    if existing:
        if (
            existing["definition_hash"] != definition_hash
            or existing["snapshot_hash"] != snapshot_hash
        ):
            raise ValueError(f"evaluation set {name}@{version} already exists with different content")
        return {
            "eval_set_id": existing["eval_set_id"], "name": name, "version": version,
            "item_count": existing["item_count"], "snapshot_hash": snapshot_hash,
        }
    eval_set_id = str(uuid.uuid4())
    now = utc_now()
    with ledger.transaction() as connection:
        connection.execute(
            """
            INSERT INTO eval_sets(
                eval_set_id, name, version, task, evidence_kind, definition_json,
                definition_hash, snapshot_hash, item_count, state, created_at
            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?)
            """,
            (
                eval_set_id, name, version, task, evidence_kind, canonical_json(definition),
                definition_hash, snapshot_hash, len(items), now,
            ),
        )
        for item in items:
            eval_item_id = str(uuid.uuid4())
            connection.execute(
                """
                INSERT INTO eval_items(
                    eval_item_id, eval_set_id, ordinal, file_id, content_sha256,
                    split, input_json, created_at
                ) VALUES(?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    eval_item_id, eval_set_id, item["ordinal"], item["file_id"],
                    item["content_sha256"], item["split"], canonical_json(item["input"]), now,
                ),
            )
            connection.execute(
                """
                INSERT INTO eval_annotations(
                    annotation_id, eval_item_id, kind, value_json, actor, reason,
                    state, supersedes_annotation_id, created_at
                ) VALUES(?, ?, ?, ?, ?, ?, 'active', NULL, ?)
                """,
                (
                    str(uuid.uuid4()), eval_item_id, item["annotation_kind"],
                    canonical_json(item["annotation"]), str(spec.get("actor", "human")),
                    str(spec.get("reason", "evaluation set creation")), now,
                ),
            )
    return {
        "eval_set_id": eval_set_id, "name": name, "version": version,
        "task": task, "item_count": len(items), "definition_hash": definition_hash,
        "snapshot_hash": snapshot_hash,
    }


def list_eval_sets(ledger: Ledger) -> dict[str, Any]:
    rows = ledger.connection.execute(
        "SELECT * FROM eval_sets ORDER BY name, version, created_at"
    ).fetchall()
    return {"eval_sets": [dict(row) for row in rows]}


def eval_set_details(ledger: Ledger, value: str) -> dict[str, Any]:
    row = _resolve_named_row(ledger, "eval_sets", "eval_set_id", value)
    items = ledger.connection.execute(
        """
        SELECT i.*, a.kind AS annotation_kind, a.value_json, a.actor, a.reason
        FROM eval_items i JOIN eval_annotations a ON a.eval_item_id=i.eval_item_id
        WHERE i.eval_set_id=? AND a.state='active' ORDER BY i.ordinal
        """,
        (row["eval_set_id"],),
    ).fetchall()
    return {
        "eval_set": {**dict(row), "definition": json.loads(row["definition_json"])},
        "items": [
            {
                **dict(item), "input": json.loads(item["input_json"]),
                "annotation": json.loads(item["value_json"]),
            }
            for item in items
        ],
    }


def add_eval_annotation(
    ledger: Ledger, *, eval_item_id: str, value: dict[str, Any], kind: str = "ground-truth",
    actor: str = "human", reason: str,
) -> dict[str, Any]:
    item = ledger.connection.execute(
        "SELECT eval_set_id FROM eval_items WHERE eval_item_id=?", (eval_item_id,)
    ).fetchone()
    if item is None:
        raise ValueError(f"unknown evaluation item: {eval_item_id}")
    previous = ledger.connection.execute(
        "SELECT annotation_id FROM eval_annotations WHERE eval_item_id=? AND kind=? AND state='active'",
        (eval_item_id, kind),
    ).fetchone()
    annotation_id = str(uuid.uuid4())
    with ledger.transaction() as connection:
        if previous:
            connection.execute(
                "UPDATE eval_annotations SET state='superseded' WHERE annotation_id=?",
                (previous["annotation_id"],),
            )
        connection.execute(
            """
            INSERT INTO eval_annotations(
                annotation_id, eval_item_id, kind, value_json, actor, reason,
                state, supersedes_annotation_id, created_at
            ) VALUES(?, ?, ?, ?, ?, ?, 'active', ?, ?)
            """,
            (
                annotation_id, eval_item_id, kind, canonical_json(value), actor, reason,
                previous["annotation_id"] if previous else None, utc_now(),
            ),
        )
    return {"annotation_id": annotation_id, "supersedes": previous["annotation_id"] if previous else None}


def _hardware() -> dict[str, Any]:
    return {
        "platform": platform.platform(), "machine": platform.machine(),
        "processor": platform.processor(), "python": platform.python_version(),
        "logical_cpu_count": os.cpu_count(),
    }


def _eval_request(ledger: Ledger, row: Any, eval_set: Any, release: Any) -> dict[str, Any]:
    request = json.loads(row["input_json"])
    request.update(
        {
            "schema_version": 1,
            "request_id": row["eval_item_id"],
            "eval_item_id": row["eval_item_id"], "file_id": row["file_id"],
            "content_sha256": row["content_sha256"], "kind": eval_set["evidence_kind"],
            "requirement": {}, "evidence_inputs": [],
            "model_release": {
                "release_id": release["release_id"], "model_id": release["model_id"],
                "revision": release["revision"], "config": json.loads(release["config_json"]),
            },
        }
    )
    if eval_set["task"] == "retrieval":
        request["task"] = "search_query"
    if row["file_id"]:
        file_row = ledger.connection.execute(
            """
            SELECT f.relative_path, f.mime_type, f.byte_size, r.path AS root_path
            FROM files f JOIN roots r ON r.root_id=f.root_id WHERE f.file_id=?
            """,
            (row["file_id"],),
        ).fetchone()
        request.update(
            {
                "absolute_path": str(Path(file_row["root_path"]) / file_row["relative_path"]),
                "relative_path": file_row["relative_path"], "mime_type": file_row["mime_type"],
                "byte_size": file_row["byte_size"],
            }
        )
    if eval_set["task"] == "semantic-document":
        if not row["file_id"]:
            raise ValueError("semantic-document evaluation requires a SHA-pinned ledger file")
        evidence_inputs = []
        for kind in ("text.extract", "embedding.text.segment"):
            artifact = ledger.connection.execute(
                """
                SELECT a.* FROM artifacts a
                WHERE a.file_id=? AND a.kind=? AND a.status='completed' AND a.superseded_by IS NULL
                ORDER BY a.created_at DESC LIMIT 1
                """,
                (row["file_id"], kind),
            ).fetchone()
            if artifact is None:
                raise ValueError(f"semantic-document evaluation requires current {kind} evidence")
            evidence_inputs.append({
                "artifact_id": artifact["artifact_id"], "kind": artifact["kind"],
                "provider": artifact["provider"], "model": artifact["model"],
                "version": artifact["version"], "payload": json.loads(artifact["payload_json"]),
            })
        request["evidence_inputs"] = evidence_inputs
    return request


def _validate_retrieval_candidate_snapshot(ledger: Ledger, row: Any) -> None:
    """Refuse evaluation when its owner-labelled corpus is no longer exact.

    Retrieval manifests intentionally use durable file IDs only inside the local
    ledger.  IDs survive a rename, though, so the immutable evaluation input also
    carries the expected relative path and SHA-256 for every candidate.  This
    check happens before model work: a new scan is required rather than silently
    comparing a query against changed, moved, or missing bytes.
    """
    request = json.loads(row["input_json"])
    candidate_ids = request.get("candidate_file_ids")
    snapshot = request.get("candidate_snapshot")
    root_id = request.get("root_id")
    if not isinstance(candidate_ids, list) or not candidate_ids:
        raise ValueError("retrieval evaluation requires candidate_file_ids")
    if not isinstance(snapshot, dict) or not snapshot:
        raise ValueError("retrieval evaluation requires a candidate snapshot")
    if not isinstance(root_id, str) or not root_id:
        raise ValueError("retrieval evaluation requires a root ID")
    if len(candidate_ids) != len(set(candidate_ids)) or set(candidate_ids) != set(snapshot):
        raise ValueError("retrieval candidate IDs do not match the candidate snapshot")
    if len(candidate_ids) > 10_000:
        raise ValueError("retrieval evaluation candidate set exceeds 10000 files")

    rows_by_id: dict[str, Any] = {}
    # Keep SQLite parameter counts bounded even though ranking has its own
    # explicit 10k candidate cap.
    for offset in range(0, len(candidate_ids), 500):
        batch = candidate_ids[offset:offset + 500]
        placeholders = ",".join("?" for _ in batch)
        rows = ledger.connection.execute(
            f"""
            SELECT file_id, root_id, relative_path, content_sha256, status
            FROM files WHERE file_id IN ({placeholders})
            """,
            batch,
        ).fetchall()
        rows_by_id.update({str(candidate["file_id"]): candidate for candidate in rows})

    for file_id in candidate_ids:
        expected = snapshot.get(file_id)
        if not isinstance(expected, dict):
            raise ValueError("retrieval candidate snapshot is invalid")
        expected_hash = expected.get("content_sha256")
        expected_path = expected.get("relative_path")
        if not isinstance(expected_hash, str) or not isinstance(expected_path, str):
            raise ValueError("retrieval candidate snapshot requires SHA-256 and relative path")
        actual = rows_by_id.get(file_id)
        if actual is None or actual["status"] != "active":
            raise ValueError(f"retrieval candidate is missing or inactive: {file_id}")
        if actual["root_id"] != root_id or actual["relative_path"] != expected_path:
            raise ValueError(f"retrieval candidate moved since manifest import: {file_id}")
        if actual["content_sha256"] != expected_hash:
            raise ValueError(f"retrieval candidate changed since manifest import: {file_id}")


def _usage(result: dict[str, Any]) -> dict[str, Any]:
    usage = result.get("usage", {})
    return {
        "input_tokens": usage.get("input_tokens"), "output_tokens": usage.get("output_tokens"),
        "api_cost_usd": usage.get("api_cost_usd"),
        "bytes_uploaded": int(usage.get("bytes_uploaded", 0)),
        "privacy_json": canonical_json(result.get("privacy", {"scope": "unknown"})),
    }


def run_evaluation(
    ledger: Ledger, eval_set_value: str, release_value: str, *, split: str | None = None,
    resource_profile: str = "balanced", allow_cloud_text: bool = False,
) -> dict[str, Any]:
    eval_set = _resolve_named_row(ledger, "eval_sets", "eval_set_id", eval_set_value)
    release = _resolve_named_row(ledger, "model_releases", "release_id", release_value)
    provider = ledger.connection.execute(
        "SELECT adapter FROM providers WHERE provider_id=? AND enabled=1", (release["provider_id"],)
    ).fetchone()
    if provider is None:
        raise ValueError(f"provider unavailable: {release['provider_id']}")
    sql = "SELECT * FROM eval_items WHERE eval_set_id=?"
    params: list[Any] = [eval_set["eval_set_id"]]
    if split:
        sql += " AND split=?"
        params.append(split)
    sql += " ORDER BY ordinal"
    items = ledger.connection.execute(sql, params).fetchall()
    if not items:
        raise ValueError("evaluation run has no matching items")
    if eval_set["task"] == "retrieval":
        for item in items:
            _validate_retrieval_candidate_snapshot(ledger, item)
    eval_run_id = str(uuid.uuid4())
    request_meta = {
        "split": split,
        "eval_set_snapshot_hash": eval_set["snapshot_hash"],
        "resource_profile": resource_profile,
    }
    ledger.connection.execute(
        """
        INSERT INTO eval_runs(
            eval_run_id, eval_set_id, release_id, state, request_json, hardware_json,
            total_items, completed_items, failed_items, started_at
        ) VALUES(?, ?, ?, 'running', ?, ?, ?, 0, 0, ?)
        """,
        (
            eval_run_id, eval_set["eval_set_id"], release["release_id"],
            canonical_json(request_meta), canonical_json(_hardware()), len(items), utc_now(),
        ),
    )
    ledger.connection.commit()
    external_requests = []
    worker_runtimes: dict[str, PersistentJSONLWorker] = {}
    try:
        for item in items:
            result_id = str(uuid.uuid4())
            started_at = utc_now()
            started = time.perf_counter()
            before_rss = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
            try:
                request = _eval_request(ledger, item, eval_set, release)
                if eval_set["task"] == "retrieval":
                    _validate_retrieval_candidate_snapshot(ledger, item)
                result = execute_provider_request(
                    ledger,
                    release["provider_id"],
                    request,
                    provider_release_id=release["provider_release_id"],
                    resource_profile=resource_profile,
                    worker_runtimes=worker_runtimes,
                    allow_cloud_text=allow_cloud_text,
                )
                latency_ms = (time.perf_counter() - started) * 1000
                child_peak_delta = max(
                    0, resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss - before_rss
                )
                if platform.system() != "Darwin":
                    child_peak_delta *= 1024
                measurements = dict(result.get("measurements", {}))
                reported_peak = max(
                    int(measurements.get("worker_observed_memory_bytes") or 0),
                    int(measurements.get("worker_peak_memory_bytes") or 0),
                )
                peak_rss = max(child_peak_delta, reported_peak)
                if result.get("awaiting_external"):
                    state, prediction, confidence, completed_at = "awaiting_external", None, None, None
                    external_requests.append({"eval_run_id": eval_run_id, **result["request"]})
                else:
                    state = "completed"
                    prediction = result.get("payload")
                    confidence = result.get("confidence")
                    completed_at = utc_now()
                    if eval_set["task"] == "retrieval" and isinstance(prediction, dict):
                        embedding = prediction.get("embedding")
                        if not isinstance(embedding, list) or not embedding:
                            raise ValueError("retrieval provider did not return an embedding")
                        definition = json.loads(eval_set["definition_json"])
                        ks = [int(value) for value in definition.get("metrics", {}).get("k", [1, 5, 10])]
                        ranked = rank_vector(
                            ledger,
                            query_vector=[float(value) for value in embedding],
                            release=release,
                            kind=eval_set["evidence_kind"],
                            root_id=request.get("root_id"),
                            candidate_file_ids=request.get("candidate_file_ids"),
                            candidate_snapshot=request.get("candidate_snapshot"),
                            limit=max(ks, default=10),
                        )
                        prediction = {
                            "ranked_file_ids": [entry["file_id"] for entry in ranked["items"]]
                        }
                        measurements["retrieval_scan"] = ranked["scan_metrics"]
                usage = _usage(result)
                ledger.connection.execute(
                    """
                    INSERT INTO eval_results(
                        eval_result_id, eval_run_id, eval_item_id, state, prediction_json,
                        confidence, latency_ms, peak_memory_bytes, input_tokens, output_tokens,
                        api_cost_usd, bytes_uploaded, privacy_json, error, started_at, completed_at,
                        measurements_json
                    ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?)
                    """,
                    (
                        result_id, eval_run_id, item["eval_item_id"], state,
                        canonical_json(prediction) if prediction is not None else None,
                        confidence, latency_ms, peak_rss, usage["input_tokens"], usage["output_tokens"],
                        usage["api_cost_usd"], usage["bytes_uploaded"], usage["privacy_json"],
                        started_at, completed_at, canonical_json(measurements),
                    ),
                )
            except Exception as exc:  # Persist every provider failure for comparison.
                ledger.connection.execute(
                    """
                    INSERT INTO eval_results(
                        eval_result_id, eval_run_id, eval_item_id, state, prediction_json,
                        confidence, latency_ms, peak_memory_bytes, input_tokens, output_tokens,
                        api_cost_usd, bytes_uploaded, privacy_json, error, started_at, completed_at,
                        measurements_json
                    ) VALUES(?, ?, ?, 'failed', NULL, NULL, ?, NULL, NULL, NULL, NULL, 0, ?, ?, ?, ?, '{}')
                    """,
                    (
                        result_id, eval_run_id, item["eval_item_id"],
                        (time.perf_counter() - started) * 1000,
                        canonical_json({"scope": "unknown"}), str(exc), started_at, utc_now(),
                    ),
                )
            ledger.connection.commit()
    except BaseException as exc:
        # Keyboard interrupts and other non-Exception escapes must not leave a
        # durable evaluation looking runnable while its worker is torn down.
        ledger.connection.execute(
            "UPDATE eval_runs SET state='failed', error=?, completed_at=? WHERE eval_run_id=?",
            (f"evaluation interrupted: {type(exc).__name__}: {exc}", utc_now(), eval_run_id),
        )
        ledger.connection.commit()
        raise
    finally:
        for runtime in worker_runtimes.values():
            runtime.close()
    summary = refresh_eval_run(ledger, eval_run_id)
    return {**summary, "external_requests": external_requests}


def import_eval_results(ledger: Ledger, source: str | Path) -> dict[str, Any]:
    path = Path(source).expanduser().resolve(strict=True)
    imported = 0
    errors = []
    runs: set[str] = set()
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            result = validate_contract("evaluation-result", json.loads(line))
            row = ledger.connection.execute(
                """
                SELECT r.eval_result_id, r.eval_run_id FROM eval_results r
                WHERE r.eval_run_id=? AND r.eval_item_id=? AND r.state='awaiting_external'
                """,
                (result["eval_run_id"], result["eval_item_id"]),
            ).fetchone()
            if row is None or not isinstance(result.get("prediction"), dict):
                raise ValueError("result is not awaiting external output or prediction is not an object")
            usage = _usage(result)
            ledger.connection.execute(
                """
                UPDATE eval_results SET state='completed', prediction_json=?, confidence=?,
                    latency_ms=COALESCE(?, latency_ms), peak_memory_bytes=?, input_tokens=?,
                    output_tokens=?, api_cost_usd=?, bytes_uploaded=?, privacy_json=?,
                    completed_at=? WHERE eval_result_id=?
                """,
                (
                    canonical_json(result["prediction"]), result.get("confidence"),
                    result.get("latency_ms"), result.get("peak_memory_bytes"),
                    usage["input_tokens"], usage["output_tokens"], usage["api_cost_usd"],
                    usage["bytes_uploaded"], usage["privacy_json"], utc_now(), row["eval_result_id"],
                ),
            )
            ledger.connection.commit()
            imported += 1
            runs.add(row["eval_run_id"])
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            errors.append({"line": line_number, "error": str(exc)})
    summaries = [refresh_eval_run(ledger, run_id) for run_id in sorted(runs)]
    return {"imported_count": imported, "error_count": len(errors), "errors": errors[:25], "runs": summaries}


def _mean(values: Iterable[float]) -> float | None:
    values = list(values)
    return sum(values) / len(values) if values else None


def _percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, math.ceil(fraction * len(ordered)) - 1))]


def _levenshtein(left: str, right: str) -> int:
    previous = list(range(len(right) + 1))
    for index, left_char in enumerate(left, 1):
        current = [index]
        for other_index, right_char in enumerate(right, 1):
            current.append(
                min(current[-1] + 1, previous[other_index] + 1,
                    previous[other_index - 1] + (left_char != right_char))
            )
        previous = current
    return previous[-1]


def _classification_metrics(pairs: list[tuple[dict[str, Any], dict[str, Any], float | None]], definition: dict[str, Any]) -> dict[str, Any]:
    labels = sorted(
        {str(expected.get("label")) for expected, _, _ in pairs}
        | {str(predicted.get("label")) for _, predicted, _ in pairs}
    )
    per_label = {}
    for label in labels:
        tp = sum(expected.get("label") == label and predicted.get("label") == label for expected, predicted, _ in pairs)
        fp = sum(expected.get("label") != label and predicted.get("label") == label for expected, predicted, _ in pairs)
        fn = sum(expected.get("label") == label and predicted.get("label") != label for expected, predicted, _ in pairs)
        tn = len(pairs) - tp - fp - fn
        per_label[label] = {
            "precision": tp / (tp + fp) if tp + fp else None,
            "recall": tp / (tp + fn) if tp + fn else None,
            "f1": 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else None,
            "specificity": tn / (tn + fp) if tn + fp else None,
            "false_positive_rate": fp / (fp + tn) if fp + tn else None,
            "false_negative_rate": fn / (fn + tp) if fn + tp else None,
            "support": tp + fn,
        }
    correct = [expected.get("label") == predicted.get("label") for expected, predicted, _ in pairs]
    confidences = [
        (confidence, is_correct) for (_, _, confidence), is_correct in zip(pairs, correct)
        if confidence is not None
    ]
    brier = _mean([(confidence - float(is_correct)) ** 2 for confidence, is_correct in confidences])
    bins = []
    for low in [index / 10 for index in range(10)]:
        bucket = [(confidence, correct) for confidence, correct in confidences if low <= confidence < low + 0.1 or (low == 0.9 and confidence == 1)]
        if bucket:
            bins.append({"count": len(bucket), "confidence": _mean(v for v, _ in bucket), "accuracy": _mean(float(v) for _, v in bucket)})
    ece = sum(bucket["count"] / len(confidences) * abs(bucket["confidence"] - bucket["accuracy"]) for bucket in bins) if confidences else None
    return {
        "accuracy": _mean(float(value) for value in correct), "per_label": per_label,
        "brier_score": brier, "expected_calibration_error": ece, "calibration_bins": bins,
        "positive_label": definition.get("metrics", {}).get("positive_label"),
    }


def _ocr_metrics(pairs: list[tuple[dict[str, Any], dict[str, Any], float | None]]) -> dict[str, Any]:
    edits = 0
    characters = 0
    field_matches = 0
    field_total = 0
    for expected, predicted, _ in pairs:
        expected_text, predicted_text = str(expected.get("text", "")), str(predicted.get("text", ""))
        edits += _levenshtein(expected_text, predicted_text)
        characters += max(1, len(expected_text))
        for key, value in expected.get("fields", {}).items():
            field_total += 1
            field_matches += predicted.get("fields", {}).get(key) == value
    return {
        "character_error_rate": edits / characters if characters else None,
        "structured_field_accuracy": field_matches / field_total if field_total else None,
        "structured_field_count": field_total,
    }


def _retrieval_metrics(pairs: list[tuple[dict[str, Any], dict[str, Any], float | None]], definition: dict[str, Any]) -> dict[str, Any]:
    configured = definition.get("metrics", {}).get("k", [1, 5, 10])
    ks = sorted({int(value) for value in configured if int(value) > 0})
    recall: dict[int, list[float]] = defaultdict(list)
    reciprocal_ranks = []
    ndcgs: dict[int, list[float]] = defaultdict(list)
    for expected, predicted, _ in pairs:
        relevant = expected.get("relevant_file_ids", {})
        if isinstance(relevant, list):
            relevant = {file_id: 1 for file_id in relevant}
        ranked = predicted.get("ranked_file_ids", [])
        relevant_ids = set(relevant)
        first = next((index for index, file_id in enumerate(ranked, 1) if file_id in relevant_ids), None)
        reciprocal_ranks.append(1 / first if first else 0)
        for k in ks:
            recall[k].append(len(set(ranked[:k]) & relevant_ids) / len(relevant_ids) if relevant_ids else 1)
            dcg = sum((2 ** float(relevant.get(file_id, 0)) - 1) / math.log2(index + 2) for index, file_id in enumerate(ranked[:k]))
            ideal = sorted((float(value) for value in relevant.values()), reverse=True)[:k]
            idcg = sum((2 ** value - 1) / math.log2(index + 2) for index, value in enumerate(ideal))
            ndcgs[k].append(dcg / idcg if idcg else 1)
    return {
        "recall_at_k": {str(k): _mean(recall[k]) for k in ks},
        "mean_reciprocal_rank": _mean(reciprocal_ranks),
        "ndcg_at_k": {str(k): _mean(ndcgs[k]) for k in ks},
    }


def calculate_metrics(ledger: Ledger, eval_run_id: str) -> dict[str, Any]:
    run = ledger.connection.execute(
        """
        SELECT r.*, s.task, s.definition_json FROM eval_runs r
        JOIN eval_sets s ON s.eval_set_id=r.eval_set_id WHERE r.eval_run_id=?
        """,
        (eval_run_id,),
    ).fetchone()
    if run is None:
        raise ValueError(f"unknown evaluation run: {eval_run_id}")
    rows = ledger.connection.execute(
        """
        SELECT r.*, a.value_json FROM eval_results r
        JOIN eval_annotations a ON a.eval_item_id=r.eval_item_id AND a.state='active'
        WHERE r.eval_run_id=? ORDER BY r.started_at
        """,
        (eval_run_id,),
    ).fetchall()
    completed = [row for row in rows if row["state"] == "completed" and row["prediction_json"]]
    pairs = [
        (json.loads(row["value_json"]), json.loads(row["prediction_json"]), row["confidence"])
        for row in completed
    ]
    definition = json.loads(run["definition_json"])
    task_metrics: dict[str, Any] = {}
    if pairs and run["task"] == "classification":
        task_metrics = _classification_metrics(pairs, definition)
    elif pairs and run["task"] == "ocr":
        task_metrics = _ocr_metrics(pairs)
    elif pairs and run["task"] == "retrieval":
        task_metrics = _retrieval_metrics(pairs, definition)
    latencies = [float(row["latency_ms"]) for row in rows if row["latency_ms"] is not None]
    measurements = [json.loads(row["measurements_json"] or "{}") for row in rows]
    inference_latencies = [
        float(value["inference_latency_ms"])
        for value in measurements if value.get("inference_latency_ms") is not None
    ]
    abstained = sum(
        json.loads(row["prediction_json"] or "{}").get("status") in {"abstain", "ambiguous", "escalate"}
        for row in completed
    )
    escalation_pairs = [
        (
            bool(expected["should_escalate"]),
            predicted.get("status") in {"abstain", "ambiguous", "escalate"},
        )
        for expected, predicted, _ in pairs if "should_escalate" in expected
    ]
    return {
        "task": run["task"], "total_items": len(rows), "completed_items": len(completed),
        "failed_items": sum(row["state"] == "failed" for row in rows),
        "awaiting_external_items": sum(row["state"] == "awaiting_external" for row in rows),
        "coverage": len(completed) / len(rows) if rows else 0,
        "abstention_or_escalation_count": abstained,
        "abstention_or_escalation_rate": abstained / len(completed) if completed else None,
        "abstention_or_escalation_accuracy": _mean(
            float(expected == predicted) for expected, predicted in escalation_pairs
        ),
        "latency_ms": {"mean": _mean(latencies), "p50": _percentile(latencies, 0.5), "p95": _percentile(latencies, 0.95)},
        "provider_inference_latency_ms": {
            "mean": _mean(inference_latencies),
            "p50": _percentile(inference_latencies, 0.5),
            "p95": _percentile(inference_latencies, 0.95),
        },
        "provider_measurements": measurements,
        "peak_memory_bytes": max((row["peak_memory_bytes"] or 0 for row in rows), default=0),
        "input_tokens": sum(row["input_tokens"] or 0 for row in rows),
        "output_tokens": sum(row["output_tokens"] or 0 for row in rows),
        "api_cost_usd": sum(row["api_cost_usd"] or 0 for row in rows),
        "bytes_uploaded": sum(row["bytes_uploaded"] or 0 for row in rows),
        **task_metrics,
    }


def refresh_eval_run(ledger: Ledger, eval_run_id: str) -> dict[str, Any]:
    metrics = calculate_metrics(ledger, eval_run_id)
    if metrics["awaiting_external_items"]:
        state, completed_at = "awaiting_external", None
    elif metrics["failed_items"] and not metrics["completed_items"]:
        state, completed_at = "failed", utc_now()
    elif metrics["failed_items"]:
        state, completed_at = "partially_completed", utc_now()
    else:
        state, completed_at = "completed", utc_now()
    ledger.connection.execute(
        """
        UPDATE eval_runs SET state=?, completed_items=?, failed_items=?,
            aggregate_metrics_json=?, completed_at=? WHERE eval_run_id=?
        """,
        (
            state, metrics["completed_items"], metrics["failed_items"],
            canonical_json(metrics), completed_at, eval_run_id,
        ),
    )
    ledger.connection.commit()
    return {"eval_run_id": eval_run_id, "state": state, "metrics": metrics}


def evaluation_report(ledger: Ledger, eval_run_id: str) -> dict[str, Any]:
    run = ledger.connection.execute(
        """
        SELECT r.*, s.name AS eval_name, s.version AS eval_version,
            m.name AS release_name, m.version AS release_version, m.model_id, m.revision,
            m.release_hash, m.provider_id
        FROM eval_runs r JOIN eval_sets s ON s.eval_set_id=r.eval_set_id
        JOIN model_releases m ON m.release_id=r.release_id WHERE r.eval_run_id=?
        """,
        (eval_run_id,),
    ).fetchone()
    if run is None:
        raise ValueError(f"unknown evaluation run: {eval_run_id}")
    metrics = calculate_metrics(ledger, eval_run_id)
    lines = [
        f"# Evaluation: {run['eval_name']}@{run['eval_version']}", "",
        f"- Run: `{eval_run_id}`", f"- State: `{run['state']}`",
        f"- Release: `{run['release_name']}@{run['release_version']}`",
        f"- Provider: `{run['provider_id']}`", f"- Model: `{run['model_id']}`",
        f"- Revision: `{run['revision']}`", f"- Release hash: `{run['release_hash']}`", "",
        "## Metrics", "", "```json", json.dumps(metrics, indent=2, sort_keys=True), "```", "",
        "## Measurement context", "", "```json",
        json.dumps(json.loads(run["hardware_json"]), indent=2, sort_keys=True), "```", "",
    ]
    content = "\n".join(lines)
    content_hash = stable_hash({"format": "markdown", "content": content})
    existing = ledger.connection.execute(
        "SELECT eval_report_id FROM eval_reports WHERE eval_run_id=? AND format='markdown' AND content_hash=?",
        (eval_run_id, content_hash),
    ).fetchone()
    report_id = existing["eval_report_id"] if existing else str(uuid.uuid4())
    ledger.connection.execute(
        """
        INSERT OR IGNORE INTO eval_reports(
            eval_report_id, eval_run_id, format, content, content_hash, created_at
        ) VALUES(?, ?, 'markdown', ?, ?, ?)
        """,
        (report_id, eval_run_id, content, content_hash, utc_now()),
    )
    ledger.connection.commit()
    return {"eval_report_id": report_id, "eval_run_id": eval_run_id, "content_hash": content_hash, "metrics": metrics, "markdown": content}


def provider_benchmark(
    ledger: Ledger, eval_set_value: str, release_values: list[str], *,
    split: str | None = None, repeat: int = 1, resource_profile: str = "balanced",
    allow_cloud_text: bool = False, max_total_cost_usd: float | None = None,
) -> dict[str, Any]:
    if len(release_values) < 1:
        raise ValueError("provider benchmark requires at least one --release")
    if repeat < 1 or repeat > 20:
        raise ValueError("provider benchmark repeat must be between 1 and 20")
    if max_total_cost_usd is not None and not 0 < max_total_cost_usd <= 3.0:
        raise ValueError("cloud benchmark cost ceiling must be greater than zero and at most $3.00")
    if allow_cloud_text and max_total_cost_usd is None:
        raise ValueError("cloud benchmark requires an explicit --max-total-cost-usd ceiling")
    reserved_cost = 0.0
    if allow_cloud_text:
        eval_set = _resolve_named_row(ledger, "eval_sets", "eval_set_id", eval_set_value)
        count_sql = "SELECT COUNT(*) AS count FROM eval_items WHERE eval_set_id=?"
        count_params: list[Any] = [eval_set["eval_set_id"]]
        if split:
            count_sql += " AND split=?"
            count_params.append(split)
        item_count = int(ledger.connection.execute(count_sql, count_params).fetchone()["count"])
        for release_value in release_values:
            release = _resolve_named_row(ledger, "model_releases", "release_id", release_value)
            provider = ledger.connection.execute(
                "SELECT adapter, config_json FROM providers WHERE provider_id=?", (release["provider_id"],)
            ).fetchone()
            if provider is None or provider["adapter"] != "cloud-json":
                continue
            config = json.loads(provider["config_json"])
            # A conservative reservation uses the whole permitted text-byte
            # context as four bytes/token plus the declared output ceiling.
            estimate_per_item = (
                (int(config["max_context_bytes"]) / 4 * float(config["price_usd_per_million_input"]))
                + (int(config["max_output_tokens"]) * float(config["price_usd_per_million_output"]))
            ) / 1_000_000
            reserved_cost += estimate_per_item * item_count * repeat
        if reserved_cost > float(max_total_cost_usd):
            raise ValueError(
                f"worst-case cloud benchmark reservation ${reserved_cost:.4f} exceeds "
                f"the ${float(max_total_cost_usd):.2f} ceiling"
            )
    runs = []
    for release_value in release_values:
        for iteration in range(1, repeat + 1):
            result = run_evaluation(
                ledger, eval_set_value, release_value, split=split,
                resource_profile=resource_profile, allow_cloud_text=allow_cloud_text,
            )
            run = ledger.connection.execute(
                """
                SELECT r.eval_run_id, r.state, m.name, m.version, m.release_hash,
                    m.provider_id FROM eval_runs r JOIN model_releases m ON m.release_id=r.release_id
                WHERE r.eval_run_id=?
                """,
                (result["eval_run_id"],),
            ).fetchone()
            runs.append(
                {
                    **dict(run), "iteration": iteration, "metrics": result["metrics"],
                    "external_requests": result["external_requests"],
                }
            )
    lines = [
        f"# Provider Benchmark: {eval_set_value}", "",
        "This report records measurements without automatically selecting a winner.", "",
        "| Release | Iteration | State | Coverage | Mean latency (ms) | p95 latency (ms) | Peak memory | Input tokens | Output tokens | API cost (USD) | Uploaded bytes |",
        "|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for run in runs:
        metrics = run["metrics"]
        latency = metrics["latency_ms"]
        lines.append(
            "| {name}@{version} | {iteration} | {state} | {coverage} | {mean} | {p95} | {memory} | {input} | {output} | {cost} | {uploaded} |".format(
                name=run["name"], version=run["version"], iteration=run["iteration"],
                state=run["state"], coverage=metrics["coverage"], mean=latency["mean"],
                p95=latency["p95"], memory=metrics["peak_memory_bytes"],
                input=metrics["input_tokens"], output=metrics["output_tokens"],
                cost=metrics["api_cost_usd"], uploaded=metrics["bytes_uploaded"],
            )
        )
    lines.extend(
        ["", "Use each run's task metrics and the model decision template before selecting a release.", ""]
    )
    return {
        "eval_set": eval_set_value, "split": split, "repeat": repeat,
        "resource_profile": resource_profile,
        "allow_cloud_text": allow_cloud_text, "max_total_cost_usd": max_total_cost_usd,
        "reserved_max_cost_usd": reserved_cost if allow_cloud_text else None,
        "run_count": len(runs), "runs": runs, "markdown": "\n".join(lines),
    }
