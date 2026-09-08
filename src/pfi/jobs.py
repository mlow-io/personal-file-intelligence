from __future__ import annotations

import json
import math
import os
import subprocess
import uuid
from array import array
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from .db import Ledger
from .cloud import execute_cloud_json
from .contracts import validate_contract
from .evidence import extract_text_verified, put_artifact, reuse_content_evidence
from .knowledge import evidence_coverage
from .media import process_media
from .resources import PROFILES, ResourceAdmissionError, admit, normalize_resources
from .sensitive import consensus_result
from .util import canonical_json, stable_hash, utc_now
from .worker import PersistentJSONLWorker


VALID_ADAPTERS = {
    "builtin-text", "builtin-media", "builtin-sensitive-consensus",
    "command-json", "external-agent", "persistent-jsonl", "cloud-json",
}
TERMINAL_ITEM_STATES = {"completed", "failed", "cancelled"}
MAX_SEGMENT_TOKENS = 512
MAX_SEGMENTS_PER_FILE = 64
MAX_SEGMENTS_PER_JOB = 1_000


def _load_json(source: str | Path | dict[str, Any]) -> dict[str, Any]:
    if isinstance(source, dict):
        return source
    return json.loads(Path(source).expanduser().read_text(encoding="utf-8"))


def register_provider(ledger: Ledger, source: str | Path | dict[str, Any]) -> dict[str, Any]:
    spec = dict(validate_contract("provider-manifest", _load_json(source)))
    provider_id = str(spec["provider_id"]).strip()
    adapter = str(spec["adapter"]).strip()
    capabilities = spec.get("capabilities")
    config = spec.get("config", {})
    if not provider_id or adapter not in VALID_ADAPTERS:
        raise ValueError(f"provider adapter must be one of {sorted(VALID_ADAPTERS)}")
    if not isinstance(capabilities, list) or not capabilities:
        raise ValueError("provider capabilities must be a non-empty list")
    if adapter in {"command-json", "persistent-jsonl"}:
        command = config.get("command")
        if not isinstance(command, list) or not command or not all(isinstance(value, str) for value in command):
            raise ValueError(f"{adapter} provider config requires a non-empty command string list")
    if adapter == "cloud-json":
        required = {"transport", "endpoint", "credential_env", "model_id", "prompt_template"}
        missing = sorted(key for key in required if not str(config.get(key, "")).strip())
        if missing:
            raise ValueError(f"cloud-json provider config missing: {', '.join(missing)}")
        if not bool(config.get("text_only")) or not bool(config.get("tools_disabled")):
            raise ValueError("cloud-json providers must be text-only with tools disabled")
    spec["resources"] = normalize_resources(adapter, spec.get("resources"))
    now = utc_now()
    manifest_hash = stable_hash(spec)
    release = ledger.connection.execute(
        "SELECT * FROM provider_releases WHERE manifest_hash=?", (manifest_hash,)
    ).fetchone()
    provider_release_id = release["provider_release_id"] if release else str(uuid.uuid4())
    with ledger.transaction() as connection:
        connection.execute(
            """
            INSERT OR IGNORE INTO provider_releases(
                provider_release_id, provider_id, adapter, capabilities_json, config_json,
                config_hash, manifest_json, manifest_hash, created_at
            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                provider_release_id,
                provider_id,
                adapter,
                canonical_json(capabilities),
                canonical_json(config),
                stable_hash(config),
                canonical_json(spec),
                manifest_hash,
                now,
            ),
        )
        connection.execute(
            """
            INSERT INTO providers(
                provider_id, display_name, adapter, capabilities_json, config_json,
                config_hash, enabled, created_at, updated_at, current_release_id
            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(provider_id) DO UPDATE SET
                display_name=excluded.display_name, adapter=excluded.adapter,
                capabilities_json=excluded.capabilities_json, config_json=excluded.config_json,
                config_hash=excluded.config_hash, enabled=excluded.enabled,
                updated_at=excluded.updated_at, current_release_id=excluded.current_release_id
            """,
            (
                provider_id, spec.get("display_name", provider_id), adapter,
                canonical_json(capabilities), canonical_json(config), stable_hash(config),
                int(spec.get("enabled", True)), now, now, provider_release_id,
            ),
        )
    return {
        "provider_id": provider_id,
        "provider_release_id": provider_release_id,
        "manifest_hash": manifest_hash,
        "adapter": adapter,
        "capabilities": capabilities,
    }


def list_providers(ledger: Ledger) -> dict[str, Any]:
    rows = ledger.connection.execute("SELECT * FROM providers ORDER BY provider_id").fetchall()
    items = []
    for row in rows:
        item = dict(row)
        item["capabilities"] = json.loads(item.pop("capabilities_json"))
        item["config"] = json.loads(item.pop("config_json"))
        items.append(item)
    return {"providers": items}


def set_provider_enabled(ledger: Ledger, provider_id: str, *, enabled: bool) -> dict[str, Any]:
    """Explicitly arm or disarm a registered provider without changing its release."""
    row = ledger.connection.execute(
        "SELECT provider_id, current_release_id FROM providers WHERE provider_id=?", (provider_id,)
    ).fetchone()
    if row is None:
        raise ValueError(f"provider unavailable: {provider_id}")
    ledger.connection.execute(
        "UPDATE providers SET enabled=?, updated_at=? WHERE provider_id=?",
        (int(enabled), utc_now(), provider_id),
    )
    ledger.connection.commit()
    return {"provider_id": provider_id, "enabled": enabled, "provider_release_id": row["current_release_id"]}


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


def _segmenter_config(requirement: dict[str, Any]) -> dict[str, Any]:
    """Validate the hard bounds that make document-vector work admissible."""
    config = requirement.get("config", {})
    if not isinstance(config, dict):
        raise ValueError("requirement config must be an object")
    segmenter = config.get("segmenter", {})
    if not isinstance(segmenter, dict):
        raise ValueError("segmenter configuration must be an object")
    source_kinds = segmenter.get("source_kinds", [])
    if not isinstance(source_kinds, list) or not source_kinds or not all(
        isinstance(value, str) and value for value in source_kinds
    ):
        raise ValueError("segment source_kinds must be a non-empty string list")
    input_kinds = _dependency_kinds(requirement)
    if not input_kinds or not set(source_kinds).intersection(input_kinds):
        raise ValueError("segmenter must allow at least one declared input evidence source")
    try:
        max_tokens = int(segmenter.get("max_tokens", 384))
        max_segments = int(segmenter.get("max_segments_per_file", MAX_SEGMENTS_PER_FILE))
        max_total = int(segmenter.get("max_total_segments", MAX_SEGMENTS_PER_JOB))
    except (TypeError, ValueError) as exc:
        raise ValueError("segmenter limits must be integers") from exc
    if not 1 <= max_tokens <= MAX_SEGMENT_TOKENS:
        raise ValueError(f"segment max_tokens must be within 1..{MAX_SEGMENT_TOKENS}")
    if not 1 <= max_segments <= MAX_SEGMENTS_PER_FILE:
        raise ValueError(f"segment max_segments_per_file must be within 1..{MAX_SEGMENTS_PER_FILE}")
    if not 1 <= max_total <= MAX_SEGMENTS_PER_JOB:
        raise ValueError(f"segment max_total_segments must be within 1..{MAX_SEGMENTS_PER_JOB}")
    return segmenter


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
    if not coverage.get("workflow_release_id"):
        raise ValueError(
            f"workflow {coverage['workflow']}@{coverage['version']} must be registered as an immutable release"
        )
    definition = json.loads(policy_row["definition_json"])
    prepared: list[tuple[dict[str, Any], list[dict[str, Any]]]] = []
    for need in coverage["needs"]:
        if need["kind"] == "embedding.text.segment":
            _segmenter_config(need)
        tiers = _matching_tiers(definition, need["kind"], need.get("provider"))
        if not tiers:
            raise ValueError(f"policy has no tier for evidence kind {need['kind']}")
        resolved_tiers: list[dict[str, Any]] = []
        for tier in tiers:
            provider = ledger.connection.execute(
                """
                SELECT enabled, capabilities_json, current_release_id
                FROM providers WHERE provider_id=?
                """,
                (tier["provider"],),
            ).fetchone()
            if provider is None or not provider["enabled"] or not provider["current_release_id"]:
                raise ValueError(f"policy references missing or disabled provider: {tier['provider']}")
            capabilities = json.loads(provider["capabilities_json"])
            supported = {capability.get("kind") for capability in capabilities}
            if need["kind"] not in supported and "*" not in supported:
                raise ValueError(f"provider {tier['provider']} does not advertise {need['kind']}")
            resolved_tiers.append(
                {**tier, "provider_release_id": provider["current_release_id"]}
            )
        prepared.append((need, resolved_tiers))
    job_id = job_id or str(uuid.uuid4())
    if ledger.connection.execute(
        "SELECT 1 FROM jobs WHERE job_id=?", (job_id,)
    ).fetchone() is not None:
        raise ValueError(f"job_id already exists: {job_id}")
    now = utc_now()
    request = {
        "workflow": workflow,
        "workflow_version": coverage["version"],
        "workflow_release_id": coverage["workflow_release_id"],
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
                policy_id, completed_at, workflow_release_id
            ) VALUES(?, 'evidence-enrichment', 'escalation-policy', NULL, ?, ?, ?, 0, 0, ?, ?, ?, ?, ?, ?)
            """,
            (
                job_id,
                initial_state,
                canonical_json(request),
                len(prepared),
                now,
                workflow,
                coverage["version"],
                policy_row["policy_id"],
                now if not prepared else None,
                coverage["workflow_release_id"],
            ),
        )
        for need, tiers in prepared:
            first = tiers[0]
            requirement = {**need, "tiers": tiers}
            item_state = "pending" if _dependencies_ready(ledger, need["file_id"], requirement) else "blocked_dependency"
            connection.execute(
                """
                INSERT INTO job_items(
                    item_id, job_id, file_id, kind, state, tier_index, provider_id,
                    max_attempts, requirement_json, created_at, updated_at,
                    provider_release_id
                ) VALUES(?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?)
                """,
                (str(uuid.uuid4()), job_id, need["file_id"], need["kind"], item_state,
                 first["provider"], int(first.get("max_attempts", 1)),
                 canonical_json(requirement), now, now, first["provider_release_id"]),
            )
    return {"job_id": job_id, "state": initial_state, "item_count": len(prepared), "coverage": coverage}


def _parse_time(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def recover_expired_leases(ledger: Ledger, job_id: str | None = None) -> int:
    now = utc_now()
    where = "state='running' AND lease_expires_at IS NOT NULL AND lease_expires_at < ?"
    lease_params: list[Any] = [now]
    if job_id:
        where += " AND job_id=?"
        lease_params.append(job_id)
    with ledger.transaction() as connection:
        # A recovered lease is a durable event, not a silently overwritten
        # running attempt.  The retry receives a fresh attempt number when it
        # is claimed again.
        connection.execute(
            f"""
            UPDATE job_attempts SET state='expired_lease',
                error=COALESCE(error, 'worker lease expired; item returned to queue'),
                completed_at=?
            WHERE state='running' AND item_id IN (
                SELECT item_id FROM job_items WHERE {where}
            )
            """,
            (now, *lease_params),
        )
        cursor = connection.execute(
            f"""
            UPDATE job_items SET state='pending', lease_owner=NULL, lease_expires_at=NULL,
                last_error='worker lease expired; item returned to queue', updated_at=?
            WHERE {where}
            """,
            (now, *lease_params),
        )
    return cursor.rowcount


def _materialize_reused_provenance(
    ledger: Ledger, *, artifact_id: str, file_id: str, requirement: dict[str, Any]
) -> None:
    """Give a reused content artifact the target occurrence and input edges."""
    file_row = ledger.connection.execute(
        "SELECT content_sha256 FROM files WHERE file_id=? AND status='active'", (file_id,)
    ).fetchone()
    if file_row is None or not file_row["content_sha256"]:
        raise ValueError("content reuse requires an active SHA-256-pinned file")
    now = utc_now()
    ledger.connection.execute(
        """
        INSERT OR IGNORE INTO artifact_inputs(
            artifact_id, input_artifact_id, input_file_id, role, input_hash, created_at
        ) VALUES(?, NULL, ?, 'source:file', ?, ?)
        """,
        (artifact_id, file_id, file_row["content_sha256"], now),
    )
    for kind in _dependency_kinds(requirement):
        source = _current_artifact_for_kind(ledger, file_id, kind)
        if source is None:
            raise ValueError(f"missing current input evidence {kind} for reused artifact")
        ledger.connection.execute(
            """
            INSERT OR IGNORE INTO artifact_inputs(
                artifact_id, input_artifact_id, input_file_id, role, input_hash, created_at
            ) VALUES(?, ?, NULL, ?, ?, ?)
            """,
            (artifact_id, source["artifact_id"], f"evidence:{kind}", source["input_hash"], now),
        )


def _claim_item(
    ledger: Ledger, job_id: str, worker_id: str, lease_seconds: int,
    compatible_job_ids: tuple[str, ...] | None = None,
) -> dict[str, Any] | None:
    """Claim one item from an executor-owned, explicitly bounded job set."""
    job_ids = compatible_job_ids or (job_id,)
    placeholders = ", ".join("?" for _ in job_ids)
    for candidate_job_id in job_ids:
        recover_expired_leases(ledger, candidate_job_id)
    reusable = ledger.connection.execute(
        f"""
        SELECT * FROM job_items
        WHERE job_id IN ({placeholders}) AND state IN ('pending', 'blocked_dependency')
        ORDER BY created_at, item_id LIMIT 128
        """,
        job_ids,
    ).fetchall()
    for candidate in reusable:
        requirement = json.loads(candidate["requirement_json"])
        if requirement.get("config", {}).get("evidence_scope") != "content":
            continue
        segmenter = _segmenter_config(requirement) if candidate["kind"] == "embedding.text.segment" else {}
        max_total_segments = (
            int(segmenter.get("max_total_segments", 1000))
            if candidate["kind"] == "embedding.text.segment"
            else None
        )
        try:
            with ledger.transaction() as connection:
                artifact_id = reuse_content_evidence(
                    ledger,
                    file_id=candidate["file_id"],
                    kind=candidate["kind"],
                    provider=candidate["provider_id"],
                    provider_release_id=candidate["provider_release_id"],
                    job_id=candidate["job_id"],
                    max_total_segments=max_total_segments,
                )
                if artifact_id is not None:
                    _materialize_reused_provenance(
                        ledger, artifact_id=artifact_id, file_id=candidate["file_id"], requirement=requirement
                    )
                    now = utc_now()
                    connection.execute(
                        """
                        UPDATE job_items SET state='completed', artifact_id=?, completed_at=?,
                            updated_at=?, lease_owner=NULL, lease_expires_at=NULL
                        WHERE item_id=? AND state IN ('pending', 'blocked_dependency')
                        """,
                        (artifact_id, now, now, candidate["item_id"]),
                    )
        except ValueError as exc:
            # Reuse is normally an optimization, but copying an already-derived
            # document's chunks must honor the same per-job persistence bound as
            # a freshly computed result.  Record the limit breach as a terminal
            # item failure instead of allowing it to escape the job loop.
            if not str(exc).startswith("segment job would store "):
                raise
            now = utc_now()
            with ledger.transaction() as connection:
                connection.execute(
                    """
                    UPDATE job_items SET state='failed', last_error=?, completed_at=?,
                        updated_at=?, lease_owner=NULL, lease_expires_at=NULL
                    WHERE item_id=? AND state IN ('pending', 'blocked_dependency')
                    """,
                    (str(exc), now, now, candidate["item_id"]),
                )
    blocked = ledger.connection.execute(
        f"""
        SELECT item_id, file_id, requirement_json FROM job_items
        WHERE job_id IN ({placeholders}) AND state='blocked_dependency' ORDER BY created_at, item_id LIMIT 128
        """,
        job_ids,
    ).fetchall()
    for item in blocked:
        if _dependencies_ready(ledger, item["file_id"], json.loads(item["requirement_json"])):
            ledger.connection.execute(
                "UPDATE job_items SET state='pending', updated_at=? WHERE item_id=?",
                (utc_now(), item["item_id"]),
            )
    ledger.connection.commit()
    with ledger.transaction() as connection:
        candidates = connection.execute(
            f"""
            SELECT * FROM job_items WHERE job_id IN ({placeholders}) AND state='pending'
            ORDER BY tier_index, created_at, item_id LIMIT 128
            """,
            job_ids,
        ).fetchall()
        # Work independent prerequisites ahead of ready dependent items at the
        # same escalation tier.  This lets a bounded persistent provider claim
        # several newly-unblocked dependent documents together instead of
        # alternating one prerequisite and one singleton dependent request.
        row = next(
            (
                candidate for candidate in candidates
                if not _dependency_kinds(json.loads(candidate["requirement_json"]))
            ),
            candidates[0] if candidates else None,
        )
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
                worker_id, state, request_json, started_at, provider_release_id
            ) VALUES(?, ?, ?, ?, ?, ?, 'running', ?, ?, ?)
            """,
            (
                attempt_id,
                row["item_id"],
                attempt_number,
                row["tier_index"],
                row["provider_id"],
                worker_id,
                canonical_json(request),
                utc_now(),
                row["provider_release_id"],
            ),
        )
        result = dict(row)
        result.update({"attempt_id": attempt_id, "attempt_number": attempt_number})
        return result


def _persistent_resources(ledger: Ledger, item: dict[str, Any]) -> dict[str, Any] | None:
    """Return the pinned batch declaration only for a persistent worker item."""
    row = ledger.connection.execute(
        "SELECT adapter, manifest_json FROM provider_releases WHERE provider_release_id=? AND provider_id=?",
        (item["provider_release_id"], item["provider_id"]),
    ).fetchone()
    if row is None or row["adapter"] != "persistent-jsonl":
        return None
    resources = normalize_resources(row["adapter"], json.loads(row["manifest_json"]).get("resources"))
    return resources if resources["supports_batch"] else None


def _batch_bounds(
    resources: dict[str, Any], *, profile: str, limits: dict[str, int] | None,
) -> tuple[int, int]:
    """Intersect provider and active aggregate queue limits before claiming."""
    if profile not in PROFILES:
        raise ValueError(f"unknown resource profile: {profile}")
    budget = {**PROFILES[profile], **(limits or {})}
    if int(budget["max_queue_items"]) < 1 or int(budget["max_queue_bytes"]) < 1:
        raise ValueError("aggregate queue limits must both be positive")
    return (
        min(int(resources["max_batch_items"]), int(budget["max_queue_items"])),
        min(int(resources["max_batch_input_bytes"]), int(budget["max_queue_bytes"])),
    )


def _batch_contract_key(requirement_json: str) -> str:
    """Drop occurrence fields while retaining the declared evidence contract."""
    requirement = dict(json.loads(requirement_json))
    for key in ("file_id", "relative_path", "state"):
        requirement.pop(key, None)
    return canonical_json(requirement)


def _claim_compatible_persistent_items(
    ledger: Ledger, first: dict[str, Any], *, worker_id: str, lease_seconds: int,
    max_items: int, max_source_bytes: int, compatible_job_ids: tuple[str, ...] | None = None,
) -> list[dict[str, Any]]:
    """Claim a bounded same-contract batch without weakening durable item state.

    A batch is transient: every member still gets its own lease and append-only
    attempt before the provider sees it.  The requirement contract excluding
    occurrence-only fields is part of compatibility, which keeps configuration
    and dependency semantics pinned when a provider supports several modes.
    """
    selected = [first]
    used_bytes = int(first.get("byte_size") or 0)
    contract_key = _batch_contract_key(first["requirement_json"])
    job_ids = compatible_job_ids or (first["job_id"],)
    placeholders = ", ".join("?" for _ in job_ids)
    rows = ledger.connection.execute(
        f"""
        SELECT ji.*, f.byte_size
        FROM job_items ji JOIN files f ON f.file_id=ji.file_id
        WHERE ji.job_id IN ({placeholders}) AND ji.state='pending'
          AND ji.provider_id=? AND ji.provider_release_id=? AND ji.kind=?
          AND ji.tier_index=? AND f.status='active'
        ORDER BY ji.created_at, ji.item_id
        LIMIT ?
        """,
        (
            *job_ids, first["provider_id"], first["provider_release_id"], first["kind"],
            first["tier_index"], max(0, max_items - 1),
        ),
    ).fetchall()
    for row in rows:
        candidate = dict(row)
        if _batch_contract_key(candidate["requirement_json"]) != contract_key:
            continue
        source_bytes = int(candidate["byte_size"] or 0)
        if used_bytes + source_bytes > max_source_bytes:
            continue
        with ledger.transaction() as connection:
            current = connection.execute(
                "SELECT * FROM job_items WHERE item_id=? AND state='pending'", (candidate["item_id"],)
            ).fetchone()
            if current is None:
                continue
            expires = (datetime.now(timezone.utc) + timedelta(seconds=lease_seconds)).isoformat()
            attempt_number = current["attempt_count"] + 1
            attempt_id = str(uuid.uuid4())
            request = json.loads(current["requirement_json"])
            connection.execute(
                """
                UPDATE job_items SET state='running', lease_owner=?, lease_expires_at=?,
                    attempt_count=?, updated_at=? WHERE item_id=? AND state='pending'
                """,
                (worker_id, expires, attempt_number, utc_now(), current["item_id"]),
            )
            connection.execute(
                """
                INSERT INTO job_attempts(
                    attempt_id, item_id, attempt_number, tier_index, provider_id,
                    worker_id, state, request_json, started_at, provider_release_id
                ) VALUES(?, ?, ?, ?, ?, ?, 'running', ?, ?, ?)
                """,
                (
                    attempt_id, current["item_id"], attempt_number, current["tier_index"],
                    current["provider_id"], worker_id, canonical_json(request), utc_now(),
                    current["provider_release_id"],
                ),
            )
        claimed = dict(current)
        claimed.update({"attempt_id": attempt_id, "attempt_number": attempt_number, "byte_size": source_bytes})
        selected.append(claimed)
        used_bytes += source_bytes
    return selected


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
    path = Path(row["root_path"]) / row["relative_path"]
    stat = path.stat()
    input_identity = {
        "device": stat.st_dev,
        "inode": stat.st_ino,
        "byte_size": stat.st_size,
        "mtime_ns": stat.st_mtime_ns,
        "content_sha256": row["content_sha256"],
    }
    catalog_identity = {
        "device": row["device"],
        "inode": row["inode"],
        "byte_size": row["byte_size"],
        "mtime_ns": row["mtime_ns"],
        "content_sha256": row["content_sha256"],
    }
    if input_identity != catalog_identity:
        raise ValueError(f"stale catalog identity for file {row['file_id']}; rescan before enrichment")
    return {
        "schema_version": 1,
        "request_id": item["item_id"],
        "job_item_id": item["item_id"],
        "file_id": row["file_id"],
        "absolute_path": str(path),
        "relative_path": row["relative_path"],
        "mime_type": row["mime_type"],
        "byte_size": row["byte_size"],
        "content_sha256": row["content_sha256"],
        "input_identity": input_identity,
        "kind": item["kind"],
        "requirement": requirement,
        "evidence_inputs": evidence_inputs,
    }


def _execute_provider(
    ledger: Ledger,
    item: dict[str, Any],
    *,
    resource_profile: str = "balanced",
    resource_limits: dict[str, int] | None = None,
    worker_runtimes: dict[str, PersistentJSONLWorker] | None = None,
    allow_cloud_text: bool = False,
) -> dict[str, Any]:
    request = _file_request(ledger, item)
    item["input_identity"] = request["input_identity"]
    item["provider_request"] = request
    return execute_provider_request(
        ledger,
        item["provider_id"],
        request,
        provider_release_id=item.get("provider_release_id"),
        resource_profile=resource_profile,
        resource_limits=resource_limits,
        worker_runtimes=worker_runtimes,
        allow_cloud_text=allow_cloud_text,
    )


def _execute_persistent_batch(
    ledger: Ledger, items: list[dict[str, Any]], *, resources: dict[str, Any],
    resource_profile: str, resource_limits: dict[str, int] | None,
    worker_runtimes: dict[str, PersistentJSONLWorker],
) -> tuple[list[tuple[dict[str, Any], dict[str, Any]]], list[tuple[dict[str, Any], Exception]]]:
    """Run a temporary persistent-worker batch while retaining item isolation.

    Request construction and admission remain per item.  A malformed or stale
    member is completed as its own failure and never prevents valid siblings
    from reaching the worker.  A worker-level failure is returned for each
    submitted member so normal retry/escalation logic stays per-item.
    """
    provider = ledger.connection.execute(
        """
        SELECT * FROM provider_releases
        WHERE provider_release_id=? AND provider_id=? AND adapter='persistent-jsonl'
        """,
        (items[0]["provider_release_id"], items[0]["provider_id"]),
    ).fetchone()
    if provider is None:
        return [], [(item, ValueError("pinned persistent provider release is missing")) for item in items]
    config = json.loads(provider["config_json"])
    runtime = worker_runtimes.get(items[0]["provider_release_id"])
    if runtime is None:
        runtime = PersistentJSONLWorker(
            list(config["command"]), timeout_seconds=int(config.get("timeout_seconds", 120)),
            repository_relative=bool(config.get("repository_relative", False)),
            expected_ready=config.get("worker_ready_contract"),
            stderr_tail_bytes=int(config.get("stderr_tail_bytes", 4096)),
        )
        worker_runtimes[items[0]["provider_release_id"]] = runtime
    prepared: list[tuple[dict[str, Any], dict[str, Any], dict[str, Any]]] = []
    errors: list[tuple[dict[str, Any], Exception]] = []
    source_bytes = 0
    resident = bool(runtime.process is not None and runtime.process.poll() is None and runtime.ready is not None)
    for item in items:
        try:
            request = _file_request(ledger, item)
            item["input_identity"] = request["input_identity"]
            item["provider_request"] = request
            item_admission = admit(
                resources, input_bytes=int(request.get("byte_size") or 0), profile=resource_profile,
                limits=resource_limits, resident_model=resident,
            )
            if source_bytes + int(request.get("byte_size") or 0) > resources["max_batch_input_bytes"]:
                raise ResourceAdmissionError("compatible batch source bytes exceed the provider ceiling", retryable=False)
            source_bytes += int(request.get("byte_size") or 0)
            prepared.append((item, request, item_admission))
            resident = True
        except (OSError, ValueError, ResourceAdmissionError) as exc:
            errors.append((item, exc))
    if not prepared:
        return [], errors
    try:
        results = runtime.execute(
            [request for _, request, _ in prepared],
            max_batch_items=resources["max_batch_items"], max_batch_bytes=resources["max_batch_input_bytes"],
        )
    except (OSError, ValueError, subprocess.SubprocessError, TimeoutError) as exc:
        return [], errors + [(item, exc) for item, _, _ in prepared]
    completed: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for (item, _request, item_admission), result in zip(prepared, results, strict=True):
        measurements = dict(result.get("measurements", {}))
        measurements.update({
            "resource_admission": item_admission,
            "batch_item_count": len(prepared),
            "batch_source_bytes": source_bytes,
            "batch_provider_release_id": item["provider_release_id"],
        })
        result["measurements"] = measurements
        completed.append((item, validate_contract("provider-result", result)))
    return completed, errors


def execute_provider_request(
    ledger: Ledger,
    provider_id: str,
    request: dict[str, Any],
    *,
    provider_release_id: str | None = None,
    resource_profile: str = "balanced",
    resource_limits: dict[str, int] | None = None,
    worker_runtimes: dict[str, PersistentJSONLWorker] | None = None,
    allow_cloud_text: bool = False,
) -> dict[str, Any]:
    """Execute one provider without granting it access to the ledger.

    Evaluation and enrichment share this adapter boundary. Providers receive only
    the explicit JSON request assembled by their caller.
    """
    validate_contract("provider-request", request)
    enabled = ledger.connection.execute(
        "SELECT enabled, current_release_id FROM providers WHERE provider_id=?", (provider_id,)
    ).fetchone()
    if enabled is None or not enabled["enabled"]:
        raise ValueError(f"provider unavailable: {provider_id}")
    release_id = provider_release_id or enabled["current_release_id"]
    provider = ledger.connection.execute(
        """
        SELECT * FROM provider_releases
        WHERE provider_release_id=? AND provider_id=?
        """,
        (release_id, provider_id),
    ).fetchone()
    if provider is None:
        raise ValueError(f"provider release unavailable: {provider_id}@{release_id}")
    supported = {value.get("kind") for value in json.loads(provider["capabilities_json"])}
    if request["kind"] not in supported and "*" not in supported:
        raise ValueError(f"provider release {provider_id}@{release_id} does not advertise {request['kind']}")
    config = json.loads(provider["config_json"])
    manifest = json.loads(provider["manifest_json"])
    resources = normalize_resources(provider["adapter"], manifest.get("resources"))
    owns_runtime = worker_runtimes is None
    runtimes = worker_runtimes if worker_runtimes is not None else {}
    existing_runtime = runtimes.get(release_id) if provider["adapter"] == "persistent-jsonl" else None
    resident_worker_reuse = bool(
        existing_runtime is not None
        and existing_runtime.process is not None
        and existing_runtime.process.poll() is None
        and existing_runtime.ready is not None
    )
    admission = admit(
        resources,
        input_bytes=int(request.get("byte_size") or 0),
        profile=resource_profile,
        limits=resource_limits,
        resident_model=resident_worker_reuse,
    )
    if provider["adapter"] == "external-agent":
        return {"awaiting_external": True, "request": request}
    if provider["adapter"] == "cloud-json":
        if not allow_cloud_text:
            raise ValueError("cloud-json execution requires explicit allow_cloud_text")
        result = execute_cloud_json(ledger, request, config)
        measurements = dict(result.get("measurements", {}))
        measurements["resource_admission"] = admission
        result["measurements"] = measurements
        return validate_contract("provider-result", result)
    if provider["adapter"] == "persistent-jsonl":
        runtime = existing_runtime
        if runtime is None:
            runtime = PersistentJSONLWorker(
                list(config["command"]),
                timeout_seconds=int(config.get("timeout_seconds", 120)),
                repository_relative=bool(config.get("repository_relative", False)),
                expected_ready=config.get("worker_ready_contract"),
                stderr_tail_bytes=int(config.get("stderr_tail_bytes", 4096)),
            )
            runtimes[release_id] = runtime
        try:
            result = runtime.execute(
                [request],
                max_batch_items=resources["max_batch_items"],
                max_batch_bytes=resources["max_batch_input_bytes"],
            )[0]
        finally:
            if owns_runtime:
                runtime.close()
        measurements = dict(result.get("measurements", {}))
        measurements["resource_admission"] = admission
        result["measurements"] = measurements
        return validate_contract("provider-result", result)
    if provider["adapter"] == "builtin-text":
        text, extractor, source_sha256 = extract_text_verified(
            Path(request["absolute_path"]),
            max_bytes=int(config.get("max_extracted_bytes", 2_000_000)),
            max_pdf_pages=int(config.get("max_pdf_pages", 100)),
        )
        if source_sha256 != request.get("content_sha256"):
            raise ValueError("text source bytes do not match the pinned catalog hash")
        result = {
            "schema_version": 1, "status": "completed", "confidence": 1.0,
            "model": "native", "version": "1",
            "payload": {"text": text, "character_count": len(text), "extractor": extractor},
            "measurements": {"source_content_sha256": source_sha256},
        }
    elif provider["adapter"] == "builtin-media":
        result = process_media(
            Path(request["absolute_path"]), str(request["kind"]),
            ledger.path.parent / "derived", request.get("content_sha256"),
            max_pixels=int(config.get("max_image_pixels", 40_000_000)),
        )
    elif provider["adapter"] == "builtin-sensitive-consensus":
        result = consensus_result(request)
    else:
        command = list(config["command"])
        if config.get("repository_relative"):
            executable = Path(__file__).resolve().parents[2] / command[0]
            command[0] = str(executable)
        completed = subprocess.run(
            command, input=canonical_json(request), text=True, capture_output=True,
            timeout=int(config.get("timeout_seconds", 120)), check=True,
        )
        result = json.loads(completed.stdout)
    validated = validate_contract("provider-result", result)
    measurements = dict(validated.get("measurements", {}))
    measurements["resource_admission"] = admission
    validated["measurements"] = measurements
    return validate_contract("provider-result", validated)


def _tier_for_item(item: Any) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    requirement = json.loads(item["requirement_json"])
    tiers = requirement["tiers"]
    return tiers[item["tier_index"]], tiers


def _completion_checkpoint(_name: str) -> None:
    """Test seam used to prove that partial completion writes roll back."""


def _assert_input_identity(ledger: Ledger, item: dict[str, Any]) -> None:
    expected = item.get("input_identity")
    request = item.get("provider_request")
    if not expected or not request:
        raise ValueError("provider input identity was not retained for completion")
    row = ledger.connection.execute(
        "SELECT device, inode, byte_size, mtime_ns, content_sha256, status FROM files WHERE file_id=?",
        (item["file_id"],),
    ).fetchone()
    if row is None or row["status"] != "active":
        raise ValueError(f"file is no longer active: {item['file_id']}")
    catalog = {key: row[key] for key in expected}
    try:
        stat = os.stat(request["absolute_path"])
    except OSError as exc:
        raise ValueError(f"provider input disappeared before commit: {item['file_id']}") from exc
    disk = {
        "device": stat.st_dev,
        "inode": stat.st_ino,
        "byte_size": stat.st_size,
        "mtime_ns": stat.st_mtime_ns,
        "content_sha256": row["content_sha256"],
    }
    if catalog != expected or disk != expected:
        raise ValueError(f"provider input changed before commit: {item['file_id']}")


def _segment_vector_rows(
    item: dict[str, Any], payload: dict[str, Any],
) -> list[tuple[int, str, int, int, str, int, int, str, str, bytes]]:
    """Validate a bounded multi-vector provider result before it reaches SQLite.

    Segment text stays in the source evidence artifact.  A segment result may
    carry only an immutable locator, its text digest, and its vector.
    """
    segments = payload.pop("segments", None)
    if item["kind"] != "embedding.text.segment":
        if segments is not None:
            raise ValueError("only embedding.text.segment may return segment vectors")
        return []
    if "embedding" in payload:
        raise ValueError("segment embedding result must not also return a file vector")
    if not isinstance(segments, list) or not segments:
        raise ValueError("segment embedding result requires a non-empty segments list")
    requirement = json.loads(item["requirement_json"])
    segmenter = _segmenter_config(requirement)
    max_segments = int(segmenter.get("max_segments_per_file", 64))
    max_tokens = int(segmenter.get("max_tokens", 384))
    if not 1 <= max_segments <= MAX_SEGMENTS_PER_FILE or not 1 <= max_tokens <= MAX_SEGMENT_TOKENS:
        raise ValueError("segmenter limits are outside the supported range")
    if len(segments) > max_segments:
        raise ValueError(f"segment result has {len(segments)} segments above per-file limit {max_segments}")
    configured_source_kinds = segmenter["source_kinds"]
    source_kinds = {str(value) for value in configured_source_kinds}
    request = item.get("provider_request", {})
    available_sources = {
        str(evidence.get("kind")) for evidence in request.get("evidence_inputs", [])
    }
    rows: list[tuple[int, str, int, int, str, int, int, str, str, bytes]] = []
    previous_end = 0
    dims: int | None = None
    for ordinal, segment in enumerate(segments):
        if not isinstance(segment, dict) or int(segment.get("ordinal", -1)) != ordinal:
            raise ValueError("segment ordinals must be contiguous and start at zero")
        source_kind = str(segment.get("source_kind", ""))
        if source_kind not in available_sources or (source_kinds and source_kind not in source_kinds):
            raise ValueError("segment source kind is not a declared current evidence input")
        start = int(segment.get("character_start", -1))
        end = int(segment.get("character_end", -1))
        if start < previous_end or end <= start:
            raise ValueError("segment character ranges must be ordered and non-overlapping")
        previous_end = end
        text_sha256 = str(segment.get("text_sha256", ""))
        if len(text_sha256) != 64 or any(value not in "0123456789abcdef" for value in text_sha256):
            raise ValueError("segment text_sha256 must be a lowercase SHA-256 digest")
        token_count = int(segment.get("token_count", 0))
        if not 1 <= token_count <= max_tokens:
            raise ValueError("segment token count exceeds the pinned segmenter limit")
        vector = segment.get("embedding")
        if not isinstance(vector, list) or not vector:
            raise ValueError("segment embedding must be a non-empty number list")
        try:
            values = [float(value) for value in vector]
        except (TypeError, ValueError) as exc:
            raise ValueError("segment embedding contains a non-number") from exc
        if not all(math.isfinite(value) for value in values):
            raise ValueError("segment embedding contains a non-finite number")
        if dims is None:
            dims = len(values)
        elif dims != len(values):
            raise ValueError("segment embeddings must use one shared dimension")
        dtype = str(segment.get("dtype", "float32"))
        normalization = str(segment.get("normalization", "l2"))
        rows.append((
            ordinal, source_kind, start, end, text_sha256, token_count, len(values),
            dtype, normalization, array("f", values).tobytes(),
        ))
    payload.update({
        "segment_count": len(rows), "dimensions": dims, "dtype": "float32",
        "normalization": "l2", "segmenter_version": str(segmenter.get("version", "1")),
    })
    return rows


def _finish_result(ledger: Ledger, item: dict[str, Any], result: dict[str, Any]) -> str:
    tier, tiers = _tier_for_item(item)
    request = item.get("provider_request")
    if request is None:
        raise ValueError("provider request missing at completion")
    confidence = result.get("confidence")
    minimum = tier.get("minimum_confidence")
    ambiguous = result.get("status") == "ambiguous" or result.get("payload", {}).get("decision") == "ambiguous"
    accepted = result.get("status") != "failed" and (bool(tier.get("accept_ambiguous")) or not ambiguous) and (
        minimum is None or (confidence is not None and float(confidence) >= float(minimum))
    )
    provider_row = ledger.connection.execute(
        "SELECT config_json FROM provider_releases WHERE provider_release_id=? AND provider_id=?",
        (item["provider_release_id"], item["provider_id"]),
    ).fetchone()
    if provider_row is None:
        raise ValueError(f"pinned provider release is missing: {item['provider_release_id']}")
    provider_config = json.loads(provider_row["config_json"])
    result_hash = stable_hash({
        key: result.get(key) for key in ("status", "confidence", "model", "version", "payload")
    })
    payload = dict(result["payload"])
    segment_rows = _segment_vector_rows(item, payload)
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
    now = utc_now()
    if accepted:
        state, next_provider, next_tier = "completed", item["provider_id"], item["tier_index"]
    elif item["tier_index"] + 1 < len(tiers):
        next_tier = item["tier_index"] + 1
        next_provider = tiers[next_tier]["provider"]
        state = "pending"
    else:
        state, next_provider, next_tier = "failed", item["provider_id"], item["tier_index"]
    next_release = tiers[next_tier]["provider_release_id"]
    requirement = json.loads(item["requirement_json"])
    content_scope = requirement.get("config", {}).get("evidence_scope") == "content"
    _assert_input_identity(ledger, item)
    with ledger.transaction() as connection:
        artifact_id = put_artifact(
            ledger, file_id=item["file_id"], kind=item["kind"], provider=item["provider_id"],
            model=str(result.get("model", item["provider_id"])), version=str(result.get("version", "1")),
            payload=payload, confidence=confidence, config=provider_config,
            status=str(result.get("status", "completed")),
            provider_release_id=item["provider_release_id"], content_scope=content_scope,
            result_hash=result_hash,
        )
        _completion_checkpoint("artifact")
        # Every job-owned artifact is anchored to the exact catalogued source
        # file as well as to any upstream evidence.  `artifacts.file_id` is
        # useful for lookup, but an immutable provenance edge makes the source
        # identity explicit to an inspector without reconstructing it from the
        # artifact row.  The edge is written in the same transaction as the
        # artifact, vector, job item, and attempt state so a completed artifact
        # can never be observed without its source binding.
        connection.execute(
            """
            INSERT OR IGNORE INTO artifact_inputs(
                artifact_id, input_artifact_id, input_file_id, role, input_hash, created_at
            ) VALUES(?, NULL, ?, 'source:file', ?, ?)
            """,
            (artifact_id, item["file_id"], request["content_sha256"], now),
        )
        _completion_checkpoint("source-provenance")
        if embedding is not None:
            connection.execute(
                """
                INSERT INTO vector_artifacts(
                    vector_id, artifact_id, dims, dtype, normalization, vector_blob, created_at
                ) VALUES(?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(artifact_id) DO NOTHING
                """,
                (
                    str(uuid.uuid4()), artifact_id, len(embedding), str(payload["dtype"]),
                    str(payload["normalization"]), packed_embedding, now,
                ),
            )
        _completion_checkpoint("vector")
        if segment_rows:
            requirement = json.loads(item["requirement_json"])
            segmenter = _segmenter_config(requirement)
            max_total = int(segmenter.get("max_total_segments", 1000))
            existing_count = connection.execute(
                "SELECT COUNT(*) FROM segment_vector_artifacts WHERE job_id=?", (item["job_id"],)
            ).fetchone()[0]
            if existing_count + len(segment_rows) > max_total:
                raise ValueError(
                    f"segment job would store {existing_count + len(segment_rows)} vectors above explicit limit {max_total}"
                )
            for ordinal, source_kind, start, end, text_sha256, token_count, dims, dtype, normalization, blob in segment_rows:
                connection.execute(
                    """
                    INSERT INTO segment_vector_artifacts(
                        segment_vector_id, artifact_id, job_id, ordinal, source_kind,
                        character_start, character_end, text_sha256, token_count, dims,
                        dtype, normalization, vector_blob, created_at
                    ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(artifact_id, ordinal) DO NOTHING
                    """,
                    (
                        str(uuid.uuid4()), artifact_id, item["job_id"], ordinal, source_kind,
                        start, end, text_sha256, token_count, dims, dtype, normalization,
                        blob, now,
                    ),
                )
            result.setdefault("measurements", {})["segment_count"] = len(segment_rows)
            result["measurements"]["segment_vector_bytes"] = sum(len(row[-1]) for row in segment_rows)
        _completion_checkpoint("segment-vectors")
        for evidence_input in request.get("evidence_inputs", []):
            role = f"evidence:{evidence_input['kind']}"
            input_row = connection.execute(
                "SELECT input_hash FROM artifacts WHERE artifact_id=?", (evidence_input["artifact_id"],)
            ).fetchone()
            if input_row is None:
                raise ValueError(f"input artifact disappeared: {evidence_input['artifact_id']}")
            connection.execute(
                """
                INSERT OR IGNORE INTO artifact_inputs(
                    artifact_id, input_artifact_id, input_file_id, role, input_hash, created_at
                ) VALUES(?, ?, NULL, ?, ?, ?)
                """,
                (artifact_id, evidence_input["artifact_id"], role, input_row["input_hash"], now),
            )
        _completion_checkpoint("provenance")
        connection.execute(
            """
            UPDATE job_items SET state=?, provider_id=?, tier_index=?, artifact_id=?,
                provider_release_id=?, max_attempts=?, lease_owner=NULL, lease_expires_at=NULL,
                updated_at=?, completed_at=? WHERE item_id=?
            """,
            (
                state, next_provider, next_tier, artifact_id, next_release,
                int(tiers[next_tier].get("max_attempts", 1)), now,
                now if state in TERMINAL_ITEM_STATES else None, item["item_id"],
            ),
        )
        _completion_checkpoint("item")
        connection.execute(
            """
            UPDATE job_attempts SET state=?, result_json=?, measurements_json=?, completed_at=?
            WHERE attempt_id=?
            """,
            (
                "completed" if accepted else "escalated", canonical_json(result),
                canonical_json(result.get("measurements", {})), now, item["attempt_id"],
            ),
        )
        _completion_checkpoint("attempt")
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
    next_release = tiers[next_tier]["provider_release_id"]
    now = utc_now()
    with ledger.transaction() as connection:
        connection.execute(
            """
            UPDATE job_items SET state=?, provider_id=?, tier_index=?, max_attempts=?,
                provider_release_id=?, lease_owner=NULL, lease_expires_at=NULL,
                last_error=?, updated_at=?, completed_at=?
            WHERE item_id=?
            """,
            (state, next_provider, next_tier, int(tiers[next_tier].get("max_attempts", 1)),
             next_release, str(error), now, now if state == "failed" else None, item["item_id"]),
        )
        connection.execute(
            "UPDATE job_attempts SET state='failed', error=?, completed_at=? WHERE attempt_id=?",
            (str(error), now, item["attempt_id"]),
        )
    return state


def _pause_for_resources(ledger: Ledger, item: dict[str, Any], error: Exception) -> None:
    now = utc_now()
    with ledger.transaction() as connection:
        connection.execute(
            """
            UPDATE job_items SET state='pending', lease_owner=NULL, lease_expires_at=NULL,
                last_error=?, updated_at=? WHERE item_id=?
            """,
            (str(error), now, item["item_id"]),
        )
        connection.execute(
            """
            UPDATE job_attempts SET state='paused_resource', error=?, completed_at=?
            WHERE attempt_id=?
            """,
            (str(error), now, item["attempt_id"]),
        )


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


def _committed_item_event(ledger: Ledger, item_id: str) -> dict[str, str | None]:
    """Return the compact downstream-release event after an item transaction commits."""
    row = ledger.connection.execute(
        """
        SELECT job_id, item_id, file_id, kind, state, artifact_id
        FROM job_items WHERE item_id=?
        """,
        (item_id,),
    ).fetchone()
    if row is None:
        raise ValueError(f"completed job item disappeared: {item_id}")
    return {
        "job_id": row["job_id"],
        "job_item_id": row["item_id"],
        "file_id": row["file_id"],
        "kind": row["kind"],
        "state": row["state"],
        "artifact_id": row["artifact_id"],
    }


def _emit_committed_item(
    ledger: Ledger,
    item_id: str,
    callback: Callable[[dict[str, str | None]], None] | None,
    errors: list[dict[str, str]],
) -> None:
    """Notify a scheduler only after durable completion; callback failures are non-mutating."""
    if callback is None:
        return
    event = _committed_item_event(ledger, item_id)
    try:
        callback(event)
    except Exception as exc:
        # The item and its evidence were committed before notification.  A
        # transient scheduler failure must not turn durable success into a
        # failed job item or roll back the completed transaction.
        errors.append({"job_item_id": item_id, "error": str(exc)})


def close_worker_runtimes(worker_runtimes: dict[str, PersistentJSONLWorker]) -> None:
    """Close an executor-owned persistent-worker session deterministically."""
    for runtime in worker_runtimes.values():
        runtime.close()


def run_job(
    ledger: Ledger, job_id: str, *, worker_id: str, limit: int | None = None,
    lease_seconds: int = 300, resource_profile: str = "balanced",
    resource_limits: dict[str, int] | None = None,
    allow_cloud_text: bool = False,
    worker_runtimes: dict[str, PersistentJSONLWorker] | None = None,
    on_item_complete: Callable[[dict[str, str | None]], None] | None = None,
    compatible_job_ids: tuple[str, ...] | None = None,
) -> dict[str, Any]:
    job_ids = compatible_job_ids or (job_id,)
    if job_id not in job_ids:
        raise ValueError("compatible job set must include the requested job")
    for candidate_job_id in job_ids:
        if ledger.connection.execute("SELECT 1 FROM jobs WHERE job_id=?", (candidate_job_id,)).fetchone() is None:
            raise ValueError(f"unknown job: {candidate_job_id}")
    processed = 0
    external_requests: list[dict[str, Any]] = []
    completion_callback_errors: list[dict[str, str]] = []
    resource_pause: dict[str, Any] | None = None
    owns_worker_runtimes = worker_runtimes is None
    runtimes = worker_runtimes if worker_runtimes is not None else {}
    try:
        while limit is None or processed < limit:
            item = _claim_item(
                ledger, job_id, worker_id, lease_seconds, compatible_job_ids=job_ids,
            )
            if item is None:
                break
            resources = _persistent_resources(ledger, item)
            if resources is not None:
                batch_items, batch_source_bytes = _batch_bounds(
                    resources, profile=resource_profile, limits=resource_limits,
                )
                remaining = batch_items if limit is None else min(
                    batch_items, limit - processed
                )
                items = _claim_compatible_persistent_items(
                    ledger, item, worker_id=worker_id, lease_seconds=lease_seconds,
                    max_items=remaining, max_source_bytes=batch_source_bytes,
                    compatible_job_ids=job_ids,
                )
                completed, errors = _execute_persistent_batch(
                    ledger, items, resources=resources, resource_profile=resource_profile,
                    resource_limits=resource_limits, worker_runtimes=runtimes,
                )
                for completed_item, result in completed:
                    try:
                        _finish_result(ledger, completed_item, result)
                        _emit_committed_item(
                            ledger, completed_item["item_id"], on_item_complete,
                            completion_callback_errors,
                        )
                    except (OSError, ValueError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
                        _finish_error(ledger, completed_item, exc)
                for failed_item, error in errors:
                    if isinstance(error, ResourceAdmissionError) and error.retryable:
                        _pause_for_resources(ledger, failed_item, error)
                        resource_pause = {"item_id": failed_item["item_id"], "reason": str(error)}
                    else:
                        _finish_error(ledger, failed_item, error)
                processed += len(items)
                if resource_pause is not None:
                    break
                continue
            try:
                kwargs: dict[str, Any] = {
                    "resource_profile": resource_profile, "resource_limits": resource_limits,
                    "worker_runtimes": runtimes,
                }
                # Keep the ordinary local execution call shape stable for
                # adapters and test seams; cloud is an extra explicit mode.
                if allow_cloud_text:
                    kwargs["allow_cloud_text"] = True
                result = _execute_provider(ledger, item, **kwargs)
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
                    _emit_committed_item(
                        ledger, item["item_id"], on_item_complete,
                        completion_callback_errors,
                    )
            except ResourceAdmissionError as exc:
                if exc.retryable:
                    _pause_for_resources(ledger, item, exc)
                    resource_pause = {"item_id": item["item_id"], "reason": str(exc)}
                    break
                _finish_error(ledger, item, exc)
            except (OSError, ValueError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
                _finish_error(ledger, item, exc)
            processed += 1
    finally:
        if owns_worker_runtimes:
            close_worker_runtimes(runtimes)
    status = _refresh_job(ledger, job_id)
    return {
        **status, "processed": processed, "external_requests": external_requests,
        "resource_pause": resource_pause,
        "completion_callback_errors": completion_callback_errors,
    }


def run_compatible_jobs(
    ledger: Ledger, job_ids: list[str], *, worker_id: str,
    resource_profile: str = "balanced", resource_limits: dict[str, int] | None = None,
    worker_runtimes: dict[str, PersistentJSONLWorker] | None = None,
) -> dict[str, dict[str, Any]]:
    """Drain an explicit RunSpec release set, batching only compatible items.

    The executor supplies durable job IDs; this helper never discovers other
    queued jobs. Each selected item retains its own lease, attempt, validation,
    and completion transaction even when its provider request shares a batch.
    """
    unique_job_ids = tuple(dict.fromkeys(job_ids))
    if not unique_job_ids:
        return {}
    combined = run_job(
        ledger, unique_job_ids[0], worker_id=worker_id,
        resource_profile=resource_profile, resource_limits=resource_limits,
        worker_runtimes=worker_runtimes, compatible_job_ids=unique_job_ids,
    )
    results = {
        candidate_job_id: _refresh_job(ledger, candidate_job_id)
        for candidate_job_id in unique_job_ids
    }
    if (pause := combined["resource_pause"]) is not None:
        row = ledger.connection.execute(
            "SELECT job_id FROM job_items WHERE item_id=?", (pause["item_id"],)
        ).fetchone()
        if row is not None and row["job_id"] in results:
            results[row["job_id"]]["resource_pause"] = pause
    return results


def import_external_results(ledger: Ledger, source: str | Path) -> dict[str, Any]:
    path = Path(source).expanduser().resolve(strict=True)
    imported = 0
    errors: list[dict[str, Any]] = []
    affected_jobs: set[str] = set()
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            result = validate_contract("review-result", json.loads(line))
            item = ledger.connection.execute(
                "SELECT * FROM job_items WHERE item_id=? AND state='awaiting_external'", (result["job_item_id"],)
            ).fetchone()
            if item is None:
                raise ValueError("job item is not awaiting an external result")
            attempt = ledger.connection.execute(
                """
                SELECT attempt_id, attempt_number, result_json FROM job_attempts
                WHERE item_id=? ORDER BY attempt_number DESC LIMIT 1
                """,
                (item["item_id"],),
            ).fetchone()
            mutable = dict(item)
            provider_request = json.loads(attempt["result_json"])
            mutable.update({
                "attempt_id": attempt["attempt_id"],
                "attempt_number": attempt["attempt_number"],
                "provider_request": provider_request,
                "input_identity": provider_request.get("input_identity"),
            })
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
        if job["state"] == "cancelled":
            return {"job_id": job_id, "state": "cancelled"}
        if job["state"] in {"completed", "partially_completed", "failed"}:
            raise ValueError("cannot cancel a terminal job")
        connection.execute(
            """
            UPDATE job_attempts SET state='cancelled',
                error=COALESCE(error, 'job cancelled by request'), completed_at=?
            WHERE state IN ('running', 'awaiting_external') AND item_id IN (
                SELECT item_id FROM job_items WHERE job_id=?
            )
            """,
            (now, job_id),
        )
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
