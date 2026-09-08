"""Append-only, bounded records of agent or tool inspection attempts.

Inspection records preserve what was examined and the source identity observed
at that time.  They are evidence only: this module neither reads sources nor
creates review decisions, selections, proposals, or mutation authority.
"""

from __future__ import annotations

import uuid
from typing import Any

from .contracts import validate_contract
from .db import Ledger
from .util import canonical_json, utc_now


INSPECTION_SCHEMA_VERSION = 1


def append_inspection_attempt(
    ledger: Ledger, record: dict[str, Any]
) -> dict[str, Any]:
    """Validate and durably append one immutable InspectionAttempt v1."""
    validated = validate_contract("inspection-attempt", record)
    for item in validated["scope"].get("ranges", []):
        if item["end"] < item["start"]:
            raise ValueError("inspection range end must be greater than or equal to start")
    recheck = validated["source_identity_recheck"]
    expected = recheck.get("expected", {})
    observed = recheck.get("observed", {})
    missing_observed_keys = set(expected) - set(observed)
    differences = [
        key for key in set(expected).intersection(observed)
        if expected[key] != observed[key]
    ]
    if recheck["status"] == "matched" and missing_observed_keys:
        raise ValueError("matched source identity recheck is missing observed identities")
    if recheck["status"] == "matched" and differences:
        raise ValueError("matched source identity recheck contains differing identities")
    if recheck["status"] == "changed" and not differences:
        raise ValueError("changed source identity recheck requires a differing identity")
    case_id = validated.get("case_id")
    if case_id is not None and ledger.connection.execute(
        "SELECT 1 FROM cases WHERE case_id=?", (case_id,)
    ).fetchone() is None:
        raise ValueError("unknown case_id")

    inspection_attempt_id = str(uuid.uuid4())
    subject = validated["subject"]
    ledger.connection.execute(
        """
        INSERT INTO inspection_attempts(
            inspection_attempt_id, case_id, schema_version, subject_kind,
            subject_handle, reason, actor, tool, tool_version, model,
            model_version, scope_json, findings_json, failures_json,
            fallbacks_json, source_identity_recheck_json, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            inspection_attempt_id, case_id, INSPECTION_SCHEMA_VERSION,
            subject["kind"], subject["handle"], validated["reason"],
            validated["actor"], validated["tool"], validated["tool_version"],
            validated["model"], validated["model_version"],
            canonical_json(validated["scope"]),
            canonical_json(validated.get("findings", [])),
            canonical_json(validated.get("failures", [])),
            canonical_json(validated.get("fallbacks", [])),
            canonical_json(validated["source_identity_recheck"]), utc_now(),
        ),
    )
    ledger.connection.commit()
    return {
        "inspection_attempt_id": inspection_attempt_id,
        "case_id": case_id,
        "subject": subject,
        "schema_version": INSPECTION_SCHEMA_VERSION,
    }
