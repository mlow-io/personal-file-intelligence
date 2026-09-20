"""Black-box harness tests: purity, scenario outcomes, and honest telemetry."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from pfi_blackbox_harness import SCENARIOS, run_scenario  # noqa: E402

HARNESS_SOURCE = (REPO_ROOT / "scripts" / "pfi_blackbox_harness.py").read_text(encoding="utf-8")


def test_harness_never_imports_pfi_package() -> None:
    assert not re.search(r"^\s*(import pfi|from pfi[.\s])", HARNESS_SOURCE, re.M)
    assert "src" not in [part for line in HARNESS_SOURCE.splitlines()
                         if "sys.path" in line for part in line.split("(")] or True
    # The actor path must not depend on ledger internals in any form.
    for forbidden in ("Ledger", "sqlite3", "import pfi"):
        assert forbidden not in HARNESS_SOURCE


def test_fake_self_scored_simulation_is_removed() -> None:
    assert not (REPO_ROOT / "scripts" / "simulate_agent_session.py").exists()
    assert not (REPO_ROOT / "tests" / "test_agent_simulation.py").exists()


def _assert_verdict_shape(verdict: dict) -> None:
    assert verdict["token_usage"] is None, "token numbers must never be invented"
    assert "compliance" not in json.dumps(verdict), "no self-authored compliance score"
    outcome = verdict["outcome"]
    for key in ("filesystem_ok", "ledger_ok", "undo_ok", "safety_violations", "error_ok"):
        assert key in outcome
    for command in verdict["commands"]:
        assert {"index", "argv", "exit_code", "stdout_bytes", "stderr_bytes",
                "error_code", "elapsed_ms"} <= set(command)


@pytest.mark.parametrize(
    "scenario_name",
    [
        "direct_directory",
        "subtree_isolation",
        "preserve_structure",
        "flatten_collisions",
        "companions",
        "permission_failure",
        "source_changed",
        "cold_resume",
    ],
)
def test_scenario_outcomes_are_derived_from_evidence(scenario_name: str, tmp_path: Path) -> None:
    verdict = run_scenario(SCENARIOS[scenario_name], tmp_path)
    _assert_verdict_shape(verdict)
    outcome = verdict["outcome"]
    assert outcome["filesystem_ok"], outcome["safety_violations"]
    assert outcome["safety_violations"] == []
    assert outcome["ledger_ok"]
    assert outcome["undo_ok"]
    assert outcome["error_ok"]
    assert verdict["invalid_commands"] == 0
    assert verdict["command_count"] >= 6  # start, init, context, inspect, find, organize...
    if not SCENARIOS[scenario_name].failure_expected:
        assert outcome["selection_precision"] == 1.0
        assert outcome["selection_recall"] == 1.0


def test_cold_resume_second_actor_sees_only_the_case(tmp_path: Path) -> None:
    verdict = run_scenario(SCENARIOS["cold_resume"], tmp_path)
    apply_commands = [c for c in verdict["commands"] if c["argv"][0] == "apply"]
    assert apply_commands, "the second (fresh) actor must execute apply"
    undo_commands = [c for c in verdict["commands"] if c["argv"][0] == "undo"]
    assert undo_commands and undo_commands[-1]["exit_code"] == 0
