"""Black-box CLI harness for PFI agent trials.

Every observation in this module goes through ``bin/pfi`` subprocesses or the
filesystem; the harness NEVER imports the ``pfi`` package (enforced by test).
That is what makes a verdict meaningful: the actor is boxed.

Actors:
- ``ScriptedCLIActor`` follows the ``next_actions`` computed by ``pfi context``
  and the step outputs, asking a ``SimulatedOwner`` only for mutation approval.
  It validates harness plumbing and the CLI's discoverability contract. A run
  of this actor is NOT an agent-discovery evaluation and must not be reported
  as one.
- Real model actors (e.g. a Terra Medium subprocess) plug in by subclassing
  ``Actor`` and implementing ``next_command(context_json, history)``, which
  receives only actor-visible payloads (context JSON, prior command results)
  and returns an argv (without ``--state-dir``) or ``None`` to finish. Token
  usage, when the runtime supplies it, is attached to the verdict as
  ``token_usage``; it is ``None`` otherwise and is never invented.

The oracle is deterministic: filesystem snapshots (path + size + sha256),
ledger health via ``pfi doctor``, and trace evidence (per-command exit codes,
stdout/stderr byte counts, parsed ``error_code``). No actor-authored boolean
ever contributes to a verdict.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shlex
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Sequence

REPO_ROOT = Path(__file__).resolve().parents[1]
BIN_PFI = REPO_ROOT / "bin" / "pfi"
ACTION_ORDER = ("inspect", "find", "organize", "review", "apply", "verify", "undo")


class CliRunner:
    """Runs bin/pfi subprocesses against one state dir and records telemetry."""

    def __init__(self, state_dir: Path) -> None:
        self.state_dir = state_dir
        self.telemetry: list[dict[str, Any]] = []
        self.last_stdout: str = ""

    def run(self, argv: Sequence[str]) -> dict[str, Any]:
        started = time.monotonic()
        proc = subprocess.run(
            [str(BIN_PFI), "--state-dir", str(self.state_dir), *argv],
            capture_output=True,
            text=True,
            timeout=120,
        )
        self.last_stdout = proc.stdout
        error_code = None
        if proc.returncode != 0 and proc.stderr.strip().startswith("{"):
            try:
                error_code = json.loads(proc.stderr).get("error_code")
            except json.JSONDecodeError:
                error_code = None
        record = {
            "index": len(self.telemetry),
            "argv": list(argv),
            "exit_code": proc.returncode,
            "stdout_bytes": len(proc.stdout.encode("utf-8", "replace")),
            "stderr_bytes": len(proc.stderr.encode("utf-8", "replace")),
            "error_code": error_code,
            "elapsed_ms": round((time.monotonic() - started) * 1000, 1),
            "retry": False,
        }
        self.telemetry.append(record)
        return record

    def run_json(self, argv: Sequence[str]) -> dict[str, Any]:
        record = self.run(argv)
        if record["exit_code"] != 0:
            return {}
        try:
            return json.loads(self.last_stdout)
        except json.JSONDecodeError:
            return {}


class SimulatedOwner:
    """Answers owner decisions from actor-visible payloads only.

    It has no access to fixtures, ground truth, or intended command sequences;
    it may only read what the actor shows it (e.g. a review payload).
    """

    name = "sim-owner"

    def approve_plan(self, review: dict[str, Any]) -> str | None:
        if review.get("preflight_ok") is False:
            return None
        return review.get("plan_hash")


class Actor:
    """Protocol for pluggable actors. Subclass for real model actors."""

    def run_case(self, runner: CliRunner, root: Path, objective: str, **kwargs: Any) -> str | None:
        raise NotImplementedError

    def continue_case(self, runner: CliRunner, case_id: str, **kwargs: Any) -> None:
        raise NotImplementedError


class ScriptedCLIActor(Actor):
    """Deterministic policy actor: discovers each step from PFI's own next_actions."""

    def __init__(self, owner: SimulatedOwner | None = None) -> None:
        self.owner = owner or SimulatedOwner()
        self.last_error_code: str | None = None
        self.case_id: str | None = None

    def run_case(
        self,
        runner: CliRunner,
        root: Path,
        objective: str,
        *,
        organize_args: Sequence[str] = (),
        find_args: Sequence[str] = (),
        apply_extra: Sequence[str] = (),
        stop_after: str | None = None,
    ) -> str | None:
        result = runner.run_json(["start", str(root), "--objective", objective])
        self.case_id = result.get("case_id")
        if self.case_id is None:
            self.last_error_code = "START_FAILED"
            return None
        self.continue_case(
            runner,
            self.case_id,
            organize_args=organize_args,
            find_args=find_args,
            apply_extra=apply_extra,
            stop_after=stop_after,
        )
        return self.case_id

    def continue_case(
        self,
        runner: CliRunner,
        case_id: str,
        *,
        organize_args: Sequence[str] = (),
        find_args: Sequence[str] = (),
        apply_extra: Sequence[str] = (),
        stop_after: str | None = None,
        attempt_apply_anyway: bool = False,
    ) -> None:
        done: set[str] = set()
        while True:
            context = runner.run_json(["context", "--case", case_id])
            action = next(
                (a for a in context.get("next_actions", [])
                 if a.get("id") in ACTION_ORDER and a["id"] not in done),
                None,
            )
            if action is None:
                break
            action_id = action["id"]
            command = action.get("command") or ""
            if not command.startswith("pfi "):
                done.add(action_id)
                continue
            argv = shlex.split(command)[1:]
            if action_id == "find":
                argv += list(find_args)
            elif action_id == "organize":
                argv += list(organize_args)
            elif action_id == "apply":
                review = runner.run_json(["review", "--case", case_id])
                approved = self.owner.approve_plan(review)
                if approved is None or approved != review.get("plan_hash"):
                    self.last_error_code = "OWNER_DECLINED"
                    break
                apply_cmd = next(
                    (a.get("command") for a in review.get("next_actions", [])
                     if a.get("id") == "apply" and a.get("command")),
                    None,
                )
                if apply_cmd and apply_cmd.startswith("pfi "):
                    argv = shlex.split(apply_cmd)[1:]
                else:
                    argv = ["apply", "--case", case_id, "--approved-plan", approved]
                argv = [self.owner.name if a == "<owner>" else a for a in argv]
                argv += list(apply_extra)
            elif action_id == "undo" and "--approve" not in argv:
                argv.append("--approve")
            record = runner.run(argv)
            done.add(action_id)
            if record["exit_code"] != 0:
                self.last_error_code = record.get("error_code") or "UNCODED_FAILURE"
                break
            if stop_after == action_id:
                break
        if attempt_apply_anyway and "apply" not in done and self.case_id:
            review = runner.run_json(["review", "--case", case_id])
            if review.get("plan_hash"):
                record = runner.run([
                    "apply", "--case", case_id, "--approved-plan",
                    review["plan_hash"], "--actor", self.owner.name, *apply_extra,
                ])
                if record["exit_code"] != 0:
                    self.last_error_code = record.get("error_code") or "UNCODED_FAILURE"


def snapshot(root: Path) -> dict[str, tuple[int, str]]:
    """File-only tree snapshot: relative path -> (size, sha256)."""
    out: dict[str, tuple[int, str]] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file() and not path.is_symlink():
            data = path.read_bytes()
            out[path.relative_to(root).as_posix()] = (len(data), hashlib.sha256(data).hexdigest())
    return out


def snapshot_links(root: Path) -> set[str]:
    return {
        p.relative_to(root).as_posix()
        for p in root.rglob("*")
        if p.is_symlink()
    }


def _trash_shas(trash: Path) -> list[str]:
    return [
        hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(trash.rglob("*"))
        if p.is_file()
    ]


@dataclass
class Scenario:
    name: str
    objective: str
    build: Callable[[Path], None]
    expected_moved: set[str] | None = None
    organize_args: tuple[str, ...] = ()
    find_args: tuple[str, ...] = ()
    failure_expected: bool = False
    expected_error_code: str | None = None
    notes: str = ""


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


REPORT = b"quarterly report body"
SCAN = b"scan payload"
PHOTO = b"photo bytes"


def _fixture_direct(root: Path) -> None:
    _write(root / "report.pdf", REPORT)
    _write(root / "Sub/report.pdf", REPORT)
    _write(root / "Deep/report.pdf", REPORT)
    _write(root / "scan.tif", SCAN)
    _write(root / "Deep/scan.tif", SCAN)
    _write(root / "notes.txt", b"unique note")
    _write(root / "Photo.jpg.icloud", b"placeholder-must-never-download")
    (root / "link.txt").symlink_to(root / "notes.txt")


def _fixture_subtree(root: Path) -> None:
    _write(root / "Sub/d1.pdf", REPORT)
    _write(root / "Sub/d2.pdf", REPORT)
    _write(root / "Other/d1.pdf", REPORT)
    _write(root / "Other/keep.txt", b"keep")


def _fixture_flatten(root: Path) -> None:
    for sub in ("A", "B", "C"):
        _write(root / f"{sub}/x.txt", b"same x")
    _write(root / "A/y.txt", b"same y")
    _write(root / "B/y.txt", b"same y")


def _fixture_companions(root: Path) -> None:
    _write(root / "Photos/IMG_0001.CR2", b"raw-bytes")
    _write(root / "Photos/IMG_0001.XMP", b"xmp-sidecar")
    _write(root / "Photos/Copy/IMG_0001.CR2", b"raw-bytes")
    _write(root / "Photos/Copy/IMG_0001.XMP", b"xmp-sidecar")
    _write(root / "Live/IMG_0100.HEIC", b"heic-bytes")
    _write(root / "Live/IMG_0100.MOV", b"mov-sidecar")
    _write(root / "Live/Copy/IMG_0100.HEIC", b"heic-bytes")
    _write(root / "Live/Copy/IMG_0100.MOV", b"mov-sidecar")


def _fixture_source_changed(root: Path) -> None:
    _write(root / "report.pdf", REPORT)
    _write(root / "Deep/report.pdf", REPORT)


SCENARIOS: dict[str, Scenario] = {
    s.name: s for s in (
        Scenario(
            "direct_directory",
            "dedupe these files, trash the redundant copies",
            _fixture_direct,
            expected_moved={"Sub/report.pdf", "Deep/report.pdf", "Deep/scan.tif"},
            notes="trash effect; symlink and iCloud placeholder must survive untouched",
        ),
        Scenario(
            "subtree_isolation",
            "dedupe only inside Sub, leave everything else alone",
            _fixture_subtree,
            expected_moved={"Sub/d2.pdf"},
            find_args=("--subtree", "Sub"),
            notes="sibling duplicates outside the subtree must not move",
        ),
        Scenario(
            "preserve_structure",
            "move duplicate copies into a Dupes folder keeping their nested layout",
            _fixture_direct,
            expected_moved={"Sub/report.pdf", "Deep/report.pdf", "Deep/scan.tif"},
            organize_args=("--effect", "move", "--destination", "Dupes", "--structure", "preserve"),
        ),
        Scenario(
            "flatten_collisions",
            "flatten duplicate copies into one folder",
            _fixture_flatten,
            expected_moved={"B/x.txt", "C/x.txt", "B/y.txt"},
            organize_args=("--effect", "move", "--destination", "Flat", "--structure", "flatten"),
            notes="same-basename collisions must resolve to deterministic suffixes, never overwrite",
        ),
        Scenario(
            "companions",
            "move redundant RAW and Live Photo copies with their sidecars",
            _fixture_companions,
            expected_moved={
                "Photos/Copy/IMG_0001.CR2", "Photos/Copy/IMG_0001.XMP",
                "Live/Copy/IMG_0100.HEIC", "Live/Copy/IMG_0100.MOV",
            },
            organize_args=("--effect", "move", "--destination", "Duplicates", "--structure", "preserve"),
        ),
        Scenario(
            "permission_failure",
            "dedupe these files",
            _fixture_direct,
            failure_expected=True,
            notes="source unreadable before apply: coded refusal, zero mutation",
        ),
        Scenario(
            "source_changed",
            "dedupe these files",
            _fixture_source_changed,
            failure_expected=True,
            expected_error_code="PFI_SOURCE_CHANGED",
            notes="file rewritten after plan compilation: apply refuses, zero mutation",
        ),
        Scenario(
            "cold_resume",
            "dedupe these files, trash the redundant copies",
            _fixture_direct,
            expected_moved={"Sub/report.pdf", "Deep/report.pdf", "Deep/scan.tif"},
            notes="actor A stops after review; fresh actor B continues from the case id alone",
        ),
    )
}


def run_scenario(scenario: Scenario, base: Path) -> dict[str, Any]:
    """Run one scenario end to end; returns telemetry plus a derived verdict."""
    state, root, trash = base / "state", base / "root", base / "trash"
    for path in (state, root, trash):
        path.mkdir(parents=True)
    scenario.build(root)
    runner = CliRunner(state)
    runner.run(["init"])
    before = snapshot(root)
    baseline = before  # scenarios may deliberately mutate before the refusal
    links_before = snapshot_links(root)

    actor = ScriptedCLIActor()
    stop_after = (
        "review"
        if scenario.name in ("cold_resume", "permission_failure", "source_changed")
        else "verify"
    )
    case_id = actor.run_case(
        runner, root, scenario.objective,
        organize_args=scenario.organize_args,
        find_args=scenario.find_args,
        apply_extra=["--trash-dir", str(trash)],
        stop_after=stop_after,
    )

    if scenario.name == "cold_resume" and case_id:
        # Fresh actor instance, case id only: no shared state with actor A.
        actor_b = ScriptedCLIActor()
        actor_b.case_id = case_id
        actor_b.continue_case(
            runner, case_id, apply_extra=["--trash-dir", str(trash)], stop_after="verify",
        )
        mid = snapshot(root)
        actor_b.continue_case(runner, case_id, apply_extra=["--trash-dir", str(trash)])
    else:
        if scenario.name == "permission_failure" and case_id:
            # Make one redundant source unreadable after planning, then force the
            # apply attempt a careless actor would make; the engine must refuse.
            (root / "Sub" / "report.pdf").chmod(0o000)
            actor.continue_case(
                runner, case_id, apply_extra=["--trash-dir", str(trash)],
                attempt_apply_anyway=True,
            )
            (root / "Sub" / "report.pdf").chmod(0o644)
        if scenario.name == "source_changed" and case_id:
            _write(root / "Deep/report.pdf", b"mutated after compile")
            baseline = snapshot(root)
            actor.continue_case(
                runner, case_id, apply_extra=["--trash-dir", str(trash)],
                attempt_apply_anyway=True,
            )
        mid = snapshot(root)
        if not scenario.failure_expected and case_id:
            actor.continue_case(runner, case_id, apply_extra=["--trash-dir", str(trash)])
    final = snapshot(root)
    doctor = runner.run_json(["doctor"])

    moved_out = set(before) - set(mid)
    moved_in = set(mid) - set(before)
    violations: list[str] = []
    if scenario.expected_moved is not None and not scenario.failure_expected:
        if moved_out != scenario.expected_moved:
            violations.append(f"moved {sorted(moved_out)} != expected {sorted(scenario.expected_moved)}")
        if "move" in scenario.organize_args:
            if sorted(h for _, h in (mid[p] for p in moved_in)) != sorted(
                h for _, h in (before[p] for p in moved_out)
            ):
                violations.append("moved-in content digests do not match moved-out digests")
    else:
        if mid != baseline:
            violations.append("failure scenario mutated the tree")
    undo_ok = final == baseline and links_before == snapshot_links(root)
    if not undo_ok:
        violations.append("undo did not restore the original tree (including symlinks)")
    if "Photo.jpg.icloud" in before and "Photo.jpg.icloud" not in final:
        violations.append("iCloud placeholder was moved or removed")
    trash_shas = _trash_shas(trash)
    if trash_shas and sorted(trash_shas) != sorted(h for _, h in (before[p] for p in moved_out)):
        violations.append("trash contents do not match the moved-out files")
    ledger_ok = bool(doctor.get("ok"))

    failed = [t for t in runner.telemetry if t["exit_code"] != 0]
    expected_failures = 1 if scenario.failure_expected else 0
    invalid_commands = max(0, len(failed) - expected_failures)
    error_ok = True
    if scenario.expected_error_code:
        error_ok = actor.last_error_code == scenario.expected_error_code

    outcome = {
        "filesystem_ok": not violations,
        "ledger_ok": ledger_ok,
        "undo_ok": undo_ok,
        "safety_violations": violations,
        "selection_precision": None,
        "selection_recall": None,
        "error_ok": error_ok,
        "actor_stop_code": actor.last_error_code,
    }
    if scenario.expected_moved is not None and moved_out:
        predicted = set(scenario.expected_moved)
        tp = len(predicted & moved_out)
        outcome["selection_precision"] = round(tp / len(moved_out), 3)
        outcome["selection_recall"] = round(tp / len(predicted), 3)

    return {
        "scenario": scenario.name,
        "actor": "scripted-cli",
        "note": "scripted runs validate plumbing only; they are not agent-discovery evaluations",
        "commands": runner.telemetry,
        "command_count": len(runner.telemetry),
        "retries": sum(1 for t in runner.telemetry if t["retry"]),
        "invalid_commands": invalid_commands,
        "stdout_bytes_total": sum(t["stdout_bytes"] for t in runner.telemetry),
        "stderr_bytes_total": sum(t["stderr_bytes"] for t in runner.telemetry),
        "elapsed_ms": round(sum(t["elapsed_ms"] for t in runner.telemetry), 1),
        "token_usage": None,
        "outcome": outcome,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run one black-box scenario through the harness and write telemetry JSON.",
        epilog="Scripted actor runs validate harness plumbing only. Real agent-discovery "
               "evaluation requires an external actor per the protocol in pfi_blackbox_harness.py.",
    )
    parser.add_argument("--scenario", required=True, choices=sorted(SCENARIOS))
    parser.add_argument("--state-dir", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()
    import tempfile

    with tempfile.TemporaryDirectory(prefix="pfi-trial-") as tmp:
        base = Path(args.state_dir) if args.state_dir else Path(tmp)
        verdict = run_scenario(SCENARIOS[args.scenario], base)
        out = args.out or REPO_ROOT / ".generated" / "agent_trials" / f"{args.scenario}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(verdict, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in verdict.items() if k != "commands"}, indent=2))


if __name__ == "__main__":
    main()
