from __future__ import annotations

import json
import math
from functools import lru_cache
from importlib.resources import files
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker

from .util import canonical_json


CONTRACT_SCHEMA_VERSION = 1
MAX_CONTRACT_BYTES = 1_048_576
SCHEMA_NAMES = {
    "provider-manifest",
    "provider-request",
    "provider-result",
    "workflow-release",
    "run-spec",
    "query-spec",
    "organization-spec",
    "review-result",
    "evaluation-result",
    "semantic-document-result",
    "cluster-spec",
    "cluster-interpretation",
    "cluster-revision",
    "case-spec",
    "inspection-attempt",
    "review-item",
    "review-decision",
    "case-outcome",
    "agent-context",
    "agent-capabilities",
    "agent-explain",
    "agent-error",
}


def _walk_json(value: Any, *, depth: int = 0) -> None:
    if depth > 32:
        raise ValueError("contract JSON exceeds maximum nesting depth 32")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("contract JSON contains a non-finite number")
    if isinstance(value, dict):
        for key, child in value.items():
            if not isinstance(key, str):
                raise ValueError("contract object keys must be strings")
            _walk_json(child, depth=depth + 1)
    elif isinstance(value, list):
        for child in value:
            _walk_json(child, depth=depth + 1)
    elif value is not None and not isinstance(value, (str, int, float, bool)):
        raise ValueError(f"contract contains unsupported JSON value: {type(value).__name__}")


@lru_cache(maxsize=None)
def load_schema(name: str) -> dict[str, Any]:
    if name not in SCHEMA_NAMES:
        raise ValueError(f"unknown contract schema: {name}")
    resource = files("pfi").joinpath("schemas", f"{name}.v1.json")
    return json.loads(resource.read_text(encoding="utf-8"))


def validate_contract(
    name: str,
    payload: dict[str, Any],
    *,
    max_bytes: int = MAX_CONTRACT_BYTES,
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError(f"{name} contract must be a JSON object")
    _walk_json(payload)
    encoded = canonical_json(payload).encode("utf-8")
    if len(encoded) > max_bytes:
        raise ValueError(
            f"{name} contract is {len(encoded)} bytes, above the {max_bytes}-byte limit"
        )
    validator = Draft202012Validator(load_schema(name), format_checker=FormatChecker())
    errors = sorted(validator.iter_errors(payload), key=lambda item: list(item.absolute_path))
    if errors:
        error = errors[0]
        location = ".".join(str(part) for part in error.absolute_path) or "$"
        raise ValueError(f"{name} contract invalid at {location}: {error.message}")
    return payload


def validate_fixture_file(path: str | Path) -> dict[str, Any]:
    source = Path(path).expanduser().resolve(strict=True)
    cases = json.loads(source.read_text(encoding="utf-8"))
    if not isinstance(cases, list):
        raise ValueError("contract fixture file must contain a list")
    passed = 0
    failures: list[dict[str, Any]] = []
    for index, case in enumerate(cases):
        expected = bool(case.get("valid"))
        try:
            validate_contract(str(case["schema"]), case["payload"])
            actual = True
            error = None
        except (KeyError, TypeError, ValueError) as exc:
            actual = False
            error = str(exc)
        if actual == expected:
            passed += 1
        else:
            failures.append(
                {
                    "index": index,
                    "name": case.get("name"),
                    "expected_valid": expected,
                    "actual_valid": actual,
                    "error": error,
                }
            )
    return {
        "case_count": len(cases),
        "passed_count": passed,
        "failed_count": len(failures),
        "failures": failures,
    }
