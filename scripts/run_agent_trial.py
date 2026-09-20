"""Run one black-box PFI scenario and record telemetry.

Scripted actor runs validate harness plumbing and the CLI discoverability
contract only. They are NOT agent-discovery evaluations; real trials require an
external actor implementing the protocol documented in
scripts/pfi_blackbox_harness.py (e.g. a Terra Medium subprocess driving
`bin/pfi` with token telemetry attached).
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from pfi_blackbox_harness import SCENARIOS, run_scenario  # noqa: E402


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", required=True, choices=sorted(SCENARIOS))
    parser.add_argument("--state-dir", type=Path, default=None,
                        help="Reuse a state dir instead of a fresh temp dir")
    parser.add_argument("--out", type=Path, default=None,
                        help="Telemetry JSON output path")
    args = parser.parse_args()
    verdict = run_scenario(SCENARIOS[args.scenario], args.state_dir or Path.cwd())
    out = args.out
    if out is None:
        out = Path(__file__).resolve().parents[1] / ".generated" / "agent_trials" / f"{args.scenario}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(__import__("json").dumps(verdict, indent=2), encoding="utf-8")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
