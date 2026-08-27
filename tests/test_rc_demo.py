from __future__ import annotations

import json
import subprocess
from pathlib import Path


def test_release_candidate_demo_runs_complete_disposable_lifecycle() -> None:
    repository = Path(__file__).parents[1]
    completed = subprocess.run(
        [str(repository / "scripts" / "rc_demo.py")],
        cwd=repository,
        text=True,
        capture_output=True,
        timeout=60,
        check=True,
    )
    result = json.loads(completed.stdout)
    assert result["doctor_ok"] is True
    assert result["repeat_hashed_count"] == 0
    assert result["duplicates"]["group_count"] == 1
    assert result["transaction_state"] == "undone"
    assert "extraction ceiling" in result["oversized_refusal"]
    assert result["workspace_retained"] is False
