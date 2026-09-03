from __future__ import annotations

import importlib.util
import json
from pathlib import Path


REPOSITORY = Path(__file__).resolve().parents[1]
SCRIPT = REPOSITORY / "scripts/m9_bge_reference_fixtures.py"
FIXTURE = REPOSITORY / "tests/fixtures/m9/bge_small_en_v1_5_reference.v1.json"


def _module():
    spec = importlib.util.spec_from_file_location("m9_bge_reference_fixtures", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_public_bge_reference_fixture_locks_assets_and_boundaries() -> None:
    module = _module()
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    module.validate_fixture(fixture)

    cases = {case["name"]: case for case in fixture["cases"]}
    assert cases["boundary-2-empty-refusal"]["refused"] is True
    assert cases["boundary-512"]["truncated"] is False
    assert cases["boundary-513"]["truncated"] is True
    assert cases["whitespace-space-refusal"]["refused"] is True
    assert cases["whitespace-newline-refusal"]["refused"] is True
    assert cases["character-ceiling"]["character_truncated"] is True
    assert cases["character-ceiling"]["prepared_character_count"] == 100_000
    assert cases["trimmed-document"]["character_truncated"] is False
    assert cases["unicode-query"]["task"] == "search_query"
    assert fixture["refusal_cases"] == ["", "   ", "\n\t"]


def test_public_bge_asset_lock_matches_cached_snapshot_when_present() -> None:
    module = _module()
    try:
        snapshot = module._snapshot()
    except Exception as exc:  # A normal CI checkout does not ship model weights.
        if "not found" in str(exc).lower() or "cannot find" in str(exc).lower():
            return
        raise
    assert module.verify_snapshot_assets(snapshot) == module.LOCKED_ASSET_SHA256
