from __future__ import annotations

import math
from pathlib import Path

import pytest

from pfi.contracts import validate_contract, validate_fixture_file


def test_shared_language_neutral_contract_fixtures() -> None:
    fixtures = Path(__file__).parents[1] / "contracts/fixtures/contract-cases.v1.json"
    result = validate_fixture_file(fixtures)
    assert result == {
        "case_count": 24,
        "passed_count": 24,
        "failed_count": 0,
        "failures": [],
    }


def test_contracts_reject_non_finite_numbers_and_oversized_payloads() -> None:
    valid = {
        "schema_version": 1,
        "status": "completed",
        "model": "fixture",
        "version": "1",
        "payload": {},
    }
    with pytest.raises(ValueError, match="non-finite"):
        validate_contract("provider-result", {**valid, "confidence": math.nan})
    with pytest.raises(ValueError, match="above the 100-byte limit"):
        validate_contract(
            "provider-result",
            {**valid, "payload": {"text": "x" * 200}},
            max_bytes=100,
        )
