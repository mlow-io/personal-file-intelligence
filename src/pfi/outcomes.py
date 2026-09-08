"""Append-only, bounded case outcome and dependency-impact receipts."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

from .cases import _case_row, _event
from .contracts import validate_contract
from .db import Ledger
from .reviews import review_counts
from .summaries import _bounded, _decode_cursor
from .util import canonical_json, utc_now


OUTCOME_SCHEMA_VERSION = 1


def _load_json(source: str | Path | dict[str, Any]) -> dict[str, Any]:
    if isinstance(source, dict):
        return source
    return json.loads(Path(source).expanduser().read_text(encoding="utf-8"))


def record_case_outcome(
    ledger: Ledger, case_id: str, source: str | Path | dict[str, Any],
) -> dict[str, Any]:
    """Append a receipt; it reports work and impact but grants no authority."""
    _case_row(ledger, case_id)
    outcome = validate_contract("case-outcome", _load_json(source))
    case_outcome_id = str(uuid.uuid4())
    now = utc_now()
    with ledger.transaction() as connection:
        connection.execute(
            """
            INSERT INTO case_outcomes(
                case_outcome_id, case_id, schema_version, goal_status, summary,
                actor, work_json, source_changes_json, impacts_json, recovery_json,
                resource_savings_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                case_outcome_id, case_id, OUTCOME_SCHEMA_VERSION, outcome["goal_status"],
                outcome["summary"], outcome["actor"], canonical_json(outcome["work"]),
                canonical_json(outcome["source_changes"]), canonical_json(outcome["impacts"]),
                canonical_json(outcome.get("recovery", [])),
                canonical_json(outcome["resource_savings"]), now,
            ),
        )
        _event(connection, case_id, "note", outcome["actor"], {
            "kind": "case-outcome-recorded", "case_outcome_id": case_outcome_id,
            "goal_status": outcome["goal_status"],
        })
    return {
        "case_outcome_id": case_outcome_id, "case_id": case_id,
        "goal_status": outcome["goal_status"], "schema_version": OUTCOME_SCHEMA_VERSION,
        "note": "outcome receipts report state only; they cannot approve, mint, or mutate",
    }


def case_outcomes(
    ledger: Ledger, case_id: str, *, cursor: str | None = None,
    limit: int = 25, max_bytes: int = 131_072,
) -> dict[str, Any]:
    """Return cursor-paged receipt history plus compact current case context."""
    case = _case_row(ledger, case_id)
    try:
        after = int(_decode_cursor(cursor) or 0)
    except ValueError as exc:
        raise ValueError("invalid case outcome cursor") from exc
    limit = max(1, min(int(limit), 200))
    rows = ledger.connection.execute(
        """
        SELECT rowid, * FROM case_outcomes
        WHERE case_id=? AND rowid>? ORDER BY rowid LIMIT ?
        """, (case_id, after, limit + 1),
    ).fetchall()
    items = [
        {
            "cursor_key": str(row["rowid"]), "case_outcome_id": row["case_outcome_id"],
            "goal_status": row["goal_status"], "summary": row["summary"],
            "actor": row["actor"], "work": json.loads(row["work_json"]),
            "source_changes": json.loads(row["source_changes_json"]),
            "impacts": json.loads(row["impacts_json"]),
            "recovery": json.loads(row["recovery_json"]),
            "resource_savings": json.loads(row["resource_savings_json"]),
            "created_at": row["created_at"],
        }
        for row in rows[:limit]
    ]
    return _bounded(
        {
            "schema_version": OUTCOME_SCHEMA_VERSION,
            "summary_type": "case-outcomes",
            "case_id": case_id,
            "case_status": case["status"],
            "review_counts": review_counts(ledger, case_id),
            "note": "receipts preserve reported impact; recomputation remains an explicit bounded action",
        },
        items, more=len(rows) > limit,
        last_key=items[-1]["cursor_key"] if items else None, max_bytes=max_bytes,
    )
