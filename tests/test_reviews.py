"""Focused M9 case-scoped typed review inbox coverage."""

from __future__ import annotations

import sqlite3

import pytest

from pfi.cases import create_case
from pfi.contracts import validate_contract
from pfi.db import Ledger, SCHEMA_VERSION
from pfi.reviews import create_review_item, decide_review_item, review_inbox


def _case(tmp_path, ledger: Ledger) -> str:
    root = tmp_path / "source"
    root.mkdir()
    return create_case(ledger, {
        "schema_version": 1, "objective": "Resolve bounded ambiguity.",
        "operating_mode": "read_only", "roots": [str(root)], "actor": "owner",
    })["case_id"]


def _item(**overrides):
    value = {
        "schema_version": 1, "review_kind": "evidence-conflict",
        "subject": {"kind": "file", "handle": "file-1"},
        "reason": "OCR and metadata dates disagree.",
        "requested_action": "resolve-ambiguity", "priority": "high",
        "evidence": {"summary": "Two bounded evidence records conflict.", "handles": [
            {"kind": "inspection-attempt", "handle": "inspection-1"},
        ]}, "actor": "agent:fixture",
    }
    value.update(overrides)
    return value


def _decision(**overrides):
    value = {"schema_version": 1, "disposition": "resolved", "actor": "owner:matt",
             "rationale": "Use the document date after checking the visible page.",
             "outcome": {"summary": "Date recorded for later normal workflow."}}
    value.update(overrides)
    return value


def test_schema_v21_review_records_are_append_only_and_attributable(tmp_path) -> None:
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        assert SCHEMA_VERSION == 22
        case_id = _case(tmp_path, ledger)
        created = create_review_item(ledger, case_id, _item())
        decision = decide_review_item(ledger, created["review_item_id"], _decision())
        assert decision["disposition"] == "resolved"
        assert ledger.connection.execute("SELECT COUNT(*) FROM review_items").fetchone()[0] == 1
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            ledger.connection.execute("UPDATE review_items SET reason='rewrite'")
        ledger.connection.rollback()
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            ledger.connection.execute("DELETE FROM review_decisions")
        ledger.connection.rollback()


def test_review_inbox_hides_terminal_work_and_pages_unresolved_items(tmp_path) -> None:
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        case_id = _case(tmp_path, ledger)
        first = create_review_item(ledger, case_id, _item())
        second = create_review_item(ledger, case_id, _item(
            review_kind="enrichment-request", requested_action="enrich",
            subject={"kind": "selection", "handle": "selection-2"}, priority="normal",
        ))
        decide_review_item(ledger, first["review_item_id"], _decision())
        inbox = review_inbox(ledger, case_id, limit=1, max_bytes=8192)
        assert [item["review_item_id"] for item in inbox["items"]] == [second["review_item_id"]]
        assert inbox["review_counts"] == {"open": 1, "resolved": 1}
        all_items = review_inbox(ledger, case_id, include_terminal=True, max_bytes=8192)
        assert len(all_items["items"]) == 2
        assert all_items["items"][0]["latest_decision"]["actor"] == "owner:matt"


def test_review_contract_is_provider_neutral_and_decisions_supersede_latest_only(tmp_path) -> None:
    with pytest.raises(ValueError, match="Additional properties"):
        validate_contract("review-item", _item(provider={"id": "native"}))
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        item = create_review_item(ledger, _case(tmp_path, ledger), _item())
        first = decide_review_item(ledger, item["review_item_id"], _decision(disposition="deferred"))
        with pytest.raises(ValueError, match="must supersede"):
            decide_review_item(ledger, item["review_item_id"], _decision(disposition="dismissed"))
        second = decide_review_item(ledger, item["review_item_id"], _decision(
            disposition="dismissed", supersedes_review_decision_id=first["review_decision_id"],
        ))
        assert second["disposition"] == "dismissed"
        assert review_inbox(ledger, item["case_id"])["items"] == []
