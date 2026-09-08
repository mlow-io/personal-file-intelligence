"""Focused M9 durable case outcome and dependency-impact receipt coverage."""

from __future__ import annotations

import sqlite3

import pytest

from pfi.cases import create_case, set_case_status
from pfi.contracts import validate_contract
from pfi.db import Ledger, SCHEMA_VERSION
from pfi.outcomes import case_outcomes, record_case_outcome


def _case(tmp_path, ledger: Ledger) -> str:
    root = tmp_path / "source"
    root.mkdir()
    return create_case(ledger, {
        "schema_version": 1, "objective": "Resolve one bounded file decision.",
        "operating_mode": "read_only", "roots": [str(root)], "actor": "owner",
    })["case_id"]


def _receipt(**overrides):
    value = {
        "schema_version": 1, "goal_status": "partially-met",
        "summary": "One ambiguous pair remains for owner review.", "actor": "agent:fixture",
        "work": [
            {"state": "completed", "subject": {"kind": "job", "handle": "job-1"}},
            {"state": "unresolved", "subject": {"kind": "review-item", "handle": "review-1"}},
        ],
        "source_changes": [
            {"state": "observed", "subject": {"kind": "file", "handle": "file-1"},
             "summary": "Current source identity differs from the earlier inspection."},
        ],
        "impacts": [
            {"state": "stale", "subject": {"kind": "selection", "handle": "selection-1"},
             "reason": "Its input file changed.", "recompute": "refresh-selection"},
        ],
        "recovery": [{"kind": "transaction", "handle": "transaction-1"}],
        "resource_savings": {
            "summary": "Reused completed extraction evidence.", "reused_item_count": 1,
            "avoided_provider_load_count": 1, "context_bytes_saved": 512,
        },
    }
    value.update(overrides)
    return value


def test_schema_v22_case_outcome_receipts_are_append_only_and_terminal_safe(tmp_path) -> None:
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        assert SCHEMA_VERSION == 22
        case_id = _case(tmp_path, ledger)
        set_case_status(ledger, case_id, "completed")
        recorded = record_case_outcome(ledger, case_id, _receipt())
        assert recorded["goal_status"] == "partially-met"
        row = ledger.connection.execute("SELECT * FROM case_outcomes").fetchone()
        assert row["case_outcome_id"] == recorded["case_outcome_id"]
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            ledger.connection.execute("UPDATE case_outcomes SET summary='rewrite'")
        ledger.connection.rollback()


def test_case_outcome_contract_is_bounded_and_provider_neutral(tmp_path) -> None:
    with pytest.raises(ValueError, match="Additional properties"):
        validate_contract("case-outcome", _receipt(provider={"id": "not-allowed"}))
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        case_id = _case(tmp_path, ledger)
        with pytest.raises(ValueError, match="is too long"):
            record_case_outcome(ledger, case_id, _receipt(summary="x" * 4001))
        assert ledger.connection.execute("SELECT COUNT(*) FROM case_outcomes").fetchone()[0] == 0


def test_case_outcomes_are_cursor_and_byte_bounded(tmp_path) -> None:
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        case_id = _case(tmp_path, ledger)
        first = record_case_outcome(ledger, case_id, _receipt(summary="first receipt"))
        second = record_case_outcome(ledger, case_id, _receipt(summary="second receipt"))
        page = case_outcomes(ledger, case_id, limit=1, max_bytes=8192)
        assert page["items"][0]["case_outcome_id"] == first["case_outcome_id"]
        assert page["truncated"] is True
        next_page = case_outcomes(ledger, case_id, cursor=page["next_cursor"], limit=1, max_bytes=8192)
        assert next_page["items"][0]["case_outcome_id"] == second["case_outcome_id"]
        assert next_page["review_counts"] == {}
