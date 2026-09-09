"""Milestone 7 acceptance: durable Case v1 envelope and bounded admission."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
from pathlib import Path
from typing import Any

import pytest

from pfi.cases import (
    case_details,
    case_summary,
    create_case,
    link_case_object,
    preview_root,
    resume_case,
    set_case_status,
)
from pfi.cli import main as cli_main
from pfi.db import Ledger, SCHEMA_VERSION
from pfi.maintenance import backup_ledger, doctor, export_ledger
from pfi.runs import run_spec
from pfi.scanner import register_root, scan_root
from pfi.search import create_selection


REPOSITORY = Path(__file__).resolve().parents[1]
PFI = REPOSITORY / "bin" / "pfi"


def _spec(tmp_path: Path, **overrides: Any) -> dict[str, Any]:
    spec: dict[str, Any] = {
        "schema_version": 1,
        "objective": "Review duplicates in the disposable fixture and plan a shadow organization.",
        "operating_mode": "shadow_organization",
        "constraints": {"max_roots": 2, "stop_before": "proposal"},
        "roots": [str(tmp_path / "source")],
        "actor": "owner",
    }
    spec.update(overrides)
    return spec


def _fixture_tree(tmp_path: Path) -> Path:
    root = tmp_path / "source"
    (root / "documents" / "2026").mkdir(parents=True)
    (root / "documents" / "2026" / "receipt-a.txt").write_text("receipt", encoding="utf-8")
    (root / "documents" / "2026" / "receipt-b.txt").write_text("receipt", encoding="utf-8")
    (root / "photo.jpg").write_bytes(b"jpeg-bytes")
    (root / "photo.xmp").write_text("<xmp/>", encoding="utf-8")
    (root / "notes.txt").write_text("notes", encoding="utf-8")
    (root / "Sample.app").mkdir()
    (root / "Sample.app" / "inner.txt").write_text("bundle member", encoding="utf-8")
    (root / "offline.pdf.icloud").write_bytes(b"placeholder")
    (root / "archives").mkdir()
    for index in range(5):
        (root / "archives" / f"old-{index}.pdf").write_bytes(b"x" * 10)
    return root


def test_schema_v20_retains_case_envelope_tables(tmp_path: Path) -> None:
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        assert SCHEMA_VERSION >= 22
        versions = [
            row["version"]
            for row in ledger.connection.execute(
                "SELECT version FROM schema_migrations ORDER BY version"
            )
        ]
        assert versions == list(range(1, SCHEMA_VERSION + 1))
        for table in ("cases", "case_roots", "case_links", "case_events"):
            assert ledger.connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
            ).fetchone() is not None


def test_preview_observes_tree_without_registering_or_mutating(tmp_path: Path) -> None:
    root = _fixture_tree(tmp_path)
    state = tmp_path / "state"
    with Ledger(state / "ledger.sqlite3") as ledger:
        before = {path: path.stat().st_mtime_ns for path in root.rglob("*")}
        preview = preview_root(root)
        again = preview_root(root)
        assert preview == again
        assert preview["file_count"] == 12
        assert preview["total_bytes"] == sum(
            path.stat().st_size for path in root.rglob("*") if path.is_file()
        )
        extensions = {facet["extension"]: facet["count"] for facet in preview["extension_facets"]}
        assert extensions[".txt"] == 4
        assert extensions[".pdf"] == 5
        assert extensions[".xmp"] == 1
        assert extensions[".icloud"] == 1
        assert preview["max_depth"] == 2
        assert preview["max_fanout"] >= 3
        assert preview["placeholder_count"] == 1
        assert preview["sidecar_count"] == 1
        assert preview["sidecar_facets"] == {".xmp": 1}
        assert preview["likely_packages"] == ["Sample.app"]
        assert preview["truncated"] is False
        assert "observation" in preview
        # The preview is observational only: nothing entered the ledger and
        # no source path changed.
        for table in ("roots", "files", "scans"):
            assert ledger.connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
        after = {path: path.stat().st_mtime_ns for path in root.rglob("*")}
        assert before == after


def test_preview_is_bounded_and_reports_inaccessible_material(tmp_path: Path) -> None:
    root = _fixture_tree(tmp_path)
    truncated = preview_root(root, max_entries=3)
    assert truncated["truncated"] is True
    assert truncated["entry_count"] == 3
    assert truncated["directory_count"] == 3
    assert truncated["file_count"] == 0

    with pytest.raises(ValueError, match="max_entries"):
        preview_root(root, max_entries=0)
    with pytest.raises(ValueError, match="max_depth"):
        preview_root(root, max_depth=65)

    deep = preview_root(root, max_depth=1)
    assert deep["depth_limit"] == 1
    assert any("depth limit" in entry["error"] for entry in deep["inaccessible"])

    locked = root / "locked"
    locked.mkdir()
    (locked / "secret.txt").write_text("unreadable directory", encoding="utf-8")
    locked.chmod(0o000)
    try:
        preview = preview_root(root)
        if os.geteuid() != 0:
            assert preview["inaccessible_count"] >= 1
            assert any(entry["relative_path"].startswith("locked") for entry in preview["inaccessible"])
    finally:
        locked.chmod(0o755)


def test_case_create_records_proposed_roots_and_events(tmp_path: Path) -> None:
    root = _fixture_tree(tmp_path)
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        created = create_case(ledger, _spec(tmp_path))
        assert created["status"] == "open"
        assert created["proposed_roots"][0]["file_count"] == 12
        row = ledger.connection.execute("SELECT * FROM cases").fetchone()
        assert row["objective"].startswith("Review duplicates")
        assert row["operating_mode"] == "shadow_organization"
        assert json.loads(row["constraints_json"])["stop_before"] == "proposal"
        proposed = ledger.connection.execute("SELECT * FROM case_roots").fetchone()
        assert proposed["root_id"] is None
        assert json.loads(proposed["preview_json"])["file_count"] == 12
        events = [
            row["event_type"]
            for row in ledger.connection.execute(
                "SELECT event_type FROM case_events ORDER BY rowid"
            )
        ]
        assert events == ["created", "root-proposed"]


def test_case_create_refusals_leave_zero_side_effects(tmp_path: Path) -> None:
    _fixture_tree(tmp_path)
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        for bad in (
            _spec(tmp_path, roots=[str(tmp_path / "source"), str(tmp_path / "source")]),
            _spec(tmp_path, roots=[str(tmp_path / "source"), str(tmp_path)], constraints={"max_roots": 1}),
            _spec(tmp_path, roots=[str(tmp_path / "missing-root")]),
            {"schema_version": 1, "objective": "no mode", "operating_mode": "autonomous-mutation"},
            {"schema_version": 1, "operating_mode": "read_only"},
        ):
            with pytest.raises(ValueError):
                create_case(ledger, bad)
        for table in ("cases", "case_roots", "case_links", "case_events"):
            assert ledger.connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0


def test_case_envelope_is_append_only(tmp_path: Path) -> None:
    root = _fixture_tree(tmp_path)
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        scan = scan_root(ledger, root, hash_all=True)
        created = create_case(ledger, _spec(tmp_path))
        case_id = created["case_id"]
        link_case_object(ledger, case_id, link_type="root", target_id=scan["root_id"])
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            ledger.connection.execute(
                "UPDATE cases SET objective='rewritten' WHERE case_id=?", (case_id,)
            )
        ledger.connection.rollback()
        with pytest.raises(sqlite3.IntegrityError, match="abandoned"):
            ledger.connection.execute("DELETE FROM cases WHERE case_id=?", (case_id,))
        ledger.connection.rollback()
        # Status updates remain the only mutable case column.
        set_case_status(ledger, case_id, "waiting-for-review", reason="awaiting owner")
        link_row = ledger.connection.execute("SELECT * FROM case_links").fetchone()
        event_row = ledger.connection.execute("SELECT * FROM case_events").fetchone()
        for statement in (
            "UPDATE case_links SET target_id='x' WHERE case_link_id=?",
            "DELETE FROM case_links WHERE case_link_id=?",
            "UPDATE case_events SET payload_json='{}' WHERE case_event_id=?",
            "DELETE FROM case_events WHERE case_event_id=?",
            "UPDATE case_roots SET preview_json='{}' WHERE case_id=?",
            "DELETE FROM case_roots WHERE case_id=?",
        ):
            parameter = case_id if statement.endswith("case_id=?") else (
                link_row["case_link_id"] if "case_links" in statement else event_row["case_event_id"]
            )
            with pytest.raises(sqlite3.IntegrityError, match="append-only"):
                ledger.connection.execute(statement, (parameter,))
            ledger.connection.rollback()
        assert ledger.connection.execute(
            "SELECT status FROM cases WHERE case_id=?", (case_id,)
        ).fetchone()["status"] == "waiting-for-review"


def test_case_link_admission_targets_and_reuse(tmp_path: Path) -> None:
    root = _fixture_tree(tmp_path)
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        scan = scan_root(ledger, root, hash_all=True)
        case_id = create_case(ledger, _spec(tmp_path))["case_id"]
        rows = ledger.connection.execute(
            "SELECT file_id FROM files WHERE status='active' ORDER BY relative_path"
        ).fetchall()
        selection = create_selection(
            ledger, file_ids=[row["file_id"] for row in rows],
            query={"type": "fixture"}, root_id=scan["root_id"],
        )

        with pytest.raises(ValueError, match="unknown selection target"):
            link_case_object(ledger, case_id, link_type="selection", target_id="sel-404")
        with pytest.raises(ValueError, match="link_type"):
            link_case_object(ledger, case_id, link_type="capability", target_id="cap-1")

        first = link_case_object(ledger, case_id, link_type="selection", target_id=selection["selection_id"])
        assert first["reused"] is False
        repeated = link_case_object(ledger, case_id, link_type="selection", target_id=selection["selection_id"])
        assert repeated["reused"] is True
        assert ledger.connection.execute("SELECT COUNT(*) FROM case_links").fetchone()[0] == 1

        admitted = link_case_object(
            ledger, case_id, link_type="root", target_id=scan["root_id"],
            note="baseline admission",
        )
        assert admitted["reused"] is False
        root_row = ledger.connection.execute("SELECT * FROM case_roots").fetchone()
        assert root_row["root_id"] == scan["root_id"]
        with pytest.raises(sqlite3.IntegrityError, match="admission"):
            ledger.connection.execute(
                "UPDATE case_roots SET root_id='other' WHERE case_id=?", (case_id,)
            )
        ledger.connection.rollback()
        with pytest.raises(sqlite3.IntegrityError, match="admission"):
            ledger.connection.execute(
                "UPDATE case_roots SET root_id=NULL WHERE case_id=?", (case_id,)
            )
        ledger.connection.rollback()

        summary = case_summary(ledger, case_id)
        assert summary["link_counts"] == {"root": 1, "selection": 1}
        assert summary["roots"][0]["state"] == "admitted"
        events = [
            row["event_type"]
            for row in ledger.connection.execute(
                "SELECT event_type FROM case_events ORDER BY rowid"
            )
        ]
        assert events == ["created", "root-proposed", "linked", "root-admitted", "linked"]

        other = tmp_path / "other"
        other.mkdir()
        other_root = register_root(ledger, other)
        with pytest.raises(ValueError, match="outside the paths proposed"):
            link_case_object(
                ledger, case_id, link_type="root", target_id=other_root["root_id"]
            )
        with pytest.raises(ValueError, match="actor"):
            link_case_object(
                ledger, case_id, link_type="root", target_id=scan["root_id"], actor=""
            )
        set_case_status(ledger, case_id, "completed")
        with pytest.raises(ValueError, match="cannot accept new links"):
            link_case_object(
                ledger, case_id, link_type="root", target_id=scan["root_id"]
            )


def test_case_status_transitions_and_resume(tmp_path: Path) -> None:
    _fixture_tree(tmp_path)
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        case_id = create_case(ledger, _spec(tmp_path))["case_id"]
        with pytest.raises(ValueError, match="already"):
            set_case_status(ledger, case_id, "open", actor="owner")
        set_case_status(ledger, case_id, "waiting-for-review")
        resumed = resume_case(ledger, case_id)
        assert resumed["summary_type"] == "case-resume"
        assert resumed["status"] == "waiting-for-review"
        assert resumed["objective"].startswith("Review duplicates")
        assert resumed["recent_events"][-1]["event_type"] == "resumed"
        assert resumed["byte_count"] <= 131_072

        ready = resume_case(ledger, case_id, actor="owner", set_status="ready")
        assert ready["status"] == "ready"
        resume_case(ledger, case_id, set_status="completed")
        with pytest.raises(ValueError, match="completed"):
            resume_case(ledger, case_id)
        with pytest.raises(ValueError, match="cannot transition"):
            set_case_status(ledger, case_id, "open")
        events = [
            row["event_type"]
            for row in ledger.connection.execute(
                "SELECT event_type FROM case_events ORDER BY rowid"
            )
        ]
        assert events.count("status-changed") == 3
        assert events[-1] == "resumed"


def test_runspec_attaches_to_case_and_respects_constraints(tmp_path: Path) -> None:
    root = _fixture_tree(tmp_path)
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        registered = register_root(ledger, root)
        case_id = create_case(ledger, _spec(tmp_path))["case_id"]

        broader = {
            "schema_version": 1, "case_id": case_id,
            "roots": [registered["root_id"]], "resource_profile": "balanced",
            "stop_before": "mutation", "index_profile": "none",
        }
        with pytest.raises(ValueError, match="less restrictive"):
            run_spec(ledger, broader)
        assert ledger.connection.execute("SELECT COUNT(*) FROM pipeline_runs").fetchone()[0] == 0

        too_many_roots = {
            "schema_version": 1, "case_id": case_id,
            "roots": [registered["root_id"]] * 3,
            "resource_profile": "balanced", "stop_before": "proposal",
            "index_profile": "none",
        }
        with pytest.raises(ValueError, match="max_roots"):
            run_spec(ledger, too_many_roots)

        compatible = {
            "schema_version": 1, "case_id": case_id,
            "roots": [registered["root_id"]], "resource_profile": "balanced",
            "stop_before": "proposal", "index_profile": "none",
        }
        result = run_spec(ledger, compatible)
        assert result["run"]["state"] == "complete"
        links = ledger.connection.execute(
            "SELECT * FROM case_links WHERE case_id=? AND link_type='pipeline-run'", (case_id,)
        ).fetchall()
        assert len(links) == 1
        assert links[0]["target_id"] == result["run"]["run_id"]

        resumed = run_spec(ledger, None, resume_run_id=result["run"]["run_id"])
        assert resumed["run"]["run_id"] == result["run"]["run_id"]
        assert ledger.connection.execute("SELECT COUNT(*) FROM case_links").fetchone()[0] == 2
        admitted = ledger.connection.execute(
            "SELECT root_id FROM case_roots WHERE case_id=?", (case_id,)
        ).fetchone()
        assert admitted["root_id"] == registered["root_id"]

        set_case_status(ledger, case_id, "completed")
        resumed_after_close = run_spec(
            ledger, None, resume_run_id=result["run"]["run_id"]
        )
        assert resumed_after_close["run"]["run_id"] == result["run"]["run_id"]

        terminal = create_case(ledger, _spec(tmp_path, roots=[], objective="closed case"))["case_id"]
        set_case_status(ledger, terminal, "abandoned")
        with pytest.raises(ValueError, match="abandoned"):
            run_spec(ledger, {
                "schema_version": 1, "case_id": terminal,
                "roots": [registered["root_id"]], "resource_profile": "balanced",
                "stop_before": "proposal", "index_profile": "none",
            })


def test_runspec_case_scope_and_resource_constraints_fail_closed(tmp_path: Path) -> None:
    root = _fixture_tree(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        registered = register_root(ledger, root)
        outside_registered = register_root(ledger, outside)
        case_id = create_case(ledger, _spec(
            tmp_path,
            constraints={
                "max_roots": 1,
                "max_files": 20,
                "max_input_bytes": 1000,
                "stop_before": "proposal",
            },
        ))["case_id"]

        base = {
            "schema_version": 1,
            "case_id": case_id,
            "roots": [registered["root_id"]],
            "resource_profile": "balanced",
            "stop_before": "proposal",
            "index_profile": "none",
        }
        with pytest.raises(ValueError, match="must declare max_files"):
            run_spec(ledger, base)
        with pytest.raises(ValueError, match="max_files 21 exceeds"):
            run_spec(ledger, {**base, "limits": {
                "max_files": 21, "max_input_bytes": 1000,
            }})
        with pytest.raises(ValueError, match="max_input_bytes 1001 exceeds"):
            run_spec(ledger, {**base, "limits": {
                "max_files": 20, "max_input_bytes": 1001,
            }})
        with pytest.raises(ValueError, match="outside the case's proposed scope"):
            run_spec(ledger, {**base,
                "roots": [outside_registered["root_id"]],
                "limits": {"max_files": 20, "max_input_bytes": 1000},
            })
        assert ledger.connection.execute(
            "SELECT COUNT(*) FROM pipeline_runs"
        ).fetchone()[0] == 0


def test_case_outputs_are_cursor_and_byte_bounded(tmp_path: Path) -> None:
    root = _fixture_tree(tmp_path)
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        case_id = create_case(ledger, _spec(tmp_path))["case_id"]
        for _ in range(12):
            resume_case(ledger, case_id, actor="bounded-agent")
        page = case_summary(ledger, case_id, limit=5, max_bytes=4096)
        assert page["truncated"] is True
        assert len(page["items"]) <= 5
        assert page["byte_count"] <= 4096
        assert page["next_cursor"]
        seen: list[str] = []
        while page["next_cursor"]:
            seen.extend(item["cursor_key"] for item in page["items"])
            page = case_summary(
                ledger, case_id, cursor=page["next_cursor"], limit=5, max_bytes=131_072,
            )
        seen.extend(item["cursor_key"] for item in page["items"])
        assert len(seen) == len(set(seen))
        total = ledger.connection.execute(
            "SELECT COUNT(*) FROM case_events WHERE case_id=?", (case_id,)
        ).fetchone()[0]
        assert len(seen) == total
        details = case_details(ledger, case_id, limit=3, max_bytes=8192)
        assert details["summary_type"] == "case-details"
        assert details["truncated"] is True
        with pytest.raises(ValueError, match="cursor"):
            case_summary(ledger, case_id, cursor="not-a-cursor!")


def test_doctor_backup_and_export_include_cases(tmp_path: Path) -> None:
    root = _fixture_tree(tmp_path)
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        scan = scan_root(ledger, root, hash_all=True)
        case_id = create_case(ledger, _spec(tmp_path))["case_id"]
        rows = ledger.connection.execute("SELECT file_id FROM files WHERE status='active'").fetchall()
        selection = create_selection(
            ledger, file_ids=[row["file_id"] for row in rows],
            query={"type": "fixture"}, root_id=scan["root_id"],
        )
        link_case_object(ledger, case_id, link_type="root", target_id=scan["root_id"])
        link_case_object(ledger, case_id, link_type="selection", target_id=selection["selection_id"])

        report = doctor(ledger, verify_paths=False)
        assert report["ok"] is True

        export_path = tmp_path / "case-ledger.json"
        export_ledger(ledger, export_path)
        payload = json.loads(export_path.read_text(encoding="utf-8"))
        assert payload["schema_version"] == SCHEMA_VERSION
        assert len(payload["tables"]["cases"]) == 1
        assert len(payload["tables"]["case_links"]) == 2
        assert "vector_artifacts" not in payload["tables"]

        backup = backup_ledger(ledger, tmp_path / "case-backup.sqlite3")
        assert backup["integrity"] == "ok"

        # Dangling links must surface as case envelope drift.
        ledger.connection.execute("PRAGMA foreign_keys=OFF")
        ledger.connection.execute("DELETE FROM selections WHERE selection_id=?", (selection["selection_id"],))
        ledger.connection.commit()
        ledger.connection.execute("PRAGMA foreign_keys=ON")
        drifted = doctor(ledger, verify_paths=False)
        assert any(issue["kind"] == "caseEnvelopeDrift" for issue in drifted["issues"])


def test_case_cli_black_box_workflow(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = _fixture_tree(tmp_path)
    state = tmp_path / "cli-state"
    source_before = {
        path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()
    }
    spec_path = tmp_path / "case.json"
    spec_path.write_text(json.dumps(_spec(tmp_path)), encoding="utf-8")

    def run_cli(*args: str) -> dict[str, Any]:
        cli_main(["--state-dir", str(state), *args])
        return json.loads(capsys.readouterr().out)

    preview = run_cli("case-root-preview", str(root))
    assert preview["file_count"] == 12
    created = run_cli("case-create", str(spec_path))
    case_id = created["case_id"]
    assert created["proposed_roots"][0]["file_count"] == 12

    run_cli("index", str(root))
    root_id = run_cli("roots")["roots"][0]["root_id"]
    admitted = run_cli("case-link", case_id, "--type", "root", "--target", root_id)
    assert admitted["reused"] is False

    query = tmp_path / "all.json"
    query.write_text(json.dumps({
        "schema_version": 1, "root": str(root), "include": [], "exclude": [], "limit": 10,
    }), encoding="utf-8")
    selected = run_cli("query-run", str(query))
    run_cli(
        "case-link", case_id, "--type", "selection",
        "--target", selected["selection"]["selection_id"],
    )

    summary = run_cli("case-summary", case_id, "--limit", "2", "--max-bytes", "8192")
    assert summary["link_counts"] == {"root": 1, "selection": 1}
    assert summary["truncated"] is True

    resumed = run_cli("case-resume", case_id)
    assert resumed["links"]["root"] == [root_id]
    run_cli("case-resume", case_id, "--set-status", "waiting-for-review")
    assert run_cli("case-show", case_id)["status"] == "waiting-for-review"

    assert run_cli("approvals")["approvals"] == []
    assert run_cli("transactions")["transactions"] == []
    after = {
        path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()
    }
    assert after == source_before


def test_case_cli_refusal_is_structured(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _fixture_tree(tmp_path)
    state = tmp_path / "refusal-state"
    bad = tmp_path / "bad-case.json"
    bad.write_text(json.dumps({
        "schema_version": 1, "objective": "unbounded",
        "operating_mode": "autonomous-mutation",
    }), encoding="utf-8")
    completed = subprocess.run(
        [str(PFI), "--state-dir", str(state), "case-create", str(bad)],
        cwd=REPOSITORY, text=True, capture_output=True, timeout=30, check=False,
    )
    assert completed.returncode == 2
    assert "Traceback" not in completed.stderr
    payload = json.loads(completed.stderr)
    assert payload["ok"] is False
    assert "case-spec" in payload["error"]
    with Ledger(state / "ledger.sqlite3") as ledger:
        assert ledger.connection.execute("SELECT COUNT(*) FROM cases").fetchone()[0] == 0
