from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .db import Ledger
from .contracts import validate_contract
from .util import canonical_json, stable_hash, utc_now
from .media import hamming_distance


VALID_AUTHORITIES = {"exact", "inferred", "user"}
VALID_REVIEW_STATES = {"unreviewed", "accepted", "rejected"}
PERCEPTUAL_HASH_BITS = 64


def _load_json(source: str | Path | dict[str, Any]) -> dict[str, Any]:
    if isinstance(source, dict):
        return source
    return json.loads(Path(source).expanduser().read_text(encoding="utf-8"))


def register_workflow(ledger: Ledger, source: str | Path | dict[str, Any]) -> dict[str, Any]:
    spec = validate_contract("workflow-release", _load_json(source))
    name = str(spec["name"]).strip()
    version = str(spec.get("version", "1")).strip()
    requirements = spec.get("requirements")
    if not name or not isinstance(requirements, list) or not requirements:
        raise ValueError("workflow requires a name and non-empty requirements list")
    seen: set[tuple[str, str | None]] = set()
    normalized_requirements: list[dict[str, Any]] = []
    for item in requirements:
        normalized = {
            "kind": str(item["kind"]).strip(),
            "required": bool(item.get("required", True)),
            "provider": item.get("provider"),
            "applies_to": item.get("applies_to", {}),
            "config": item.get("config", {}),
        }
        if item.get("max_age_seconds") is not None:
            normalized["max_age_seconds"] = int(item["max_age_seconds"])
        if item.get("minimum_confidence") is not None:
            normalized["minimum_confidence"] = float(item["minimum_confidence"])
        normalized_requirements.append(normalized)
    definition = {
        "schema_version": 1,
        "name": name,
        "version": version,
        "requirements": normalized_requirements,
    }
    if spec.get("description"):
        definition["description"] = str(spec["description"])
    definition_hash = stable_hash(definition)
    existing_release = ledger.connection.execute(
        "SELECT * FROM workflow_releases WHERE name=? AND version=?", (name, version)
    ).fetchone()
    if existing_release is not None:
        if existing_release["definition_hash"] != definition_hash:
            raise ValueError(
                f"workflow {name}@{version} already exists with different content"
            )
        return {
            "workflow_release_id": existing_release["workflow_release_id"],
            "workflow": name,
            "version": version,
            "definition_hash": definition_hash,
            "requirement_count": len(requirements),
        }
    workflow_release_id = str(uuid.uuid4())
    now = utc_now()
    with ledger.transaction() as connection:
        connection.execute(
            """
            INSERT INTO workflow_releases(
                workflow_release_id, name, version, definition_json, definition_hash, created_at
            ) VALUES(?, ?, ?, ?, ?, ?)
            """,
            (
                workflow_release_id,
                name,
                version,
                canonical_json(definition),
                definition_hash,
                now,
            ),
        )
        # A pre-v11 ledger may have mutable rows without a release identity. The
        # first validated registration adopts them into this immutable release.
        connection.execute(
            "DELETE FROM evidence_requirements WHERE workflow=? AND workflow_version=?",
            (name, version),
        )
        for item in normalized_requirements:
            kind = item["kind"]
            provider = item["provider"]
            key = (kind, provider)
            if not kind or key in seen:
                raise ValueError(f"duplicate or empty requirement: {key}")
            seen.add(key)
            minimum = item.get("minimum_confidence")
            if minimum is not None and not 0 <= float(minimum) <= 1:
                raise ValueError("minimum_confidence must be between 0 and 1")
            max_age = item.get("max_age_seconds")
            if max_age is not None and int(max_age) <= 0:
                raise ValueError("max_age_seconds must be positive")
            requirement_id = str(uuid.uuid4())
            applies_to = item.get("applies_to", {})
            config = item.get("config", {})
            connection.execute(
                """
                INSERT INTO evidence_requirements(
                    requirement_id, workflow, workflow_version, kind, required,
                    max_age_seconds, minimum_confidence, provider, applies_to_json,
                    config_json, created_at, workflow_release_id
                ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    requirement_id, name, version, kind, int(item.get("required", True)),
                    int(max_age) if max_age is not None else None,
                    float(minimum) if minimum is not None else None,
                    provider, canonical_json(applies_to), canonical_json(config), now,
                    workflow_release_id,
                ),
            )
    return {
        "workflow_release_id": workflow_release_id,
        "workflow": name,
        "version": version,
        "definition_hash": definition_hash,
        "requirement_count": len(requirements),
    }


def list_workflows(ledger: Ledger) -> dict[str, Any]:
    rows = ledger.connection.execute(
        """
        SELECT wr.workflow_release_id, wr.name AS workflow, wr.version AS workflow_version,
               wr.definition_hash, wr.created_at AS registered_at,
               COUNT(er.requirement_id) AS requirement_count
        FROM workflow_releases wr
        LEFT JOIN evidence_requirements er
          ON er.workflow_release_id=wr.workflow_release_id
        GROUP BY wr.workflow_release_id
        ORDER BY wr.name, wr.version
        """
    ).fetchall()
    return {"workflows": [dict(row) for row in rows]}


def _applies(file_row: Any, specification: dict[str, Any]) -> bool:
    extensions = {str(value).lower() for value in specification.get("extensions", [])}
    if extensions and file_row["extension"].lower() not in extensions:
        return False
    mime_prefixes = tuple(str(value) for value in specification.get("mime_prefixes", []))
    if mime_prefixes and not file_row["mime_type"].startswith(mime_prefixes):
        return False
    maximum = specification.get("maximum_bytes")
    if maximum is not None and file_row["byte_size"] > int(maximum):
        return False
    materialization_states = {
        str(value) for value in specification.get("materialization_states", [])
    }
    if materialization_states and file_row["materialization_state"] not in materialization_states:
        return False
    if specification.get("requires_content_sha256") and (
        not file_row["content_sha256"] or file_row["content_sha256"].startswith("probe:")
    ):
        return False
    return True


def _current_input_hash(file_row: Any) -> str:
    return file_row["content_sha256"] or stable_hash(
        {"size": file_row["byte_size"], "mtime_ns": file_row["mtime_ns"]}
    )


def _age_seconds(timestamp: str) -> float:
    created = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - created).total_seconds()


def evidence_coverage(
    ledger: Ledger,
    *,
    workflow: str,
    workflow_version: str | None = None,
    selection_id: str | None = None,
    root_id: str | None = None,
    include_files: bool = True,
    need_limit: int | None = None,
    need_after: str | None = None,
) -> dict[str, Any]:
    if workflow_version is None:
        row = ledger.connection.execute(
            "SELECT version AS workflow_version FROM workflow_releases WHERE name=? ORDER BY created_at DESC LIMIT 1",
            (workflow,),
        ).fetchone()
        if row is None:
            raise ValueError(f"unknown workflow: {workflow}")
        workflow_version = row["workflow_version"]
    release = ledger.connection.execute(
        "SELECT * FROM workflow_releases WHERE name=? AND version=?",
        (workflow, workflow_version),
    ).fetchone()
    requirements = ledger.connection.execute(
        "SELECT * FROM evidence_requirements WHERE workflow=? AND workflow_version=? ORDER BY kind, provider",
        (workflow, workflow_version),
    ).fetchall()
    if not requirements:
        raise ValueError(f"unknown workflow version: {workflow}@{workflow_version}")

    params: list[Any] = []
    if selection_id:
        sql = """
            SELECT f.* FROM files f JOIN selection_items si ON si.file_id=f.file_id
            WHERE si.selection_id=? AND f.status='active' ORDER BY si.ordinal
        """
        params.append(selection_id)
    else:
        sql = "SELECT * FROM files WHERE status='active'"
        if root_id:
            sql += " AND root_id=?"
            params.append(root_id)
        sql += " ORDER BY relative_path"
    files = ledger.connection.execute(sql, params)

    needs: list[dict[str, Any]] = []
    need_count = 0
    paged_need_count = 0
    file_count = 0
    ready_files = 0
    state_counts: dict[str, int] = {}
    file_results: list[dict[str, Any]] = []
    for file_row in files:
        file_count += 1
        checks: list[dict[str, Any]] = []
        file_ready = True
        for requirement in requirements:
            applies_to = json.loads(requirement["applies_to_json"])
            if not _applies(file_row, applies_to):
                state = "inapplicable"
                detail: dict[str, Any] = {}
            else:
                correction = ledger.connection.execute(
                    """
                    SELECT * FROM user_corrections
                    WHERE file_id=? AND kind=? AND state='active'
                    ORDER BY created_at DESC LIMIT 1
                    """,
                    (file_row["file_id"], requirement["kind"]),
                ).fetchone()
                if correction:
                    state = "corrected"
                    detail = {
                        "correction_id": correction["correction_id"],
                        "value": json.loads(correction["value_json"]),
                    }
                else:
                    artifact_params: list[Any] = [file_row["file_id"], requirement["kind"]]
                    artifact_sql = "SELECT * FROM artifacts WHERE file_id=? AND kind=?"
                    if requirement["provider"]:
                        artifact_sql += " AND provider=?"
                        artifact_params.append(requirement["provider"])
                    artifact_sql += " ORDER BY created_at DESC LIMIT 1"
                    artifact = ledger.connection.execute(artifact_sql, artifact_params).fetchone()
                    if artifact is None:
                        state, detail = "missing", {}
                    elif artifact["status"] != "completed":
                        state, detail = "failed", {"artifact_id": artifact["artifact_id"], "status": artifact["status"]}
                    elif artifact["input_hash"] != _current_input_hash(file_row):
                        state, detail = "stale", {"artifact_id": artifact["artifact_id"], "reason": "input_changed"}
                    elif requirement["max_age_seconds"] is not None and _age_seconds(artifact["created_at"]) > requirement["max_age_seconds"]:
                        state, detail = "stale", {"artifact_id": artifact["artifact_id"], "reason": "age"}
                    elif requirement["minimum_confidence"] is not None and (
                        artifact["confidence"] is None or artifact["confidence"] < requirement["minimum_confidence"]
                    ):
                        state, detail = "low_confidence", {
                            "artifact_id": artifact["artifact_id"],
                            "confidence": artifact["confidence"],
                            "minimum_confidence": requirement["minimum_confidence"],
                        }
                    else:
                        state, detail = "ready", {"artifact_id": artifact["artifact_id"]}
            check = {"kind": requirement["kind"], "provider": requirement["provider"], "state": state, **detail}
            checks.append(check)
            state_counts[state] = state_counts.get(state, 0) + 1
            if requirement["required"] and state not in {"ready", "corrected", "inapplicable"}:
                file_ready = False
                need_count += 1
                need_cursor_key = (
                    file_row["relative_path"] + "\0" + requirement["kind"] + "\0" + (requirement["provider"] or "")
                )
                if need_after is None or need_cursor_key > need_after:
                    paged_need_count += 1
                if (need_after is None or need_cursor_key > need_after) and (
                    need_limit is None or len(needs) < need_limit
                ):
                    need_item = {
                        "file_id": file_row["file_id"],
                        "relative_path": file_row["relative_path"],
                        **check,
                        "config": json.loads(requirement["config_json"]),
                    }
                    if need_limit is not None or need_after is not None:
                        need_item["cursor_key"] = need_cursor_key
                    needs.append(need_item)
        if file_ready:
            ready_files += 1
        if include_files:
            file_results.append({
                "file_id": file_row["file_id"],
                "relative_path": file_row["relative_path"],
                "ready": file_ready,
                "requirements": checks,
            })
    return {
        "workflow": workflow,
        "version": workflow_version,
        "workflow_release_id": release["workflow_release_id"] if release else None,
        "selection_id": selection_id,
        "file_count": file_count,
        "ready_file_count": ready_files,
        "ready": ready_files == file_count,
        "state_counts": state_counts,
        "needs": needs,
        "need_count": need_count,
        "needs_truncated": paged_need_count > len(needs),
        "files": file_results,
    }


def add_correction(
    ledger: Ledger,
    *,
    file_id: str,
    kind: str,
    value: Any,
    reason: str,
    actor: str,
) -> dict[str, Any]:
    if ledger.connection.execute("SELECT 1 FROM files WHERE file_id=?", (file_id,)).fetchone() is None:
        raise ValueError(f"unknown file_id: {file_id}")
    previous = ledger.connection.execute(
        "SELECT correction_id FROM user_corrections WHERE file_id=? AND kind=? AND state='active'",
        (file_id, kind),
    ).fetchone()
    correction_id = str(uuid.uuid4())
    with ledger.transaction() as connection:
        if previous:
            connection.execute(
                "UPDATE user_corrections SET state='superseded' WHERE correction_id=?",
                (previous["correction_id"],),
            )
        connection.execute(
            """
            INSERT INTO user_corrections(
                correction_id, file_id, kind, value_json, reason, actor, state,
                supersedes_correction_id, created_at
            ) VALUES(?, ?, ?, ?, ?, ?, 'active', ?, ?)
            """,
            (correction_id, file_id, kind, canonical_json(value), reason, actor,
             previous["correction_id"] if previous else None, utc_now()),
        )
    return {"correction_id": correction_id, "file_id": file_id, "kind": kind, "state": "active"}


def list_corrections(ledger: Ledger, file_id: str) -> dict[str, Any]:
    rows = ledger.connection.execute(
        "SELECT * FROM user_corrections WHERE file_id=? ORDER BY created_at DESC", (file_id,)
    ).fetchall()
    items = []
    for row in rows:
        item = dict(row)
        item["value"] = json.loads(item.pop("value_json"))
        items.append(item)
    return {"file_id": file_id, "corrections": items}


def register_taxonomy(ledger: Ledger, source: str | Path | dict[str, Any]) -> dict[str, Any]:
    spec = _load_json(source)
    name = str(spec["name"]).strip()
    version = str(spec.get("version", "1")).strip()
    definition = spec.get("definition")
    if not name or not isinstance(definition, dict):
        raise ValueError("taxonomy requires name and object definition")
    definition_hash = stable_hash(definition)
    existing = ledger.connection.execute(
        "SELECT * FROM taxonomies WHERE name=? AND version=?", (name, version)
    ).fetchone()
    if existing and existing["definition_hash"] != definition_hash:
        raise ValueError(f"taxonomy {name}@{version} already exists with different content")
    taxonomy_id = existing["taxonomy_id"] if existing else str(uuid.uuid4())
    ledger.connection.execute(
        """
        INSERT OR IGNORE INTO taxonomies(taxonomy_id, name, version, definition_json, definition_hash, created_at)
        VALUES(?, ?, ?, ?, ?, ?)
        """,
        (taxonomy_id, name, version, canonical_json(definition), definition_hash, utc_now()),
    )
    ledger.connection.commit()
    return {"taxonomy_id": taxonomy_id, "name": name, "version": version, "definition_hash": definition_hash}


def list_taxonomies(ledger: Ledger) -> dict[str, Any]:
    rows = ledger.connection.execute("SELECT * FROM taxonomies ORDER BY name, version").fetchall()
    items = []
    for row in rows:
        item = dict(row)
        item["definition"] = json.loads(item.pop("definition_json"))
        items.append(item)
    return {"taxonomies": items}


def add_relationship(
    ledger: Ledger,
    *,
    source_file_id: str,
    target_file_id: str,
    relation_type: str,
    authority: str,
    provider: str,
    model: str = "rules",
    version: str = "1",
    confidence: float | None = None,
    evidence_artifact_id: str | None = None,
    review_status: str = "unreviewed",
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if source_file_id == target_file_id:
        raise ValueError("relationship endpoints must differ")
    if authority not in VALID_AUTHORITIES:
        raise ValueError(f"authority must be one of {sorted(VALID_AUTHORITIES)}")
    if review_status not in VALID_REVIEW_STATES:
        raise ValueError(f"review_status must be one of {sorted(VALID_REVIEW_STATES)}")
    for file_id in (source_file_id, target_file_id):
        if ledger.connection.execute("SELECT 1 FROM files WHERE file_id=?", (file_id,)).fetchone() is None:
            raise ValueError(f"unknown file_id: {file_id}")
    relationship_id = str(uuid.uuid4())
    ledger.connection.execute(
        """
        INSERT INTO relationships(
            relationship_id, source_file_id, target_file_id, relation_type, authority,
            provider, model, version, confidence, evidence_artifact_id, review_status,
            payload_json, created_at
        ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(source_file_id, target_file_id, relation_type, provider, model, version)
        DO UPDATE SET authority=excluded.authority, confidence=excluded.confidence,
                      evidence_artifact_id=excluded.evidence_artifact_id,
                      review_status=excluded.review_status, payload_json=excluded.payload_json,
                      created_at=excluded.created_at
        """,
        (relationship_id, source_file_id, target_file_id, relation_type, authority, provider,
         model, version, confidence, evidence_artifact_id, review_status,
         canonical_json(payload or {}), utc_now()),
    )
    ledger.connection.commit()
    row = ledger.connection.execute(
        """
        SELECT relationship_id FROM relationships
        WHERE source_file_id=? AND target_file_id=? AND relation_type=? AND provider=? AND model=? AND version=?
        """,
        (source_file_id, target_file_id, relation_type, provider, model, version),
    ).fetchone()
    return {"relationship_id": row["relationship_id"], "relation_type": relation_type, "authority": authority}


def list_relationships(ledger: Ledger, file_id: str) -> dict[str, Any]:
    rows = ledger.connection.execute(
        """
        SELECT * FROM relationships
        WHERE source_file_id=? OR target_file_id=?
        ORDER BY created_at DESC
        """,
        (file_id, file_id),
    ).fetchall()
    items = []
    for row in rows:
        item = dict(row)
        item["payload"] = json.loads(item.pop("payload_json"))
        items.append(item)
    return {"file_id": file_id, "relationships": items}


def build_exact_duplicate_relationships(ledger: Ledger, root_id: str | None = None) -> dict[str, Any]:
    params: list[Any] = []
    sql = """
        SELECT content_sha256, GROUP_CONCAT(file_id) AS file_ids, COUNT(*) AS item_count
        FROM files WHERE status='active' AND content_sha256 IS NOT NULL
          AND content_sha256 NOT LIKE 'probe:%'
    """
    if root_id:
        sql += " AND root_id=?"
        params.append(root_id)
    sql += " GROUP BY content_sha256 HAVING COUNT(*) > 1 ORDER BY content_sha256"
    groups = ledger.connection.execute(sql, params).fetchall()
    created = 0
    for group in groups:
        file_ids = sorted(group["file_ids"].split(","))
        canonical = file_ids[0]
        for duplicate in file_ids[1:]:
            add_relationship(
                ledger,
                source_file_id=duplicate,
                target_file_id=canonical,
                relation_type="exact-content-duplicate-of",
                authority="exact",
                provider="sha256",
                model="sha256",
                version="1",
                confidence=1.0,
                review_status="accepted",
                payload={"content_sha256": group["content_sha256"]},
            )
            created += 1
    return {"group_count": len(groups), "relationship_count": created}


def _perceptual_hash_band_keys(value: str, maximum_distance: int) -> list[tuple[int, int, int]]:
    """Return deterministic pigeonhole bands for a 64-bit Hamming threshold.

    A pair whose distance is at most ``maximum_distance`` shares at least one
    of ``maximum_distance + 1`` disjoint bands.  The bands only generate
    candidates; callers must still apply the exact Hamming predicate.
    """
    if len(value) != PERCEPTUAL_HASH_BITS // 4:
        raise ValueError("perceptual hashes must be 64-bit hexadecimal strings")
    try:
        encoded = int(value, 16)
    except ValueError as exc:
        raise ValueError("perceptual hashes must be 64-bit hexadecimal strings") from exc
    if maximum_distance >= PERCEPTUAL_HASH_BITS:
        return [(0, PERCEPTUAL_HASH_BITS, 0)]
    band_count = maximum_distance + 1
    base_width, extra_wide_bands = divmod(PERCEPTUAL_HASH_BITS, band_count)
    remaining = PERCEPTUAL_HASH_BITS
    keys = []
    for index in range(band_count):
        width = base_width + int(index < extra_wide_bands)
        remaining -= width
        keys.append((index, width, (encoded >> remaining) & ((1 << width) - 1)))
    return keys


def _band_candidate_pairs(
    candidates: list[tuple[str, tuple[Any, dict[str, Any]]]], *, hash_key: str,
    maximum_distance: int, max_pairwise_comparisons: int,
) -> set[tuple[str, str]]:
    """Build a bounded transient candidate cache; SQLite remains authority."""
    buckets: dict[tuple[int, int, int], list[str]] = {}
    for file_id, (_, payload) in candidates:
        value = payload[hash_key]
        if not isinstance(value, str):
            raise ValueError(f"perceptual hash payload is missing {hash_key}")
        for key in _perceptual_hash_band_keys(value, maximum_distance):
            buckets.setdefault(key, []).append(file_id)
    pairs: set[tuple[str, str]] = set()
    for members in buckets.values():
        for left_index, left_id in enumerate(members):
            for right_id in members[left_index + 1:]:
                pair = (left_id, right_id) if left_id < right_id else (right_id, left_id)
                if pair in pairs:
                    continue
                if len(pairs) >= max_pairwise_comparisons:
                    raise ValueError(
                        "near-duplicate candidate generation requires at least "
                        f"{len(pairs) + 1} comparisons, above the explicit budget of "
                        f"{max_pairwise_comparisons}; "
                        "narrow the root or raise the budget deliberately"
                    )
                pairs.add(pair)
    return pairs


def build_near_duplicate_relationships(
    ledger: Ledger, root_id: str | None = None, *, phash_distance: int = 10,
    dhash_distance: int = 10, max_files: int = 10_000,
    max_pairwise_comparisons: int = 2_000_000,
) -> dict[str, Any]:
    """Materialize reviewable visual similarity; never promote it to exact identity."""
    if not 0 <= phash_distance <= 64 or not 0 <= dhash_distance <= 64:
        raise ValueError("perceptual-hash distances must be between 0 and 64")
    if max_files < 1:
        raise ValueError("max_files must be positive")
    if max_pairwise_comparisons < 0:
        raise ValueError("max_pairwise_comparisons must be non-negative")
    params: list[Any] = []
    sql = """
        SELECT a.*, f.root_id, f.content_sha256 AS current_sha256
        FROM artifacts a JOIN files f ON f.file_id=a.file_id
        WHERE f.status='active' AND a.kind='media.perceptual-hash'
          AND a.status='completed'
    """
    if root_id:
        sql += " AND f.root_id=?"
        params.append(root_id)
    sql += " ORDER BY a.created_at DESC, a.artifact_id DESC"
    rows = ledger.connection.execute(sql, params).fetchall()
    latest: dict[str, tuple[Any, dict[str, Any]]] = {}
    for row in rows:
        if row["file_id"] in latest:
            continue
        current_input = row["current_sha256"]
        if current_input and row["input_hash"] != current_input:
            continue
        payload = json.loads(row["payload_json"])
        if isinstance(payload.get("phash"), str) and isinstance(payload.get("dhash"), str):
            latest[row["file_id"]] = (row, payload)
    if len(latest) > max_files:
        raise ValueError(
            f"near-duplicate pairwise comparison is capped at {max_files} files; narrow the root or raise the explicit limit"
        )
    candidates = sorted(latest.items())
    possible_comparisons = len(candidates) * (len(candidates) - 1) // 2
    # A qualifying relationship must satisfy both thresholds. Using the
    # stricter hash's pigeonhole bands is therefore complete: any qualifying
    # pair shares one selected band. The other hash remains an exact filter.
    candidate_hash, candidate_distance = (
        ("phash", phash_distance) if phash_distance <= dhash_distance
        else ("dhash", dhash_distance)
    )
    candidate_pairs = _band_candidate_pairs(
        candidates, hash_key=candidate_hash, maximum_distance=candidate_distance,
        max_pairwise_comparisons=max_pairwise_comparisons,
    )
    created = 0
    comparisons = 0
    for left_id, right_id in sorted(candidate_pairs):
        left_row, left = latest[left_id]
        right_row, right = latest[right_id]
        comparisons += 1
        if left_row["current_sha256"] and left_row["current_sha256"] == right_row["current_sha256"]:
            continue
        phash = hamming_distance(left["phash"], right["phash"])
        dhash = hamming_distance(left["dhash"], right["dhash"])
        if phash > phash_distance or dhash > dhash_distance:
            continue
        add_relationship(
            ledger, source_file_id=right_id, target_file_id=left_id,
            relation_type="near-visual-duplicate-of", authority="inferred",
            provider="pfi-perceptual-hash", model="dhash+phash", version="1",
            confidence=max(0.0, 1.0 - max(phash, dhash) / 64),
            evidence_artifact_id=right_row["artifact_id"], review_status="unreviewed",
            payload={
                "phash_distance": phash, "dhash_distance": dhash,
                "thresholds": {"phash": phash_distance, "dhash": dhash_distance},
                "source_artifact_id": right_row["artifact_id"],
                "target_artifact_id": left_row["artifact_id"],
            },
        )
        created += 1
    return {
        "candidate_file_count": len(candidates), "possible_comparison_count": possible_comparisons,
        "candidate_pair_count": len(candidate_pairs), "comparison_count": comparisons,
        "relationship_count": created, "phash_distance": phash_distance,
        "dhash_distance": dhash_distance,
        "comparison_budget": max_pairwise_comparisons,
        "candidate_strategy": f"{candidate_hash}-pigeonhole-bands-exact-dual-hamming",
    }


def link_artifact_input(
    ledger: Ledger,
    *,
    artifact_id: str,
    role: str,
    input_artifact_id: str | None = None,
    input_file_id: str | None = None,
    input_hash: str | None = None,
) -> dict[str, Any]:
    if not input_artifact_id and not input_file_id:
        raise ValueError("an input artifact or input file is required")
    if input_hash is None:
        if input_artifact_id:
            row = ledger.connection.execute("SELECT input_hash FROM artifacts WHERE artifact_id=?", (input_artifact_id,)).fetchone()
            if row is None:
                raise ValueError(f"unknown input artifact: {input_artifact_id}")
            input_hash = row["input_hash"]
        else:
            row = ledger.connection.execute("SELECT * FROM files WHERE file_id=?", (input_file_id,)).fetchone()
            if row is None:
                raise ValueError(f"unknown input file: {input_file_id}")
            input_hash = _current_input_hash(row)
    with ledger.transaction() as connection:
        connection.execute(
            """
            INSERT OR IGNORE INTO artifact_inputs(
                artifact_id, input_artifact_id, input_file_id, role, input_hash, created_at
            ) VALUES(?, ?, ?, ?, ?, ?)
            """,
            (artifact_id, input_artifact_id, input_file_id, role, input_hash, utc_now()),
        )
    return {"artifact_id": artifact_id, "role": role, "input_hash": input_hash}


def artifact_provenance(ledger: Ledger, artifact_id: str) -> dict[str, Any]:
    artifact = ledger.connection.execute("SELECT * FROM artifacts WHERE artifact_id=?", (artifact_id,)).fetchone()
    if artifact is None:
        raise ValueError(f"unknown artifact: {artifact_id}")
    inputs = ledger.connection.execute(
        "SELECT * FROM artifact_inputs WHERE artifact_id=? ORDER BY role, created_at", (artifact_id,)
    ).fetchall()
    return {"artifact": dict(artifact), "inputs": [dict(row) for row in inputs]}
