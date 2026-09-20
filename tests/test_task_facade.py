"""Phase 2 task-facade coverage: the full vertical slice through ``bin/pfi``.

Lifecycle tests drive one subprocess per step (which also proves cold resume
from the case handle alone); edge fixtures that need direct ledger assertions
drop to library level.  Every fixture lives under pytest tmp_path; no command
ever points at a valuable directory.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest

from pfi.contracts import validate_contract
from pfi.db import Ledger
from pfi.util import sha256_file


REPOSITORY = Path(__file__).resolve().parents[1]
PFI = REPOSITORY / "bin" / "pfi"


# --------------------------------------------------------------------------
# subprocess helpers (one process per step)
# --------------------------------------------------------------------------


def _pfi(state_dir: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [str(PFI), "--state-dir", str(state_dir), *args],
        cwd=REPOSITORY,
        capture_output=True,
        timeout=300,
        check=False,
    )


AGENT_LINE_COMMANDS = {
    "start", "inspect", "find", "enrich", "organize", "review", "apply",
    "verify", "undo", "resume", "context", "capabilities", "explain",
}


def _ok(state_dir: Path, *args: str) -> dict[str, Any]:
    completed = _pfi(state_dir, *args)
    assert completed.returncode == 0, completed.stderr.decode("utf-8")
    payload = json.loads(completed.stdout.decode("utf-8"))
    if args and args[0] in AGENT_LINE_COMMANDS:
        # Agent-contract output is exact compact canonical JSON + one newline.
        assert completed.stdout.count(b"\n") == 1
    return payload


def _err(state_dir: Path, *args: str) -> dict[str, Any]:
    completed = _pfi(state_dir, *args)
    assert completed.returncode == 2, completed.stdout.decode("utf-8")
    assert completed.stdout == b""
    payload = json.loads(completed.stderr.decode("utf-8"))
    validate_contract("agent-error", payload)
    assert "Traceback" not in completed.stderr.decode("utf-8")
    return payload


def _lifecycle(state_dir: Path, root: Path, objective: str) -> str:
    started = _ok(state_dir, "start", str(root), "--objective", objective)
    return str(started["case_id"])


def _organize_apply(
    state_dir: Path, case_id: str, *organize_args: str
) -> dict[str, Any]:
    organized = _ok(state_dir, "organize", "--case", case_id, *organize_args)
    reviewed = _ok(state_dir, "review", "--case", case_id)
    assert reviewed["plan_hash"] == organized["plan_hash"]
    assert reviewed["preflight_ok"] is True
    applied = _ok(
        state_dir, "apply", "--case", case_id,
        "--approved-plan", reviewed["plan_hash"], "--actor", "pytest-owner",
    )
    assert applied["state"] == "completed"
    return applied


# --------------------------------------------------------------------------
# fixtures
# --------------------------------------------------------------------------


def _nested_duplicates(root: Path) -> dict[str, Path]:
    """Three identical reports across two depths plus a sibling copy."""
    (root / "Sub" / "Deep").mkdir(parents=True)
    (root / "Other").mkdir(parents=True)
    body = b"%PDF-1.4 nested duplicate report body %%EOF"
    (root / "Sub" / "report.pdf").write_bytes(body)
    (root / "Sub" / "Deep" / "report.pdf").write_bytes(body)
    (root / "Other" / "report.pdf").write_bytes(body)
    (root / "Other" / "notes.txt").write_text("unique notes", encoding="utf-8")
    return {
        "body": body,
        "keeper": root / "Other" / "report.pdf",
        "redundant": root / "Sub" / "report.pdf",
        "redundant_deep": root / "Sub" / "Deep" / "report.pdf",
    }


def _compound_pairs(root: Path) -> dict[str, Path]:
    """Duplicated RAW+XMP and Live Photo units in two trip folders."""
    (root / "TripA").mkdir(parents=True)
    (root / "TripB").mkdir(parents=True)
    (root / "TripA" / "trip_001.CR2").write_bytes(b"RAW-CANON-BODY")
    (root / "TripB" / "trip_001.CR2").write_bytes(b"RAW-CANON-BODY")
    (root / "TripA" / "trip_001.xmp").write_text("rating-a", encoding="utf-8")
    (root / "TripB" / "trip_001.xmp").write_text("rating-b", encoding="utf-8")
    (root / "TripA" / "live.heic").write_bytes(b"HEIC-BODY")
    (root / "TripB" / "live.heic").write_bytes(b"HEIC-BODY")
    (root / "TripA" / "live.mov").write_bytes(b"MOV-BODY")
    (root / "TripB" / "live.mov").write_bytes(b"MOV-BODY")
    return {"trip_a": root / "TripA", "trip_b": root / "TripB"}


def _stat_identity(path: Path) -> tuple[Any, ...]:
    stat = path.stat()
    return (stat.st_dev, stat.st_ino, stat.st_mtime_ns, stat.st_size)


# --------------------------------------------------------------------------
# 1. happy path end to end, one process per step
# --------------------------------------------------------------------------


def test_full_lifecycle_move_preserve_in_subprocesses(tmp_path: Path) -> None:
    state = tmp_path / "state"
    root = tmp_path / "root"
    root.mkdir()
    fixture = _nested_duplicates(root)
    keeper_before = (sha256_file(fixture["keeper"]), _stat_identity(fixture["keeper"]))

    _ok(state, "init")
    started = _ok(state, "start", str(root), "--objective", "dedupe nested reports")
    case_id = str(started["case_id"])
    assert started["preview"]["file_count"] == 4
    assert [action["id"] for action in started["next_actions"]] == ["inspect"]

    inspected = _ok(state, "inspect", "--case", case_id)
    assert inspected["roots"][0]["files"] == 4
    assert inspected["roots"][0]["exact_duplicate_groups"] == 1

    found = _ok(state, "find", "--case", case_id, "--duplicates")
    assert found["group_count"] == 1
    assert found["redundant_item_count"] == 2
    assert found["sample_groups"][0]["keeper"] == "Other/report.pdf"

    organized = _ok(
        state, "organize", "--case", case_id, "--effect", "move",
        "--destination", "Duplicates", "--structure", "preserve", "--preview",
    )
    assert organized["mutates"] is False
    assert organized["effect_counts"] == {
        "move": {"items": 2, "bytes": 2 * len(fixture["body"])}
    }
    assert {sample["source"] for sample in organized["samples"]} == {
        "Sub/report.pdf", "Sub/Deep/report.pdf"
    }
    # Nothing moved yet: organize is compile-only.
    assert fixture["redundant"].exists()

    reviewed = _ok(state, "review", "--case", case_id)
    assert reviewed["plan_hash"] == organized["plan_hash"]
    assert reviewed["preflight_ok"] is True
    assert reviewed["warnings"] == []
    assert "apply" == reviewed["next_actions"][0]["id"]
    assert organized["plan_hash"] in reviewed["next_actions"][0]["command"]

    applied = _ok(
        state, "apply", "--case", case_id,
        "--approved-plan", reviewed["plan_hash"], "--actor", "pytest-owner",
    )
    assert applied["state"] == "completed"
    assert applied["effect_totals"]["move"]["items"] == 2
    assert not fixture["redundant"].exists()
    assert not fixture["redundant_deep"].exists()
    assert (root / "Duplicates" / "Sub" / "report.pdf").read_bytes() == fixture["body"]
    assert (root / "Duplicates" / "Sub" / "Deep" / "report.pdf").exists()

    verified = _ok(state, "verify", "--case", case_id, "--deep")
    assert verified["ok"] is True
    assert verified["mismatch_count"] == 0

    undone = _ok(state, "undo", "--case", case_id, "--approve")
    assert undone["state"] == "undone"
    assert undone["ok"] is True
    assert fixture["redundant"].read_bytes() == b"%PDF-1.4 nested duplicate report body %%EOF"
    assert fixture["redundant_deep"].exists()
    assert not (root / "Duplicates" / "Sub" / "report.pdf").exists()
    # Keeper copy never touched, byte-for-byte and stat-for-stat.
    assert sha256_file(fixture["keeper"]) == keeper_before[0]
    assert _stat_identity(fixture["keeper"]) == keeper_before[1]


# --------------------------------------------------------------------------
# 2. trash effect with custom trash dir + undo
# --------------------------------------------------------------------------


def test_trash_effect_with_custom_trash_dir_and_undo(tmp_path: Path) -> None:
    state = tmp_path / "state"
    root = tmp_path / "root"
    root.mkdir()
    fixture = _nested_duplicates(root)
    trash = tmp_path / "custom-trash"
    trash.mkdir()
    _ok(state, "init")
    case_id = _lifecycle(state, root, "trash duplicates")
    _ok(state, "inspect", "--case", case_id)
    _ok(state, "find", "--case", case_id, "--duplicates")
    _ok(state, "organize", "--case", case_id, "--effect", "trash")
    reviewed = _ok(state, "review", "--case", case_id)
    applied = _ok(
        state, "apply", "--case", case_id,
        "--approved-plan", reviewed["plan_hash"], "--actor", "pytest-owner",
        "--trash-dir", str(trash),
    )
    assert applied["effect_totals"]["trash"]["items"] == 2
    assert not fixture["redundant"].exists()
    assert (trash / "report.pdf").exists()

    verified = _ok(state, "verify", "--case", case_id, "--deep")
    assert verified["ok"] is True
    undone = _ok(state, "undo", "--case", case_id, "--approve")
    assert undone["state"] == "undone"
    assert fixture["redundant"].exists()
    assert fixture["redundant_deep"].exists()
    assert not (trash / "report.pdf").exists()
    assert fixture["keeper"].exists()


# --------------------------------------------------------------------------
# 3. subtree isolation
# --------------------------------------------------------------------------


def test_subtree_isolation_leaves_sibling_copies_untouched(tmp_path: Path) -> None:
    state = tmp_path / "state"
    root = tmp_path / "root"
    root.mkdir()
    fixture = _nested_duplicates(root)
    sibling_hash = sha256_file(fixture["keeper"])
    _ok(state, "init")
    case_id = _lifecycle(state, root, "subtree dedupe")
    _ok(state, "inspect", "--case", case_id)
    found = _ok(state, "find", "--case", case_id, "--duplicates", "--subtree", "Sub")
    assert found["subtree"] == "Sub"
    assert found["redundant_item_count"] == 1
    assert found["sample_groups"][0]["keeper"] == "Sub/report.pdf"
    assert found["sample_groups"][0]["redundant"] == ["Sub/Deep/report.pdf"]

    organized = _ok(
        state, "organize", "--case", case_id, "--effect", "move",
        "--destination", "Sub/Relocated", "--structure", "preserve",
    )
    # Preserve is relative to the find subtree: Deep/report.pdf stays nested.
    assert organized["samples"] == [{
        "action": "move", "co_movement": False,
        "source": "Sub/Deep/report.pdf",
        "destination": "Sub/Relocated/Deep/report.pdf",
    }]
    reviewed = _ok(state, "review", "--case", case_id)
    _ok(
        state, "apply", "--case", case_id,
        "--approved-plan", reviewed["plan_hash"], "--actor", "pytest-owner",
    )
    assert not fixture["redundant_deep"].exists()
    assert (root / "Sub" / "Relocated" / "Deep" / "report.pdf").exists()
    # Sibling copies outside the subtree are untouched.
    assert fixture["redundant"].exists()
    assert sha256_file(fixture["keeper"]) == sibling_hash


# --------------------------------------------------------------------------
# 4. flatten collisions + plan hash stability
# --------------------------------------------------------------------------


def test_flatten_collision_suffixes_are_deterministic_and_hash_stable(
    tmp_path: Path,
) -> None:
    state = tmp_path / "state"
    root = tmp_path / "root"
    root.mkdir()
    for folder, body in (("A", b"one"), ("B", b"one"), ("C", b"two"), ("D", b"two")):
        (root / folder).mkdir()
        (root / folder / "report.pdf").write_bytes(body)
    (root / "keep.txt").write_text("unique", encoding="utf-8")
    _ok(state, "init")
    case_id = _lifecycle(state, root, "flatten dedupe")
    _ok(state, "inspect", "--case", case_id)
    _ok(state, "find", "--case", case_id, "--duplicates")

    first = _ok(
        state, "organize", "--case", case_id, "--effect", "move",
        "--destination", "Flat", "--structure", "flatten",
    )
    second = _ok(
        state, "organize", "--case", case_id, "--effect", "move",
        "--destination", "Flat", "--structure", "flatten",
    )
    assert first["plan_hash"] == second["plan_hash"]
    assert first["collision_count"] == 1
    destinations = {sample["source"]: sample["destination"] for sample in first["samples"]}
    assert destinations["B/report.pdf"] == "Flat/report.pdf"
    assert destinations["D/report.pdf"] == "Flat/report (2).pdf"

    reviewed = _ok(state, "review", "--case", case_id)
    _ok(
        state, "apply", "--case", case_id,
        "--approved-plan", reviewed["plan_hash"], "--actor", "pytest-owner",
    )
    assert sorted(p.name for p in (root / "Flat").iterdir()) == [
        "report (2).pdf", "report.pdf"
    ]
    assert (root / "Flat" / "report.pdf").read_bytes() == b"one"
    assert (root / "Flat" / "report (2).pdf").read_bytes() == b"two"
    # Keepers keep their originals.
    assert (root / "A" / "report.pdf").read_bytes() == b"one"
    assert (root / "C" / "report.pdf").read_bytes() == b"two"


# --------------------------------------------------------------------------
# 5. destination outside the root
# --------------------------------------------------------------------------


def test_destination_outside_root_moves_and_undoes(tmp_path: Path) -> None:
    state = tmp_path / "state"
    root = tmp_path / "root"
    root.mkdir()
    fixture = _nested_duplicates(root)
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    _ok(state, "init")
    case_id = _lifecycle(state, root, "move outside")
    _ok(state, "inspect", "--case", case_id)
    _ok(state, "find", "--case", case_id, "--duplicates")
    organized = _ok(
        state, "organize", "--case", case_id, "--effect", "move",
        "--destination", str(outside), "--structure", "preserve",
    )
    assert organized["destination"] == str(outside)
    reviewed = _ok(state, "review", "--case", case_id)
    assert reviewed["preflight_ok"] is True
    _ok(
        state, "apply", "--case", case_id,
        "--approved-plan", reviewed["plan_hash"], "--actor", "pytest-owner",
    )
    assert (outside / "Sub" / "report.pdf").exists()
    assert (outside / "Sub" / "Deep" / "report.pdf").exists()
    assert not fixture["redundant"].exists()

    verified = _ok(state, "verify", "--case", case_id, "--deep")
    assert verified["ok"] is True
    undone = _ok(state, "undo", "--case", case_id, "--approve")
    assert undone["state"] == "undone"
    assert fixture["redundant"].exists()
    assert fixture["redundant_deep"].exists()
    assert not any(outside.rglob("report.pdf"))
    # The catalog row is active again at its original relative path.
    with Ledger(state / "ledger.sqlite3") as ledger:
        statuses = [
            str(row["status"]) for row in ledger.connection.execute(
                "SELECT status FROM files WHERE relative_path LIKE 'Sub/%report.pdf'"
            ).fetchall()
        ]
    assert statuses == ["active", "active"]


# --------------------------------------------------------------------------
# 6. compound units: redundant primaries carry companions, keepers do not
# --------------------------------------------------------------------------


def test_compound_units_carry_companions_and_keepers_stay(tmp_path: Path) -> None:
    state = tmp_path / "state"
    root = tmp_path / "root"
    root.mkdir()
    trips = _compound_pairs(root)
    keeper_hashes = {
        path: sha256_file(path)
        for path in trips["trip_a"].iterdir()
    }
    _ok(state, "init")
    case_id = _lifecycle(state, root, "dedupe media pairs")
    _ok(state, "inspect", "--case", case_id)
    found = _ok(state, "find", "--case", case_id, "--duplicates")
    # The XMP sidecars differ ("rating-a" vs "rating-b"), so the verified
    # groups are CR2, heic, and mov; the redundant XMP rides along as a
    # co-movement companion at compile time.
    assert found["group_count"] == 3
    assert found["redundant_item_count"] == 3

    organized = _ok(
        state, "organize", "--case", case_id, "--effect", "move",
        "--destination", "Archive", "--structure", "preserve",
    )
    sources = {sample["source"] for sample in organized["samples"]}
    # Both members of each redundant Live Photo unit ride along even though
    # both were selected, plus the RAW and its XMP sidecar.
    assert sources == {
        "TripB/live.heic", "TripB/live.mov",
        "TripB/trip_001.CR2", "TripB/trip_001.xmp",
    }
    companion_flags = {
        sample["source"]: sample["co_movement"] for sample in organized["samples"]
    }
    assert companion_flags["TripB/live.mov"] is True
    assert companion_flags["TripB/trip_001.xmp"] is True
    assert companion_flags["TripB/live.heic"] is False

    reviewed = _ok(state, "review", "--case", case_id)
    _ok(
        state, "apply", "--case", case_id,
        "--approved-plan", reviewed["plan_hash"], "--actor", "pytest-owner",
    )
    assert not any(trips["trip_b"].iterdir())
    assert (root / "Archive" / "TripB" / "trip_001.xmp").read_text(encoding="utf-8") == "rating-b"
    # Keeper companions were never touched.
    for path, digest in keeper_hashes.items():
        assert sha256_file(path) == digest
    undone = _ok(state, "undo", "--case", case_id, "--approve")
    assert undone["state"] == "undone"
    assert (trips["trip_b"] / "trip_001.xmp").read_text(encoding="utf-8") == "rating-b"


# --------------------------------------------------------------------------
# 7. symlinks are never selected nor followed
# --------------------------------------------------------------------------


def test_symlink_never_selected_and_target_never_moved(tmp_path: Path) -> None:
    state = tmp_path / "state"
    root = tmp_path / "root"
    root.mkdir()
    fixture = _nested_duplicates(root)
    link = root / "Sub" / "alias.pdf"
    os.symlink("../Other/report.pdf", link)
    _ok(state, "init")
    case_id = _lifecycle(state, root, "dedupe with symlink")
    _ok(state, "inspect", "--case", case_id)
    found = _ok(state, "find", "--case", case_id, "--duplicates")
    # The symlink is never cataloged, so no group or member references it.
    assert found["redundant_item_count"] == 2
    for group in found["sample_groups"]:
        assert "alias.pdf" not in group["keeper"]
        assert not any("alias.pdf" in path for path in group["redundant"])
    with Ledger(state / "ledger.sqlite3") as ledger:
        symlink_rows = ledger.connection.execute(
            "SELECT COUNT(*) AS c FROM files WHERE relative_path LIKE '%alias.pdf'"
        ).fetchone()["c"]
    assert symlink_rows == 0

    _ok(state, "organize", "--case", case_id, "--effect", "trash")
    reviewed = _ok(state, "review", "--case", case_id)
    _ok(
        state, "apply", "--case", case_id,
        "--approved-plan", reviewed["plan_hash"], "--actor", "pytest-owner",
    )
    # The symlink itself is intact and its target still exists through it.
    assert link.is_symlink()
    assert link.resolve() == fixture["keeper"].resolve()
    assert link.read_bytes() == b"%PDF-1.4 nested duplicate report body %%EOF"


# --------------------------------------------------------------------------
# 8. package protection
# --------------------------------------------------------------------------


def test_package_member_refusal_is_coded(tmp_path: Path) -> None:
    state = tmp_path / "state"
    root = tmp_path / "root"
    root.mkdir()
    body = b"plist-body-123"
    (root / "Apps" / "Fake.app" / "Contents").mkdir(parents=True)
    (root / "Apps" / "Fake.app" / "Contents" / "Info.plist").write_bytes(body)
    (root / "Downloads").mkdir()
    (root / "Downloads" / "Info.plist").write_bytes(body)
    _ok(state, "init")
    case_id = _lifecycle(state, root, "dedupe packages")
    _ok(state, "inspect", "--case", case_id)
    found = _ok(state, "find", "--case", case_id, "--duplicates")
    # Keeper is the shallower Downloads copy; the package member is redundant.
    assert found["sample_groups"][0]["keeper"] == "Downloads/Info.plist"
    assert "Fake.app" in found["sample_groups"][0]["redundant"][0]

    error = _err(state, "organize", "--case", case_id, "--effect", "trash")
    assert error["error_code"] == "PFI_PACKAGE_PROTECTED"
    # Nothing was compiled, persisted, or mutated.
    with Ledger(state / "ledger.sqlite3") as ledger:
        proposals = ledger.connection.execute(
            "SELECT COUNT(*) AS c FROM proposals"
        ).fetchone()["c"]
    assert proposals == 0
    assert (root / "Apps" / "Fake.app" / "Contents" / "Info.plist").read_bytes() == body


# --------------------------------------------------------------------------
# 9. iCloud placeholders are recorded, excluded, never downloaded
# --------------------------------------------------------------------------


def test_icloud_placeholder_excluded_from_find(tmp_path: Path) -> None:
    state = tmp_path / "state"
    root = tmp_path / "root"
    root.mkdir()
    body = b"video-bytes"
    (root / "Local").mkdir(parents=True)
    (root / "Local" / "movie_a.mov").write_bytes(body)
    (root / "Local" / "movie_b.mov").write_bytes(body)
    (root / "Local" / "trip_video.mov.icloud").write_bytes(body)
    _ok(state, "init")
    case_id = _lifecycle(state, root, "dedupe with placeholders")
    inspected = _ok(state, "inspect", "--case", case_id)
    assert inspected["roots"][0]["placeholder_files"] == 1

    found = _ok(state, "find", "--case", case_id, "--duplicates")
    assert found["skipped"]["placeholder"] == 1
    assert found["redundant_item_count"] == 1
    with Ledger(state / "ledger.sqlite3") as ledger:
        row = ledger.connection.execute(
            "SELECT materialization_state, content_sha256 FROM files "
            "WHERE relative_path='Local/trip_video.mov.icloud'"
        ).fetchone()
    assert str(row["materialization_state"]) == "placeholder"
    # Never hashed, never hydrated: the placeholder body was not read.
    assert row["content_sha256"] is None


# --------------------------------------------------------------------------
# 10. permission failure is coded, atomic, and leaves the ledger healthy
# --------------------------------------------------------------------------


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores file permissions")
def test_permission_failure_is_coded_and_atomic(tmp_path: Path) -> None:
    state = tmp_path / "state"
    root = tmp_path / "root"
    root.mkdir()
    fixture = _nested_duplicates(root)
    _ok(state, "init")
    case_id = _lifecycle(state, root, "permission refusal")
    _ok(state, "inspect", "--case", case_id)
    _ok(state, "find", "--case", case_id, "--duplicates")
    _ok(state, "organize", "--case", case_id, "--effect", "trash")
    reviewed = _ok(state, "review", "--case", case_id)

    fixture["redundant"].chmod(0o000)
    try:
        error = _err(
            state, "apply", "--case", case_id,
            "--approved-plan", reviewed["plan_hash"], "--actor", "pytest-owner",
        )
        assert error["error_code"] == "PFI_PERMISSION_DENIED"
        # Zero mutations: every source is still present.
        assert fixture["redundant"].exists()
        assert fixture["redundant_deep"].exists()
        with Ledger(state / "ledger.sqlite3") as ledger:
            approvals = ledger.connection.execute(
                "SELECT COUNT(*) AS c FROM capability_approvals"
            ).fetchone()["c"]
            transactions = ledger.connection.execute(
                "SELECT COUNT(*) AS c FROM transactions"
            ).fetchone()["c"]
        assert approvals == 0
        assert transactions == 0
    finally:
        fixture["redundant"].chmod(0o644)

    doctor = _ok(state, "doctor", "--no-paths")
    assert doctor["ok"] is True


# --------------------------------------------------------------------------
# 11. source changed after organize refuses apply
# --------------------------------------------------------------------------


def test_source_changed_refuses_apply_without_mutation(tmp_path: Path) -> None:
    state = tmp_path / "state"
    root = tmp_path / "root"
    root.mkdir()
    fixture = _nested_duplicates(root)
    _ok(state, "init")
    case_id = _lifecycle(state, root, "stale plan")
    _ok(state, "inspect", "--case", case_id)
    _ok(state, "find", "--case", case_id, "--duplicates")
    _ok(state, "organize", "--case", case_id, "--effect", "trash")
    reviewed = _ok(state, "review", "--case", case_id)

    fixture["redundant"].write_bytes(b"%PDF-1.4 tampered content %%EOF")
    error = _err(
        state, "apply", "--case", case_id,
        "--approved-plan", reviewed["plan_hash"], "--actor", "pytest-owner",
    )
    assert error["error_code"] == "PFI_SOURCE_CHANGED"
    assert fixture["redundant"].read_bytes() == b"%PDF-1.4 tampered content %%EOF"
    assert fixture["redundant_deep"].exists()
    with Ledger(state / "ledger.sqlite3") as ledger:
        transactions = ledger.connection.execute(
            "SELECT COUNT(*) AS c FROM transactions"
        ).fetchone()["c"]
    assert transactions == 0


# --------------------------------------------------------------------------
# 12. wrong plan hash mints no capability
# --------------------------------------------------------------------------


def test_wrong_plan_hash_mints_no_capability(tmp_path: Path) -> None:
    state = tmp_path / "state"
    root = tmp_path / "root"
    root.mkdir()
    _nested_duplicates(root)
    _ok(state, "init")
    case_id = _lifecycle(state, root, "hash mismatch")
    _ok(state, "inspect", "--case", case_id)
    _ok(state, "find", "--case", case_id, "--duplicates")
    _ok(state, "organize", "--case", case_id, "--effect", "trash")
    error = _err(
        state, "apply", "--case", case_id,
        "--approved-plan", "f" * 64, "--actor", "pytest-owner",
    )
    assert error["error_code"] == "PFI_PLAN_HASH_MISMATCH"
    with Ledger(state / "ledger.sqlite3") as ledger:
        approvals = ledger.connection.execute(
            "SELECT COUNT(*) AS c FROM capability_approvals"
        ).fetchone()["c"]
        transactions = ledger.connection.execute(
            "SELECT COUNT(*) AS c FROM transactions"
        ).fetchone()["c"]
    assert approvals == 0
    assert transactions == 0


# --------------------------------------------------------------------------
# 13. enrich is an honest unsupported stub
# --------------------------------------------------------------------------


def test_enrich_stub_is_honest(tmp_path: Path) -> None:
    state = tmp_path / "state"
    root = tmp_path / "root"
    root.mkdir()
    (root / "a.txt").write_text("alpha", encoding="utf-8")
    _ok(state, "init")
    case_id = _lifecycle(state, root, "enrich attempt")
    error = _err(state, "enrich", "--case", case_id)
    assert error["error_code"] == "PFI_UNSUPPORTED_OPERATION"
    assert error["ok"] is False
    assert error["command"] == "enrich"


# --------------------------------------------------------------------------
# 14. agent contract integration: context states across the lifecycle
# --------------------------------------------------------------------------


def test_context_reports_states_and_supported_next_actions(tmp_path: Path) -> None:
    state = tmp_path / "state"
    root = tmp_path / "root"
    root.mkdir()
    _nested_duplicates(root)
    _ok(state, "init")
    capabilities = _ok(state, "capabilities")
    supported = {
        entry["operation"] for entry in capabilities["operations"] if entry["supported"]
    }
    assert {"start", "inspect", "find", "organize", "review", "apply", "verify", "undo", "resume"} <= supported
    assert "enrich" not in supported

    case_id = _lifecycle(state, root, "contract walk")

    def context() -> dict[str, Any]:
        payload = _ok(state, "context", "--case", case_id)
        validate_contract("agent-context", payload)
        return payload

    observed: list[tuple[str, list[str]]] = []
    observed.append(("new", [action["id"] for action in context()["next_actions"]]))
    _ok(state, "inspect", "--case", case_id)
    inspected = context()
    observed.append((inspected["state"], [a["id"] for a in inspected["next_actions"]]))
    _ok(state, "find", "--case", case_id, "--duplicates")
    selected = context()
    observed.append((selected["state"], [a["id"] for a in selected["next_actions"]]))
    _ok(state, "organize", "--case", case_id, "--effect", "trash")
    planned = context()
    observed.append((planned["state"], [a["id"] for a in planned["next_actions"]]))
    reviewed = _ok(state, "review", "--case", case_id)
    applied = _ok(
        state, "apply", "--case", case_id,
        "--approved-plan", reviewed["plan_hash"], "--actor", "pytest-owner",
    )
    applied_context = context()
    observed.append((applied_context["state"], [a["id"] for a in applied_context["next_actions"]]))
    _ok(state, "undo", "--case", case_id, "--approve")
    undone_context = context()
    observed.append((undone_context["state"], [a["id"] for a in undone_context["next_actions"]]))

    assert observed == [
        ("new", ["inspect"]),
        ("inspected", ["find", "organize"]),
        ("selection_ready", ["organize"]),
        ("plan_compiled", ["review", "apply"]),
        ("applied", ["verify", "undo"]),
        ("undone", ["resume"]),
    ]
    assert applied["state"] == "completed"

    # A second fresh agent with only the case handle resumes full state.
    resumed = _ok(state, "resume", "--case", case_id)
    validate_contract("agent-context", resumed)
    assert resumed["state"] == "undone"
    assert [a["id"] for a in resumed["next_actions"]] == ["resume"]


# --------------------------------------------------------------------------
# 15. byte bounds are respected in real subprocesses
# --------------------------------------------------------------------------


def test_review_and_inspect_respect_max_bytes(tmp_path: Path) -> None:
    state = tmp_path / "state"
    root = tmp_path / "root"
    root.mkdir()
    _nested_duplicates(root)
    _ok(state, "init")
    case_id = _lifecycle(state, root, "byte bounds")
    completed = _pfi(state, "inspect", "--case", case_id, "--max-bytes", "4096")
    assert completed.returncode == 0, completed.stderr.decode("utf-8")
    assert len(completed.stdout) <= 4096
    payload = json.loads(completed.stdout.decode("utf-8"))
    assert completed.stdout.count(b"\n") == 1
    assert payload["summary_type"] == "task-inspect"

    _ok(state, "find", "--case", case_id, "--duplicates")
    _ok(state, "organize", "--case", case_id, "--effect", "trash")
    completed = _pfi(state, "review", "--case", case_id, "--max-bytes", "4096")
    assert completed.returncode == 0, completed.stderr.decode("utf-8")
    assert len(completed.stdout) <= 4096
    payload = json.loads(completed.stdout.decode("utf-8"))
    assert completed.stdout.count(b"\n") == 1
    assert payload["summary_type"] == "task-review"
    assert payload["plan_hash"]


# --------------------------------------------------------------------------
# façade preconditions and idempotency
# --------------------------------------------------------------------------


def test_start_is_idempotent_and_validates_arguments(tmp_path: Path) -> None:
    state = tmp_path / "state"
    root = tmp_path / "root"
    other = tmp_path / "other"
    root.mkdir()
    other.mkdir()
    (root / "a.txt").write_text("alpha", encoding="utf-8")
    _ok(state, "init")

    missing_objective = _err(state, "start", str(root))
    assert missing_objective["error_code"] == "PFI_INVALID_ARGUMENT"

    first = _ok(state, "start", str(root), "--objective", "idempotent start")
    second = _ok(state, "start", str(root), "--objective", "anything")
    assert first["case_id"] == second["case_id"]
    assert second["reused_case"] is True

    other_case = _ok(state, "start", str(other), "--objective", "second case")
    wrong_root = _err(state, "start", str(root), "--case", other_case["case_id"])
    assert wrong_root["error_code"] == "PFI_STATE_MISMATCH"

    inaccessible = _err(state, "start", str(tmp_path / "missing"))
    assert inaccessible["error_code"] == "PFI_INVALID_ARGUMENT"


def test_organize_find_review_preconditions_are_coded(tmp_path: Path) -> None:
    state = tmp_path / "state"
    root = tmp_path / "root"
    root.mkdir()
    _nested_duplicates(root)
    _ok(state, "init")
    case_id = _lifecycle(state, root, "preconditions")

    unsupported = _err(state, "find", "--case", case_id)
    assert unsupported["error_code"] == "PFI_UNSUPPORTED_OPERATION"

    not_inspected = _err(state, "find", "--case", case_id, "--duplicates")
    assert not_inspected["error_code"] == "PFI_STATE_MISMATCH"

    no_selection = _err(state, "organize", "--case", case_id)
    assert no_selection["error_code"] == "PFI_STATE_MISMATCH"

    no_proposal = _err(state, "review", "--case", case_id)
    assert no_proposal["error_code"] == "PFI_STATE_MISMATCH"

    no_transaction = _err(state, "verify", "--case", case_id)
    assert no_transaction["error_code"] == "PFI_STATE_MISMATCH"

    _ok(state, "inspect", "--case", case_id)
    _ok(state, "find", "--case", case_id, "--duplicates")
    missing_destination = _err(
        state, "organize", "--case", case_id, "--effect", "move"
    )
    assert missing_destination["error_code"] == "PFI_INVALID_ARGUMENT"


def test_inspect_reuses_complete_run_and_undo_requires_approve(tmp_path: Path) -> None:
    state = tmp_path / "state"
    root = tmp_path / "root"
    root.mkdir()
    _nested_duplicates(root)
    _ok(state, "init")
    case_id = _lifecycle(state, root, "reuse and approve")
    first = _ok(state, "inspect", "--case", case_id)
    second = _ok(state, "inspect", "--case", case_id)
    assert first["runs"][0]["run_id"] == second["runs"][0]["run_id"]
    with Ledger(state / "ledger.sqlite3") as ledger:
        runs = ledger.connection.execute(
            "SELECT COUNT(*) AS c FROM pipeline_runs"
        ).fetchone()["c"]
    assert runs == 1

    _ok(state, "find", "--case", case_id, "--duplicates")
    _ok(state, "organize", "--case", case_id, "--effect", "trash")
    reviewed = _ok(state, "review", "--case", case_id)
    _ok(
        state, "apply", "--case", case_id,
        "--approved-plan", reviewed["plan_hash"], "--actor", "pytest-owner",
    )
    refused = _err(state, "undo", "--case", case_id)
    assert refused["error_code"] == "PFI_APPROVAL_REQUIRED"
    undone = _ok(state, "undo", "--case", case_id, "--approve")
    assert undone["state"] == "undone"
