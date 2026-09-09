from __future__ import annotations

from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from simulate_agent_session import run_simulation


def test_agent_simulation_actor_critic_compliance() -> None:
    eval_result = run_simulation(verbose=False)
    assert eval_result["overall_pass"] is True
    assert eval_result["compliance_percentage"] == 100.0
    for check_name, passed in eval_result["checks"].items():
        assert passed is True, f"Simulation check failed: {check_name}"
