"""Focused M9 inspection-attempt persistence coverage."""

from __future__ import annotations

import json
import sqlite3

import pytest

from pfi.contracts import validate_contract
from pfi.db import Ledger, SCHEMA_VERSION
from pfi.inspections import append_inspection_attempt


def _record(**overrides: object) -> dict[str, object]:
    record: dict[str, object] = {
        "schema_version": 1,
        "subject": {"kind": "file", "handle": "file-1"},
        "reason": "Resolve page-level ambiguity before an owner review.",
        "actor": "agent:fixture",
        "tool": "pfi-inspector",
        "tool_version": "1.0",
        "model": "fixture-model",
        "model_version": "2026-09-08",
        "scope": {
            "pages": [0, 2], "frames": [4],
            "ranges": [{"unit": "character", "start": 10, "end": 30}],
        },
        "findings": [{"kind": "date", "summary": "2026-09-08"}],
        "failures": [{"kind": "ocr", "message": "page 1 unavailable"}],
        "fallbacks": [{"kind": "metadata", "used": True}],
        "source_identity_recheck": {
            "status": "matched",
            "expected": {"content_sha256": "a" * 64, "byte_size": 42},
            "observed": {"content_sha256": "a" * 64, "byte_size": 42},
        },
    }
    record.update(overrides)
    return record


def test_schema_v20_has_append_only_inspection_attempts(tmp_path) -> None:
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        assert SCHEMA_VERSION >= 22
        assert ledger.schema_version == SCHEMA_VERSION
        assert ledger.connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='inspection_attempts'"
        ).fetchone() is not None
        created = append_inspection_attempt(ledger, _record())
        row = ledger.connection.execute("SELECT * FROM inspection_attempts").fetchone()
        assert row["inspection_attempt_id"] == created["inspection_attempt_id"]
        assert row["subject_kind"] == "file"
        assert json.loads(row["scope_json"])["pages"] == [0, 2]
        assert json.loads(row["source_identity_recheck_json"])["status"] == "matched"
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            ledger.connection.execute(
                "UPDATE inspection_attempts SET reason='rewritten' WHERE inspection_attempt_id=?",
                (created["inspection_attempt_id"],),
            )
        ledger.connection.rollback()


def test_inspection_contract_rejects_provider_objects_and_invalid_ranges(tmp_path) -> None:
    with pytest.raises(ValueError, match="not of type 'string'"):
        validate_contract("inspection-attempt", _record(model={"provider": "native"}))
    with pytest.raises(ValueError, match="minimum"):
        validate_contract("inspection-attempt", _record(scope={"pages": [-1]}))

    # JSON Schema cannot express end >= start; the durable append boundary does.
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        with pytest.raises(ValueError, match="range end"):
            append_inspection_attempt(
                ledger,
                _record(scope={"ranges": [{"unit": "byte", "start": 8, "end": 7}]}),
            )
        assert ledger.connection.execute("SELECT COUNT(*) FROM inspection_attempts").fetchone()[0] == 0


def test_inspection_recheck_requires_meaningful_matched_identity(tmp_path) -> None:
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        with pytest.raises(ValueError, match="non-empty"):
            append_inspection_attempt(
                ledger,
                _record(source_identity_recheck={
                    "status": "matched", "expected": {}, "observed": {},
                }),
            )
        with pytest.raises(ValueError, match="missing observed identities"):
            append_inspection_attempt(
                ledger,
                _record(source_identity_recheck={
                    "status": "matched",
                    "expected": {"content_sha256": "a" * 64, "byte_size": 42},
                    "observed": {"content_sha256": "a" * 64},
                }),
            )
