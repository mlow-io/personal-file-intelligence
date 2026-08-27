from __future__ import annotations

import json
import subprocess
import uuid
from array import array
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .db import Ledger
from .evidence import extract_text, put_artifact
from .knowledge import evidence_coverage
from .media import process_media
from .sensitive import consensus_result
from .util import canonical_json, stable_hash, utc_now


VALID_ADAPTERS = {
    "builtin-text", "builtin-media", "builtin-sensitive-consensus",
    "command-json", "external-agent",
}
TERMINAL_ITEM_STATES = {"completed", "failed", "cancelled"}


def _load_json(source: str | Path | dict[str, Any]) -> dict[str, Any]:
    if isinstance(source, dict):
        return source
    return json.loads(Path(source).expanduser().read_text(encoding="utf-8"))


def register_provider(ledger: Ledger, source: str | Path | dict[str, Any]) -> dict[str, Any]:
    spec = _load_json(source)
    provider_id = str(spec["provider_id"]).strip()
    adapter = str(spec["adapter"]).strip()
    capabilities = spec.get("capabilities")
    config = spec.get("config", {})
    if not provider_id or adapter not in VALID_ADAPTERS:
        raise ValueError(f"provider adapter must be one of {sorted(VALID_ADAPTERS)}")
    if not isinstance(capabilities, list) or not capabilities:
        raise ValueError("provider capabilities must be a non-empty list")
    if adapter == "command-json":
        command = config.get("command")
        if not isinstance(command, list) or not command or not all(isinstance(value, str) for value in command):
            raise ValueError("command-json provider config requires a non-empty command string list")
    now = utc_now()
    ledger.connection.execute(
        """
        INSERT INTO providers(
            provider_id, display_name, adapter, capabilities_json, config_json,
            config_hash, enabled, created_at, updated_at
        ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(provider_id) DO UPDATE SET
            display_name=excluded.display_name, adapter=excluded.adapter,
            capabilities_json=excluded.capabilities_json, config_json=excluded.config_json,
            config_hash=excluded.config_hash, enabled=excluded.enabled,
            updated_at=excluded.updated_at
        """,
        (
            provider_id, spec.get("display_name", provider_id), adapter,
            canonical_json(capabilities), canonical_json(config), stable_hash(config),
            int(spec.get("enabled", True)), now, now,
        ),
    )
    ledger.connection.commit()
    return {"provider_id": provider_id, "adapter": adapter, "capabilities": capabilities}


def list_providers(ledger: Ledger) -> dict[str, Any]:
    rows = ledger.connection.execute("SELECT * FROM providers ORDER BY provider_id").fetchall()
    items = []
    for row in rows:
        item = dict(row)
        item["capabilities"] = json.loads(item.pop("capabilities_json"))
        item["config"] = json.loads(item.pop("config_json"))
        items.append(item)
    return {"providers": items}


def register_policy(ledger: Ledger, source: str | Path | dict[str, Any]) -> dict[str, Any]:
    spec = _load_json(source)
    name = str(spec["name"]).strip()
    version = str(spec.get("version", "1")).strip()
    tiers = spec.get("tiers")
    if not name or not isinstance(tiers, list) or not tiers:
        raise ValueError("policy requires name and non-empty tiers")
    for tier in tiers:
        if not tier.get("provider") or not isinstance(tier.get("kinds", ["*"]), list):
            raise ValueError("each tier requires provider and a kinds list")
        if int(tier.get("max_attempts", 1)) < 1:
            raise ValueError("max_attempts must be positive")
        minimum = tier.get("minimum_confidence")
        if minimum is not None and not 0 <= float(minimum) <= 1:
            raise ValueError("minimum_confidence must be between 0 and 1")
    definition_hash = stable_hash(spec)
    existing = ledger.connection.execute(
        "SELECT * FROM escalation_policies WHERE name=? AND version=?", (name, version)
    ).fetchone()
    if existing and existing["definition_hash"] != definition_hash:
        raise ValueError(f"policy {name}@{version} already exists with different content")
    policy_id = existing["policy_id"] if existing else str(uuid.uuid4())
    ledger.connection.execute(
        """
        INSERT OR IGNORE INTO escalation_policies(
            policy_id, name, version, definition_json, definition_hash, created_at
        ) VALUES(?, ?, ?, ?, ?, ?)
        """,
        (policy_id, name, version, canonical_json(spec), definition_hash, utc_now()),
    )
    ledger.connection.commit()
    return {"policy_id": policy_id, "name": name, "version": version, "tier_count": len(tiers)}


def list_policies(ledger: Ledger) -> dict[str, Any]:
    rows = ledger.connection.execute("SELECT * FROM escalation_policies ORDER BY name, version").fetchall()
    items = []
    for row in rows:
        item = dict(row)
        item["definition"] = json.loads(item.pop("definition_json"))
        items.append(item)
    return {"policies": items}


def _policy_row(ledger: Ledger, policy: str) -> Any:
    if "@" in policy:
        name, version = policy.rsplit("@", 1)
        row = ledger.connection.execute(
            "SELECT * FROM escalation_policies WHERE name=? AND version=?", (name, version)
        ).fetchone()
    else:
        row = ledger.connection.execute(
            "SELECT * FROM escalation_policies WHERE name=? ORDER BY created_at DESC LIMIT 1", (policy,)
        ).fetchone()
    if row is None:
        raise ValueError(f"unknown escalation policy: {policy}")
    return row


def _matching_tiers(definition: dict[str, Any], kind: str, required_provider: str | None) -> list[dict[str, Any]]:
    matches = []
    for tier in definition["tiers"]:
        kinds = tier.get("kinds", ["*"])
        if kind not in kinds and "*" not in kinds:
            continue
        if required_provider and tier["provider"] != required_provider:
            continue
        matches.append(tier)
    return matches


def _current_artifact_for_kind(ledger: Ledger, file_id: str, kind: str) -> Any:
    file_row = ledger.connection.execute(
        "SELECT content_sha256, byte_size, mtime_ns FROM files WHERE file_id=? AND status='active'",
        (file_id,),
    ).fetchone()
    if file_row is None:
        return None
    input_hash = file_row["content_sha256"] or stable_hash(
        {"size": file_row["byte_size"], "mtime_ns": file_row["mtime_ns"]}
    )
    return ledger.connection.execute(
        """
        SELECT * FROM artifacts WHERE file_id=? AND kind=? AND status='completed' AND input_hash=?
        ORDER BY created_at DESC LIMIT 1
        """,
        (file_id, kind, input_hash),
    ).fetchone()


def _dependency_kinds(requirement: dict[str, Any]) -> list[str]:
    values = requirement.get("config", {}).get("input_evidence", [])
    if not isinstance(values, list):
        raise ValueError("requirement config.input_evidence must be a list")
    return [str(value) for value in values]


def _dependencies_ready(ledger: Ledger, file_id: str, requirement: dict[str, Any]) -> bool:
    return all(_current_artifact_for_kind(ledger, file_id, kind) is not None for kind in _dependency_kinds(requirement))


def create_evidence_job(
    ledger: Ledger,
    *,
    workflow: str,
    policy: str,
    workflow_version: str | None = None,
    selection_id: str | None = None,
    root_id: str | None = None,
    job_id: str | None = None,
) -> dict[str, Any]:
    coverage = evidence_coverage(
        ledger, workflow=workflow, workflow_version=workflow_version,
        selection_id=selection_id, root_id=root_id,
    )
    policy_row = _policy_row(ledger, policy)
    definition = json.loads(policy_row["definition_json"])
    prepared: list[tuple[dict[str, Any], list[dict[str, Any]]]] = []
    for need in coverage["needs"]:
        tiers = _matching_tiers(definition, need["kind"], need.get("provider"))
        if not tiers:
            raise ValueError(f"policy has no tier for evidence kind {need['kind']}")
        for tier in tiers:
            provider = ledger.connection.execute(
                "SELECT enabled, capabilities_json FROM providers WHERE provider_id=?", (tier["provider"],)
            ).fetchone()
            if provider is None or not provider["enabled"]:
                raise ValueError(f"policy references missing or disabled provider: {tier['provider']}")
            capabilities = json.loads(provider["capabilities_json"])
            supported = {capability.get("kind") for capability in capabilities}
            if need["kind"] not in supported and "*" not in supported:
                raise ValueError(f"provider {tier['provider']} does not advertise {need['kind']}")
        prepared.append((need, tiers))
    job_id = job_id or str(uuid.uuid4())
    if ledger.connection.execute(
        "SELECT 1 FROM jobs WHERE job_id=?", (job_id,)
    ).fetchone() is not None:
        raise ValueError(f"job_id already exists: {job_id}")
    now = utc_now()
    request = {
        "workflow": workflow,
        "workflow_version": coverage["version"],
        "selection_id": selection_id,
        "root_id": root_id,
        "policy": f"{policy_row['name']}@{policy_row['version']}",
    }
    initial_state = "completed" if not prepared else "pending"
    with ledger.transaction() as connection:
        connection.execute(
            """
            INSERT INTO jobs(
                job_id, kind, provider, model, state, request_json, total_items,
                completed_items, failed_items, created_at, workflow, workflow_version,
                policy_id, completed_at
            ) VALUES(?, 'evidence-enrichment', 'escalation-policy', NULL, ?, ?, ?, 0, 0, ?, ?, ?, ?, ?)
            """,
            (job_id, initial_state, canonical_json(request), len(prepared), now, workflow,
             coverage["version"], policy_row["policy_id"], now if not prepared else None),
        )
        for need, tiers in prepared:
            first = tiers[0]
            requirement = {**need, "tiers": tiers}
            item_state = "pending" if _dependencies_ready(ledger, need["file_id"], requirement) else "blocked_dependency"
            connection.execute(
                """
                INSERT INTO job_items(
                    item_id, job_id, file_id, kind, state, tier_index, provider_id,
                    max_attempts, requirement_json, created_at, updated_at
                ) VALUES(?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?)
                """,
                (str(uuid.uuid4()), job_id, need["file_id"], need["kind"], item_state,
                 first["provider"], int(first.get("max_attempts", 1)),
                 canonical_json(requirement), now, now),
            )
    return {"job_id": job_id, "state": initial_state, "item_count": len(prepared), "coverage": coverage}


def _parse_time(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def recover_expired_leases(ledger: Ledger, job_id: str | None = None) -> int:
    params: list[Any] = [utc_now()]
    sql = """
        UPDATE job_items SET state='pending', lease_owner=NULL, lease_expires_at=NULL,
            last_error='worker lease expired; item returned to queue', updated_at=?
        WHERE state='running' AND lease_expires_at IS NOT NULL AND lease_expires_at < ?
    """
    params.append(utc_now())
    if job_id:
        sql += " AND job_id=?"
        params.append(job_id)
    cursor = ledger.connection.execute(sql, params)
    ledger.connection.commit()
    return cursor.rowcount


def _claim_item(ledger: Ledger, job_id: str, worker_id: str, lease_seconds: int) -> dict[str, Any] | None:
    recover_expired_leases(ledger, job_id)
    blocked = ledger.connection.execute(
        "SELECT item_id, file_id, requirement_json FROM job_items WHERE job_id=? AND state='blocked_dependency'",
        (job_id,),
    ).fetchall()
    for item in blocked:
        if _dependencies_ready(ledger, item["file_id"], json.loads(item["requirement_json"])):
            ledger.connection.execute(
                "UPDATE job_items SET state='pending', updated_at=? WHERE item_id=?",
                (utc_now(), item["item_id"]),
            )
    ledger.connection.commit()
    with ledger.transaction() as connection:
        row = connection.execute(
            """
            SELECT * FROM job_items WHERE job_id=? AND state='pending'
            ORDER BY tier_index, created_at LIMIT 1
            """,
            (job_id,),
        ).fetchone()
        if row is None:
            return None
        expires = (datetime.now(timezone.utc) + timedelta(seconds=lease_seconds)).isoformat()
        attempt_number = row["attempt_count"] + 1
        attempt_id = str(uuid.uuid4())
        request = json.loads(row["requirement_json"])
        connection.execute(
            """
            UPDATE job_items SET state='running', lease_owner=?, lease_expires_at=?,
                attempt_count=?, updated_at=? WHERE item_id=?
            """,
            (worker_id, expires, attempt_number, utc_now(), row["item_id"]),
        )
        connection.execute(
            """
            INSERT INTO job_attempts(
                attempt_id, item_id, attempt_number, tier_index, provider_id,
                worker_id, state, request_json, started_at
            ) VALUES(?, ?, ?, ?, ?, ?, 'running', ?, ?)
            """,
            (attempt_id, row["item_id"], attempt_number, row["tier_index"], row["provider_id"],
             worker_id, canonical_json(request), utc_now()),
        )
        result = dict(row)
        result.update({"attempt_id": attempt_id, "attempt_number": attempt_number})
        return result


def _file_request(ledger: Ledger, item: dict[str, Any]) -> dict[str, Any]:
    row = ledger.connection.execute(
        """
        SELECT f.*, r.path AS root_path FROM files f JOIN roots r ON r.root_id=f.root_id
        WHERE f.file_id=?
        """,
        (item["file_id"],),
    ).fetchone()
    if row is None or row["status"] != "active":
        raise ValueError(f"file is not active: {item['file_id']}")
    requirement = json.loads(item["requirement_json"])
    evidence_inputs = []
    input_kinds = _dependency_kinds(requirement)
    for kind in input_kinds:
        artifact = _current_artifact_for_kind(ledger, row["file_id"], str(kind))
        if artifact is None:
            raise ValueError(f"missing current input evidence {kind} for file {row['file_id']}")
        evidence_inputs.append(
            {
                "artifact_id": artifact["artifact_id"], "kind": artifact["kind"],
                "provider": artifact["provider"], "model": artifact["model"],
                "version": artifact["version"], "payload": json.loads(artifact["payload_json"]),
            }
        )
    return {
        "job_item_id": item["item_id"],
        "file_id": row["file_id"],
        "absolute_path": str(Path(row["root_path"]) / row["relative_path"]),
        "relative_path": row["relative_path"],
        "mime_type": row["mime_type"],
        "byte_size": row["byte_size"],
        "content_sha256": row["content_sha256"],
        "kind": item["kind"],
        "requirement": requirement,
        "evidence_inputs": evidence_inputs,
    }


def _execute_provider(ledger: Ledger, item: dict[str, Any]) -> dict[str, Any]:
    request = _file_request(ledger, item)
    return execute_provider_request(ledger, item["provider_id"], request)


def execute_provider_request(
    ledger: Ledger, provider_id: str, request: dict[str, Any]
) -> dict[str, Any]:
    """Execute one provider without granting it access to the ledger.

    Evaluation and enrichment share this adapter boundary. Providers receive only
    the explicit JSON request assembled by their caller.
    """
    provider = ledger.connection.execute(
        "SELECT * FROM providers WHERE provider_id=? AND enabled=1", (provider_id,)
    ).fetchone()
    if provider is None:
        raise ValueError(f"provider unavailable: {provider_id}")
    config = json.loads(provider["config_json"])
    if provider["adapter"] == "external-agent":
        return {"awaiting_external": True, "request": request}
    if provider["adapter"] == "builtin-text":
        text, extractor = extract_text(Path(request["absolute_path"]))
        return {
            "status": "completed", "confidence": 1.0, "model": "native", "version": "1",
            "payload": {"text": text, "character_count": len(text), "extractor": extractor},
        }
    if provider["adapter"] == "builtin-media":
        return process_media(
            Path(request["absolute_path"]), str(request["kind"]),
            ledger.path.parent / "derived", request.get("content_sha256"),
        )
    if provider["adapter"] == "builtin-sensitive-consensus":
        return consensus_result(request)
    command = list(config["command"])
    if config.get("repository_relative"):
        executable = Path(__file__).resolve().parents[2] / command[0]
        command[0] = str(executable)
    completed = subprocess.run(
        command, input=canonical_json(request), text=True, capture_output=True,
        timeout=int(config.get("timeout_seconds", 120)), check=True,
    )
    result = json.loads(completed.stdout)
    if not isinstance(result.get("payload"), dict):
        raise ValueError("command-json provider must return an object with payload")
    return result


def _tier_for_item(item: Any) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    requirement = json.loads(item["requirement_json"])
    tiers = requirement["tiers"]
    return tiers[item["tier_index"]], tiers


def _finish_result(ledger: Ledger, item: dict[str, Any], result: dict[str, Any]) -> str:
    tier, tiers = _tier_for_item(item)
    request = _file_request(ledger, item)
    confidence = result.get("confidence")
    minimum = tier.get("minimum_confidence")
    ambiguous = result.get("status") == "ambiguous" or result.get("payload", {}).get("decision") == "ambiguous"
    accepted = (bool(tier.get("accept_ambiguous")) or not ambiguous) and (
        minimum is None or (confidence is not None and float(confidence) >= float(minimum))
    )
    provider_row = ledger.connection.execute(
        "SELECT config_json FROM providers WHERE provider_id=?", (item["provider_id"],)
    ).fetchone()
    provider_config = json.loads(provider_row["config_json"]) if provider_row else {}
    payload = dict(result["payload"])
    embedding = payload.pop("embedding", None)
    if embedding is not None:
        if not isinstance(embedding, list) or not embedding:
            raise ValueError("embedding payload must be a non-empty number list")
        try:
            packed_embedding = array("f", (float(value) for value in embedding)).tobytes()
        except (TypeError, ValueError) as exc:
            raise ValueError("embedding payload contains a non-number") from exc
        payload["dimensions"] = len(embedding)
        payload.setdefault("dtype", "float32")
        payload.setdefault("normalization", "l2")
    artifact_id = put_artifact(
        ledger, file_id=item["file_id"], kind=item["kind"], provider=item["provider_id"],
        model=str(result.get("model", item["provider_id"])), version=str(result.get("version", "1")),
        payload=payload, confidence=confidence, config=provider_config,
        status=str(result.get("status", "completed")),
    )
    if embedding is not None:
        ledger.connection.execute(
            """
            INSERT INTO vector_artifacts(
                vector_id, artifact_id, dims, dtype, normalization, vector_blob, created_at
            ) VALUES(?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(artifact_id) DO UPDATE SET dims=excluded.dims, dtype=excluded.dtype,
                normalization=excluded.normalization, vector_blob=excluded.vector_blob,
                created_at=excluded.created_at
            """,
            (
                str(uuid.uuid4()), artifact_id, len(embedding), str(payload["dtype"]),
                str(payload["normalization"]), packed_embedding, utc_now(),
            ),
        )
    for evidence_input in request.get("evidence_inputs", []):
        role = f"evidence:{evidence_input['kind']}"
        input_row = ledger.connection.execute(
            "SELECT input_hash FROM artifacts WHERE artifact_id=?", (evidence_input["artifact_id"],)
        ).fetchone()
        ledger.connection.execute(
            """
            DELETE FROM artifact_inputs WHERE artifact_id=? AND role=?
                AND input_artifact_id=? AND input_file_id IS NULL
            """,
            (artifact_id, role, evidence_input["artifact_id"]),
        )
        ledger.connection.execute(
            """
            INSERT INTO artifact_inputs(
                artifact_id, input_artifact_id, input_file_id, role, input_hash, created_at
            ) VALUES(?, ?, NULL, ?, ?, ?)
            """,
            (
                artifact_id, evidence_input["artifact_id"], role,
                input_row["input_hash"], utc_now(),
            ),
        )
    now = utc_now()
    if accepted:
        state, next_provider, next_tier = "completed", item["provider_id"], item["tier_index"]
    elif item["tier_index"] + 1 < len(tiers):
        next_tier = item["tier_index"] + 1
        next_provider = tiers[next_tier]["provider"]
        state = "pending"
    else:
        state, next_provider, next_tier = "failed", item["provider_id"], item["tier_index"]
    ledger.connection.execute(
        """
        UPDATE job_items SET state=?, provider_id=?, tier_index=?, artifact_id=?,
            max_attempts=?, lease_owner=NULL, lease_expires_at=NULL, updated_at=?,
            completed_at=? WHERE item_id=?
        """,
        (state, next_provider, next_tier, artifact_id,
         int(tiers[next_tier].get("max_attempts", 1)), now,
         now if state in TERMINAL_ITEM_STATES else None, item["item_id"]),
    )
    ledger.connection.execute(
        "UPDATE job_attempts SET state=?, result_json=?, completed_at=? WHERE attempt_id=?",
        ("completed" if accepted else "escalated", canonical_json(result), now, item["attempt_id"]),
    )
    ledger.connection.commit()
    return state


def _finish_error(ledger: Ledger, item: dict[str, Any], error: Exception) -> str:
    _, tiers = _tier_for_item(item)
    if item["attempt_number"] < item["max_attempts"]:
        state, next_tier, next_provider = "pending", item["tier_index"], item["provider_id"]
    elif item["tier_index"] + 1 < len(tiers):
        next_tier = item["tier_index"] + 1
        next_provider = tiers[next_tier]["provider"]
        state = "pending"
    else:
        state, next_tier, next_provider = "failed", item["tier_index"], item["provider_id"]
    now = utc_now()
    ledger.connection.execute(
        """
        UPDATE job_items SET state=?, provider_id=?, tier_index=?, max_attempts=?,
            lease_owner=NULL, lease_expires_at=NULL, last_error=?, updated_at=?, completed_at=?
        WHERE item_id=?
        """,
        (state, next_provider, next_tier, int(tiers[next_tier].get("max_attempts", 1)),
         str(error), now, now if state == "failed" else None, item["item_id"]),
    )
    ledger.connection.execute(
        "UPDATE job_attempts SET state='failed', error=?, completed_at=? WHERE attempt_id=?",
        (str(error), now, item["attempt_id"]),
    )
    ledger.connection.commit()
    return state


def _refresh_job(ledger: Ledger, job_id: str) -> dict[str, Any]:
    counts = {
        row["state"]: row["count"]
        for row in ledger.connection.execute(
            "SELECT state, COUNT(*) AS count FROM job_items WHERE job_id=? GROUP BY state", (job_id,)
        ).fetchall()
    }
    total = sum(counts.values())
    completed = counts.get("completed", 0)
    failed = counts.get("failed", 0)
    if counts.get("running"):
        state = "running"
    elif counts.get("pending"):
        state = "pending"
    elif counts.get("awaiting_external"):
        state = "awaiting_external"
    elif counts.get("blocked_dependency"):
        state = "blocked_dependency"
    elif completed + failed + counts.get("cancelled", 0) == total:
        state = "completed" if failed == 0 else ("partially_completed" if completed else "failed")
    else:
        state = "pending"
    now = utc_now()
    ledger.connection.execute(
        """
        UPDATE jobs SET state=?, completed_items=?, failed_items=?,
            started_at=COALESCE(started_at, ?), completed_at=? WHERE job_id=?
        """,
        (state, completed, failed, now, now if state in {"completed", "partially_completed", "failed"} else None, job_id),
    )
    ledger.connection.commit()
    return {"job_id": job_id, "state": state, "counts": counts, "total_items": total}


def run_job(
    ledger: Ledger, job_id: str, *, worker_id: str, limit: int | None = None, lease_seconds: int = 300
) -> dict[str, Any]:
    if ledger.connection.execute("SELECT 1 FROM jobs WHERE job_id=?", (job_id,)).fetchone() is None:
        raise ValueError(f"unknown job: {job_id}")
    processed = 0
    external_requests: list[dict[str, Any]] = []
    while limit is None or processed < limit:
        item = _claim_item(ledger, job_id, worker_id, lease_seconds)
        if item is None:
            break
        try:
            result = _execute_provider(ledger, item)
            if result.get("awaiting_external"):
                now = utc_now()
                ledger.connection.execute(
                    """
                    UPDATE job_items SET state='awaiting_external', lease_owner=NULL,
                        lease_expires_at=NULL, updated_at=? WHERE item_id=?
                    """,
                    (now, item["item_id"]),
                )
                ledger.connection.execute(
                    "UPDATE job_attempts SET state='awaiting_external', result_json=? WHERE attempt_id=?",
                    (canonical_json(result["request"]), item["attempt_id"]),
                )
                ledger.connection.commit()
                external_requests.append(result["request"])
            else:
                _finish_result(ledger, item, result)
        except (OSError, ValueError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
            _finish_error(ledger, item, exc)
        processed += 1
    status = _refresh_job(ledger, job_id)
    return {**status, "processed": processed, "external_requests": external_requests}


def import_external_results(ledger: Ledger, source: str | Path) -> dict[str, Any]:
    path = Path(source).expanduser().resolve(strict=True)
    imported = 0
    errors: list[dict[str, Any]] = []
    affected_jobs: set[str] = set()
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            result = json.loads(line)
            item = ledger.connection.execute(
                "SELECT * FROM job_items WHERE item_id=? AND state='awaiting_external'", (result["job_item_id"],)
            ).fetchone()
            if item is None:
                raise ValueError("job item is not awaiting an external result")
            attempt = ledger.connection.execute(
                "SELECT attempt_id, attempt_number FROM job_attempts WHERE item_id=? ORDER BY attempt_number DESC LIMIT 1",
                (item["item_id"],),
            ).fetchone()
            mutable = dict(item)
            mutable.update({"attempt_id": attempt["attempt_id"], "attempt_number": attempt["attempt_number"]})
            _finish_result(ledger, mutable, result)
            imported += 1
            affected_jobs.add(item["job_id"])
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            errors.append({"line": line_number, "error": str(exc)})
    statuses = [_refresh_job(ledger, job_id) for job_id in sorted(affected_jobs)]
    return {"imported_count": imported, "error_count": len(errors), "errors": errors[:25], "jobs": statuses}


def cancel_job(ledger: Ledger, job_id: str) -> dict[str, Any]:
    now = utc_now()
    with ledger.transaction() as connection:
        job = connection.execute("SELECT state FROM jobs WHERE job_id=?", (job_id,)).fetchone()
        if job is None:
            raise ValueError(f"unknown job: {job_id}")
        connection.execute(
            """
            UPDATE job_items SET state='cancelled', lease_owner=NULL, lease_expires_at=NULL,
                updated_at=?, completed_at=? WHERE job_id=? AND state NOT IN ('completed','failed','cancelled')
            """,
            (now, now, job_id),
        )
        connection.execute("UPDATE jobs SET state='cancelled', cancelled_at=? WHERE job_id=?", (now, job_id))
    return {"job_id": job_id, "state": "cancelled"}


def job_details(ledger: Ledger, job_id: str) -> dict[str, Any]:
    job = ledger.connection.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
    if job is None:
        raise ValueError(f"unknown job: {job_id}")
    items = ledger.connection.execute(
        "SELECT * FROM job_items WHERE job_id=? ORDER BY created_at, item_id", (job_id,)
    ).fetchall()
    return {"job": dict(job), "items": [dict(row) for row in items]}
