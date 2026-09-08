"""Durable, case-scoped, non-authorizing review inbox.

Review items capture bounded unresolved work and decisions append attributable
outcomes.  Neither record is an approval, capability, proposal, or source
mutation path; those retain their existing dedicated contracts.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

from .cases import _case_row, _event
from .contracts import validate_contract
from .db import Ledger
from .summaries import _bounded, _decode_cursor
from .util import canonical_json, utc_now


REVIEW_SCHEMA_VERSION = 1
TERMINAL_DISPOSITIONS = frozenset({"resolved", "superseded", "dismissed"})


def _load_json(source: str | Path | dict[str, Any]) -> dict[str, Any]:
    if isinstance(source, dict):
        return source
    return json.loads(Path(source).expanduser().read_text(encoding="utf-8"))


def create_review_item(
    ledger: Ledger, case_id: str, source: str | Path | dict[str, Any]
) -> dict[str, Any]:
    """Append a typed review item to one nonterminal case."""
    case = _case_row(ledger, case_id)
    if case["status"] in ("completed", "abandoned"):
        raise ValueError(f"case {case_id} is {case['status']}; it cannot accept review work")
    item = validate_contract("review-item", _load_json(source))
    review_item_id = str(uuid.uuid4())
    now = utc_now()
    priority = item.get("priority", "normal")
    with ledger.transaction() as connection:
        connection.execute(
            """
            INSERT INTO review_items(
                review_item_id, case_id, schema_version, review_kind,
                subject_kind, subject_handle, reason, requested_action,
                priority, evidence_json, suggestion_json, actor, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                review_item_id, case_id, REVIEW_SCHEMA_VERSION, item["review_kind"],
                item["subject"]["kind"], item["subject"]["handle"], item["reason"],
                item["requested_action"], priority, canonical_json(item["evidence"]),
                canonical_json(item["suggestion"]) if "suggestion" in item else None,
                item["actor"], now,
            ),
        )
        _event(connection, case_id, "note", item["actor"], {
            "kind": "review-created", "review_item_id": review_item_id,
            "review_kind": item["review_kind"], "priority": priority,
        })
    return {"review_item_id": review_item_id, "case_id": case_id,
            "review_kind": item["review_kind"], "status": "open",
            "schema_version": REVIEW_SCHEMA_VERSION}


def _latest_decision(ledger: Ledger, review_item_id: str) -> Any:
    return ledger.connection.execute(
        "SELECT rowid, * FROM review_decisions WHERE review_item_id=? "
        "ORDER BY rowid DESC LIMIT 1", (review_item_id,)
    ).fetchone()


def decide_review_item(
    ledger: Ledger, review_item_id: str, source: str | Path | dict[str, Any]
) -> dict[str, Any]:
    """Append an attributable decision; decision history is never rewritten."""
    item = ledger.connection.execute(
        "SELECT * FROM review_items WHERE review_item_id=?", (review_item_id,)
    ).fetchone()
    if item is None:
        raise ValueError(f"unknown review_item_id: {review_item_id}")
    case = _case_row(ledger, str(item["case_id"]))
    if case["status"] in ("completed", "abandoned"):
        raise ValueError(f"case {case['case_id']} is {case['status']}; it cannot accept review decisions")
    decision = validate_contract("review-decision", _load_json(source))
    latest = _latest_decision(ledger, review_item_id)
    supplied = decision.get("supersedes_review_decision_id")
    if latest is None and supplied is not None:
        raise ValueError("review decision cannot supersede a decision that does not exist")
    if latest is not None and supplied != latest["review_decision_id"]:
        raise ValueError("review decision must supersede the current latest decision")
    decision_id = str(uuid.uuid4())
    now = utc_now()
    outcome = decision.get("outcome", {"summary": "No additional outcome recorded."})
    with ledger.transaction() as connection:
        connection.execute(
            """
            INSERT INTO review_decisions(
                review_decision_id, review_item_id, schema_version, disposition,
                actor, rationale, outcome_json, supersedes_review_decision_id, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (decision_id, review_item_id, REVIEW_SCHEMA_VERSION, decision["disposition"],
             decision["actor"], decision["rationale"], canonical_json(outcome), supplied, now),
        )
        _event(connection, str(item["case_id"]), "note", decision["actor"], {
            "kind": "review-decided", "review_item_id": review_item_id,
            "review_decision_id": decision_id, "disposition": decision["disposition"],
        })
    return {"review_decision_id": decision_id, "review_item_id": review_item_id,
            "case_id": item["case_id"], "disposition": decision["disposition"],
            "schema_version": REVIEW_SCHEMA_VERSION,
            "note": "review decisions do not approve proposals, mint capabilities, or mutate sources"}


def review_counts(ledger: Ledger, case_id: str) -> dict[str, int]:
    """Return compact counts derived from immutable items and latest decisions."""
    _case_row(ledger, case_id)
    rows = ledger.connection.execute(
        """
        SELECT COALESCE(d.disposition, 'open') AS status, COUNT(*) AS count
        FROM review_items i
        LEFT JOIN review_decisions d ON d.rowid=(
            SELECT rowid FROM review_decisions
            WHERE review_item_id=i.review_item_id ORDER BY rowid DESC LIMIT 1
        )
        WHERE i.case_id=? GROUP BY COALESCE(d.disposition, 'open')
        """, (case_id,),
    ).fetchall()
    return {str(row["status"]): int(row["count"]) for row in rows}


def review_inbox(
    ledger: Ledger, case_id: str, *, include_terminal: bool = False,
    cursor: str | None = None, limit: int = 25, max_bytes: int = 131_072,
) -> dict[str, Any]:
    """Return a cursor-paged, byte-bounded review inbox for one case."""
    _case_row(ledger, case_id)
    try:
        after = int(_decode_cursor(cursor) or 0)
    except ValueError as exc:
        raise ValueError("invalid review inbox cursor") from exc
    limit = max(1, min(int(limit), 200))
    terminal_filter = "" if include_terminal else "AND COALESCE(d.disposition, 'open') NOT IN ('resolved', 'superseded', 'dismissed')"
    rows = ledger.connection.execute(
        f"""
        SELECT i.rowid AS item_rowid, i.*, d.review_decision_id, d.disposition,
               d.actor AS decision_actor, d.rationale, d.outcome_json, d.created_at AS decided_at
        FROM review_items i
        LEFT JOIN review_decisions d ON d.rowid=(
            SELECT rowid FROM review_decisions
            WHERE review_item_id=i.review_item_id ORDER BY rowid DESC LIMIT 1
        )
        WHERE i.case_id=? AND i.rowid>? {terminal_filter}
        ORDER BY i.rowid LIMIT ?
        """, (case_id, after, limit + 1),
    ).fetchall()
    items = []
    for row in rows[:limit]:
        decision = None
        if row["review_decision_id"] is not None:
            decision = {"review_decision_id": row["review_decision_id"], "disposition": row["disposition"],
                        "actor": row["decision_actor"], "rationale": row["rationale"],
                        "outcome": json.loads(row["outcome_json"]), "created_at": row["decided_at"]}
        items.append({"cursor_key": str(row["item_rowid"]), "review_item_id": row["review_item_id"],
                      "review_kind": row["review_kind"], "subject": {"kind": row["subject_kind"], "handle": row["subject_handle"]},
                      "reason": row["reason"], "requested_action": row["requested_action"], "priority": row["priority"],
                      "evidence": json.loads(row["evidence_json"]), "suggestion": json.loads(row["suggestion_json"]) if row["suggestion_json"] else None,
                      "actor": row["actor"], "created_at": row["created_at"], "status": row["disposition"] or "open", "latest_decision": decision})
    return _bounded({"schema_version": 1, "summary_type": "case-review-inbox", "case_id": case_id,
                     "include_terminal": include_terminal, "review_counts": review_counts(ledger, case_id),
                     "note": "review records are non-authorizing and cannot approve proposals, mint capabilities, or mutate sources"},
                    items, more=len(rows) > limit,
                    last_key=items[-1]["cursor_key"] if items else None, max_bytes=max_bytes)
