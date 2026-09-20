"""Phase 1 agent-contract coverage: capabilities, context, explain, errors.

Byte-ceiling and reconstruction cases run ``bin/pfi`` subprocesses against a
disposable state directory under tmp_path so the observed bytes are real
stdout bytes from a fresh process.  No test touches a valuable directory.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any, Iterator

import pytest

from pfi.agentapi import (
    ERROR_CODES,
    OPERATIONS,
    PFIError,
    capabilities,
    case_context,
    explain,
)
from pfi.cases import create_case, link_case_object, set_case_status
from pfi.cli import build_parser
from pfi.contracts import validate_contract
from pfi.db import Ledger
from pfi.plans import (
    apply_proposal,
    create_approval,
    create_proposal,
    undo_transaction,
)
from pfi.reviews import create_review_item
from pfi.scanner import scan_root
from pfi.search import create_selection


REPOSITORY = Path(__file__).resolve().parents[1]
PFI = REPOSITORY / "bin" / "pfi"


def _pfi(state_dir: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [str(PFI), "--state-dir", str(state_dir), *args],
        cwd=REPOSITORY,
        capture_output=True,
        timeout=180,
        check=False,
    )


def _ok(state_dir: Path, *args: str) -> dict[str, Any]:
    completed = _pfi(state_dir, *args)
    assert completed.returncode == 0, completed.stderr.decode("utf-8")
    return json.loads(completed.stdout.decode("utf-8"))


def _spec(root: Path, **overrides: Any) -> dict[str, Any]:
    spec: dict[str, Any] = {
        "schema_version": 1,
        "objective": "Exercise the disposable fixture tree.",
        "operating_mode": "shadow_organization",
        "roots": [str(root)],
        "actor": "pytest",
    }
    spec.update(overrides)
    return spec


def _case(ledger: Ledger, root: Path, **overrides: Any) -> str:
    return create_case(ledger, _spec(root, **overrides))["case_id"]


def _review_item(index: int) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "review_kind": "enrichment-request",
        "subject": {"kind": "file", "handle": f"file-{index}"},
        "reason": "Confirm the requested enrichment " + "x" * 200,
        "requested_action": "enrich",
        "priority": "normal",
        "evidence": {"summary": "Fixture evidence for the pagination contract."},
        "actor": "pytest",
    }


def _walk_lists(value: Any) -> Iterator[list[Any]]:
    if isinstance(value, list):
        yield value
        for item in value:
            yield from _walk_lists(item)
    elif isinstance(value, dict):
        for child in value.values():
            yield from _walk_lists(child)


def _walk_keys(value: Any) -> Iterator[str]:
    if isinstance(value, dict):
        for key, child in value.items():
            yield str(key)
            yield from _walk_keys(child)
    elif isinstance(value, list):
        for item in value:
            yield from _walk_keys(item)


def _assert_legal_next_actions(envelope: dict[str, Any]) -> None:
    actions = envelope["next_actions"]
    assert actions, "next_actions must never be empty"
    for action in actions:
        assert {
            "id", "command", "mutates_filesystem", "writes_ledger", "description",
        } <= set(action)
        if action["id"] in OPERATIONS:
            entry = OPERATIONS[action["id"]]
            assert entry["supported"] is True, (
                f"next_actions advertises unsupported operation {action['id']}"
            )
            assert action["mutates_filesystem"] == entry["mutates_filesystem"]
            assert action["writes_ledger"] == entry["writes_ledger"]
        else:
            assert action["id"] == "wait"
            assert action["command"] is None
            assert action["description"] == "no supported operations for this state yet"


def test_agent_outputs_validate_against_their_contracts(tmp_path: Path) -> None:
    root = tmp_path / "source"
    root.mkdir()
    (root / "a.txt").write_text("alpha", encoding="utf-8")
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        case_id = _case(ledger, root)
        caps = capabilities(ledger)
        validate_contract("agent-capabilities", caps)
        assert caps["schema_version"] == 1
        focused = capabilities(ledger, intent="search")
        validate_contract("agent-capabilities", focused)
        assert [entry["intent"] for entry in focused["intents"]] == ["search"]
        context = case_context(ledger, case_id, max_bytes=8192)
        validate_contract("agent-context", context)
        assert context["state"] == "new"
        explained = explain("PFI_CURSOR_INVALID")
        validate_contract("agent-explain", explained)
        assert explained["code"] == "PFI_CURSOR_INVALID"


def test_context_byte_ceiling_is_exact_in_subprocess(tmp_path: Path) -> None:
    state = tmp_path / "state"
    root = tmp_path / "root"
    root.mkdir()
    (root / "note.txt").write_text("hello", encoding="utf-8")
    spec_path = tmp_path / "spec.json"
    spec_path.write_text(json.dumps(_spec(root)), encoding="utf-8")
    _ok(state, "init")
    case_id = _ok(state, "case-create", str(spec_path))["case_id"]
    for max_bytes in ("4096", "8192", "12000", "131072"):
        completed = _pfi(state, "context", "--case", case_id, "--max-bytes", max_bytes)
        assert completed.returncode == 0, completed.stderr.decode("utf-8")
        assert len(completed.stdout) <= int(max_bytes)
        payload = json.loads(completed.stdout.decode("utf-8"))
        assert payload["byte_count"] == len(completed.stdout) - 1
        assert completed.stdout.count(b"\n") == 1

    # A maximal multi-byte objective cannot fit even in the minimal envelope
    # at the 4096-byte floor.
    heavy_spec = tmp_path / "heavy-spec.json"
    heavy_spec.write_text(json.dumps(_spec(root, objective="整" * 2000)), encoding="utf-8")
    heavy_id = _ok(state, "case-create", str(heavy_spec))["case_id"]
    refused = _pfi(state, "context", "--case", heavy_id, "--max-bytes", "4096")
    assert refused.returncode == 2
    assert refused.stdout == b""
    error = json.loads(refused.stderr.decode("utf-8"))
    validate_contract("agent-error", error)
    assert error["error_code"] == "PFI_OUTPUT_TOO_LARGE"
    assert error["ok"] is False

    generous = _pfi(state, "context", "--case", heavy_id, "--max-bytes", "8192")
    assert generous.returncode == 0
    assert len(generous.stdout) <= 8192


def test_cursor_round_trip_stability_and_invalid_cursor(tmp_path: Path) -> None:
    root = tmp_path / "source"
    root.mkdir()
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        case_id = _case(ledger, root)
        for index in range(12):
            create_review_item(ledger, case_id, _review_item(index))
        first = case_context(ledger, case_id, max_bytes=12000)
        assert first["summary"]["unresolved_reviews"] == 12
        assert len(first["decisions_needed"]) == 10
        assert first["continuation"] is not None
        repeated = case_context(ledger, case_id, max_bytes=12000)
        assert repeated["continuation"] == first["continuation"]
        second = case_context(
            ledger, case_id, cursor=first["continuation"], max_bytes=12000
        )
        first_ids = {item["review_item_id"] for item in first["decisions_needed"]}
        second_ids = {item["review_item_id"] for item in second["decisions_needed"]}
        assert len(second_ids) == 2
        assert not first_ids & second_ids
        assert second["continuation"] is None
        with pytest.raises(PFIError) as caught:
            case_context(ledger, case_id, cursor="@@not-a-cursor@@", max_bytes=12000)
        assert caught.value.code == "PFI_CURSOR_INVALID"


def test_context_never_expands_file_manifests(tmp_path: Path) -> None:
    root = tmp_path / "many"
    root.mkdir()
    for index in range(300):
        # Each consecutive pair of files shares one distinct body.
        (root / f"f{index:03d}.txt").write_text(f"pair-{index // 2}", encoding="utf-8")
    state = tmp_path / "state"
    spec_path = tmp_path / "spec.json"
    spec_path.write_text(json.dumps(_spec(root)), encoding="utf-8")
    _ok(state, "init")
    case_id = _ok(state, "case-create", str(spec_path))["case_id"]
    scan = _ok(state, "scan", str(root), "--hash")
    _ok(state, "case-link", case_id, "--type", "root", "--target", scan["root_id"])
    completed = _pfi(state, "context", "--case", case_id)
    assert completed.returncode == 0, completed.stderr.decode("utf-8")
    assert len(completed.stdout) <= 12000
    payload = json.loads(completed.stdout.decode("utf-8"))
    validate_contract("agent-context", payload)
    assert payload["summary"]["files_considered"] == 300
    assert payload["summary"]["exact_duplicate_groups"] == 150
    assert payload["summary"]["duplicate_items"] == 300
    for list_value in _walk_lists(payload):
        assert len(list_value) <= 50
    keys = set(_walk_keys(payload))
    assert not keys & {"items", "files", "manifest", "links", "roots"}


def test_state_derivation_and_legal_action_filtering(tmp_path: Path) -> None:
    root = tmp_path / "source"
    root.mkdir()
    (root / "a.txt").write_text("alpha", encoding="utf-8")
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        case_id = _case(ledger, root)
        contexts = [case_context(ledger, case_id, max_bytes=8192)]
        assert contexts[-1]["state"] == "new"

        scan = scan_root(ledger, root, hash_all=True)
        link_case_object(ledger, case_id, link_type="root", target_id=scan["root_id"])
        contexts.append(case_context(ledger, case_id, max_bytes=8192))
        assert contexts[-1]["state"] == "inspected"
        assert contexts[-1]["summary"]["files_considered"] == 1

        row = ledger.connection.execute(
            "SELECT file_id, byte_size FROM files WHERE status='active'"
        ).fetchone()
        selection = create_selection(
            ledger, file_ids=[row["file_id"]],
            query={"type": "explicit", "reason": "agent contract test"},
            root_id=scan["root_id"],
        )
        link_case_object(
            ledger, case_id, link_type="selection", target_id=selection["selection_id"]
        )
        contexts.append(case_context(ledger, case_id, max_bytes=8192))
        assert contexts[-1]["state"] == "selection_ready"

        proposal = create_proposal(ledger, {
            "selection_id": selection["selection_id"],
            "summary": "copy one fixture file",
            "operations": [{
                "file_id": row["file_id"], "action": "copy",
                "destination_relative_path": "Archive/a.txt",
                "reason": "agent contract test",
            }],
        })
        link_case_object(
            ledger, case_id, link_type="proposal", target_id=proposal["proposal_id"]
        )
        contexts.append(case_context(ledger, case_id, max_bytes=8192))
        assert contexts[-1]["state"] == "plan_compiled"

        approval = create_approval(
            ledger, proposal["proposal_id"], proposal["plan_hash"],
            actor="pytest", effects=["copy"], max_items=1,
            max_bytes=int(row["byte_size"]),
        )
        transaction = apply_proposal(
            ledger, proposal["proposal_id"], approval["approval_id"], actor="pytest",
        )
        link_case_object(
            ledger, case_id, link_type="transaction",
            target_id=transaction["transaction_id"],
        )
        contexts.append(case_context(ledger, case_id, max_bytes=8192))
        assert contexts[-1]["state"] == "applied"

        undo_transaction(
            ledger, transaction["transaction_id"], transaction["transaction_id"],
            actor="pytest",
        )
        contexts.append(case_context(ledger, case_id, max_bytes=8192))
        assert contexts[-1]["state"] == "undone"

        set_case_status(ledger, case_id, "completed")
        contexts.append(case_context(ledger, case_id, max_bytes=8192))
        assert contexts[-1]["state"] == "completed"
        assert any("completed" in warning for warning in contexts[-1]["warnings"])

        for context in contexts:
            validate_contract("agent-context", context)
            _assert_legal_next_actions(context)
        assert [context["state"] for context in contexts] == [
            "new", "inspected", "selection_ready", "plan_compiled", "applied",
            "undone", "completed",
        ]

        with_intent = case_context(
            ledger, case_id, intent="organize", max_bytes=8192
        )
        assert with_intent["intent"] == "organize"
        with pytest.raises(PFIError) as caught:
            case_context(ledger, case_id, intent="grant-wishes", max_bytes=8192)
        assert caught.value.code == "PFI_UNSUPPORTED_INTENT"


def test_error_taxonomy_registry_and_unknown_case(tmp_path: Path) -> None:
    state = tmp_path / "state"
    _ok(state, "init")
    refused = _pfi(state, "context", "--case", "no-such-case")
    assert refused.returncode == 2
    assert refused.stdout == b""
    error = json.loads(refused.stderr.decode("utf-8"))
    validate_contract("agent-error", error)
    assert error["error_code"] == "PFI_CASE_NOT_FOUND"
    assert error["command"] == "context"
    assert "Traceback" not in refused.stderr.decode("utf-8")

    for code, entry in ERROR_CODES.items():
        payload = explain(code)
        validate_contract("agent-explain", payload)
        assert payload == {
            "schema_version": 1,
            "summary_type": "agent-explain",
            "code": code,
            "summary": entry["summary"],
            "detail": entry["detail"],
            "recovery": entry["recovery"],
        }
    with pytest.raises(PFIError) as caught:
        explain("PFI_NOT_A_REGISTERED_CODE")
    assert caught.value.code == "PFI_INVALID_ARGUMENT"
    unknown_code = _pfi(state, "explain", "PFI_NOT_A_REGISTERED_CODE")
    assert unknown_code.returncode == 2
    unknown_payload = json.loads(unknown_code.stderr.decode("utf-8"))
    validate_contract("agent-error", unknown_payload)
    assert unknown_payload["error_code"] == "PFI_INVALID_ARGUMENT"

    # A PFIError raised with an unregistered code collapses to the stable
    # internal code so explain() can always serve it.
    stray = PFIError("PFI_NEVER_REGISTERED")
    assert stray.code == "PFI_INTERNAL_ERROR"


def test_agent_commands_require_an_initialized_ledger(tmp_path: Path) -> None:
    state = tmp_path / "uninitialized"
    state.mkdir()
    for args in (
        ("capabilities",),
        ("context", "--case", "any"),
        ("explain", "PFI_NOT_INITIALIZED"),
    ):
        completed = _pfi(state, *args)
        assert completed.returncode == 2, args
        error = json.loads(completed.stderr.decode("utf-8"))
        validate_contract("agent-error", error)
        assert error["error_code"] == "PFI_NOT_INITIALIZED"
        assert error["recovery"] == "pfi init"


def test_context_reconstructs_state_in_a_fresh_process(tmp_path: Path) -> None:
    state = tmp_path / "state"
    root = tmp_path / "fresh"
    root.mkdir()
    for index in range(25):
        (root / f"file-{index:02d}.txt").write_text(f"body {index}", encoding="utf-8")
    spec_path = tmp_path / "spec.json"
    spec_path.write_text(json.dumps(_spec(root)), encoding="utf-8")
    _ok(state, "init")
    case_id = _ok(state, "case-create", str(spec_path))["case_id"]
    scan = _ok(state, "scan", str(root))
    _ok(state, "case-link", case_id, "--type", "root", "--target", scan["root_id"])

    # A separate process that knows only the case handle.
    completed = _pfi(state, "context", "--case", case_id)
    assert completed.returncode == 0, completed.stderr.decode("utf-8")
    payload = json.loads(completed.stdout.decode("utf-8"))
    validate_contract("agent-context", payload)
    assert payload["state"] == "inspected"
    assert payload["summary"]["files_considered"] == 25
    assert payload["byte_count"] == len(completed.stdout) - 1


def test_capabilities_only_advertise_real_subcommands() -> None:
    advertised = {
        name for name, entry in OPERATIONS.items() if entry["supported"]
    }
    # Phase 2 turned on every task verb except enrich, whose command exists
    # but honestly reports PFI_UNSUPPORTED_OPERATION until its orchestration
    # lands.
    assert advertised == {
        "capabilities", "context", "explain", "start", "inspect", "find",
        "organize", "review", "apply", "verify", "undo", "resume",
    }
    assert OPERATIONS["enrich"]["supported"] is False
    for name in sorted(advertised):
        with pytest.raises(SystemExit) as caught:
            build_parser().parse_args([name, "--help"])
        assert caught.value.code == 0


def test_context_rejects_out_of_range_max_bytes(tmp_path: Path) -> None:
    root = tmp_path / "source"
    root.mkdir()
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        case_id = _case(ledger, root)
        for bad in (100, 2_000_000):
            with pytest.raises(PFIError) as caught:
                case_context(ledger, case_id, max_bytes=bad)
            assert caught.value.code == "PFI_INVALID_ARGUMENT"
        with pytest.raises(PFIError) as caught:
            capabilities(ledger, max_bytes=100)
        assert caught.value.code == "PFI_INVALID_ARGUMENT"
