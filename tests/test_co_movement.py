from __future__ import annotations

import pytest
from pathlib import Path

from pfi.db import Ledger
from pfi.plans import InvalidPackageOperationError, create_approval, create_proposal, preflight
from pfi.scanner import scan_root
from pfi.search import create_selection
from pfi.specs import compile_organization_spec, run_query_spec


def test_co_movement_sidecar_and_live_photo_expansion(tmp_path: Path) -> None:
    root = tmp_path / "root"
    photos_dir = root / "Photos"
    photos_dir.mkdir(parents=True)

    cr2 = photos_dir / "photo.cr2"
    xmp = photos_dir / "photo.xmp"
    cr2.write_text("RAW bytes", encoding="utf-8")
    xmp.write_text("XMP metadata", encoding="utf-8")

    ledger_path = tmp_path / "ledger.sqlite3"
    with Ledger(ledger_path) as ledger:
        scan_root(ledger, root, hash_all=True)

        cr2_id = ledger.connection.execute(
            "SELECT file_id FROM files WHERE relative_path='Photos/photo.cr2'"
        ).fetchone()["file_id"]

        # Select ONLY the cr2 file
        selection = create_selection(ledger, file_ids=[cr2_id], query={"test": 1}, root_id=None)

        org_spec = {
            "schema_version": 1,
            "selection_id": selection["selection_id"],
            "rules": [
                {
                    "name": "archive_raw",
                    "when": [{"op": "extension_in", "values": [".cr2"]}],
                    "action": "move",
                    "destination_folder": "Archive",
                }
            ],
        }

        compiled = compile_organization_spec(ledger, org_spec, persist_proposal=True)
        ops = compiled["operations"]
        assert len(ops) == 2

        cr2_op = next(op for op in ops if op["file_id"] == cr2_id)
        xmp_op = next(op for op in ops if op["file_id"] != cr2_id)

        assert cr2_op["destination_relative_path"] == "Archive/photo.cr2"
        assert xmp_op["destination_relative_path"] == "Archive/photo.xmp"
        assert xmp_op.get("co_movement_parent") == cr2_id

        # Preflight passes cleanly because both were expanded together
        report = preflight(ledger, compiled["proposal"]["proposal_id"])
        assert report["ok"] is True


def test_co_movement_renaming_with_naming_strategy(tmp_path: Path) -> None:
    root = tmp_path / "root"
    media_dir = root / "Media"
    media_dir.mkdir(parents=True)

    mp4 = media_dir / "video.mp4"
    srt = media_dir / "video.srt"
    mp4.write_text("video data", encoding="utf-8")
    srt.write_text("subtitles", encoding="utf-8")

    ledger_path = tmp_path / "ledger.sqlite3"
    with Ledger(ledger_path) as ledger:
        scan_root(ledger, root, hash_all=True)

        mp4_id = ledger.connection.execute(
            "SELECT file_id FROM files WHERE relative_path='Media/video.mp4'"
        ).fetchone()["file_id"]

        selection = create_selection(ledger, file_ids=[mp4_id], query={"test": 2}, root_id=None)

        org_spec = {
            "schema_version": 1,
            "selection_id": selection["selection_id"],
            "rules": [
                {
                    "name": "prefix_video",
                    "when": [{"op": "extension_in", "values": [".mp4"]}],
                    "action": "move",
                    "destination_folder": "Processed",
                    "naming": {"strategy": "prefix", "value": "2026_"},
                }
            ],
        }

        compiled = compile_organization_spec(ledger, org_spec, persist_proposal=True)
        ops = compiled["operations"]
        assert len(ops) == 2

        mp4_op = next(op for op in ops if op["file_id"] == mp4_id)
        srt_op = next(op for op in ops if op["file_id"] != mp4_id)

        assert mp4_op["destination_relative_path"] == "Processed/2026_video.mp4"
        assert srt_op["destination_relative_path"] == "Processed/2026_video.srt"


def test_package_boundary_invariants_rejected(tmp_path: Path) -> None:
    root = tmp_path / "root"
    app_dir = root / "MyApp.app" / "Contents"
    app_dir.mkdir(parents=True)

    plist = app_dir / "Info.plist"
    plist.write_text("<plist/>", encoding="utf-8")

    ledger_path = tmp_path / "ledger.sqlite3"
    with Ledger(ledger_path) as ledger:
        scan_root(ledger, root, hash_all=True)

        plist_id = ledger.connection.execute(
            "SELECT file_id FROM files WHERE relative_path='MyApp.app/Contents/Info.plist'"
        ).fetchone()["file_id"]

        selection = create_selection(ledger, file_ids=[plist_id], query={"test": 3}, root_id=None)

        proposal_spec = {
            "selection_id": selection["selection_id"],
            "operations": [
                {
                    "file_id": plist_id,
                    "action": "move",
                    "destination_relative_path": "Exfiltrated/Info.plist",
                }
            ],
        }

        with pytest.raises(InvalidPackageOperationError, match="Cannot operate inside package bundle"):
            create_proposal(ledger, proposal_spec)


def test_preflight_orphaned_companion_detection(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()

    cr2 = root / "image.cr2"
    xmp = root / "image.xmp"
    cr2.write_text("RAW", encoding="utf-8")
    xmp.write_text("XMP", encoding="utf-8")

    ledger_path = tmp_path / "ledger.sqlite3"
    with Ledger(ledger_path) as ledger:
        scan_root(ledger, root, hash_all=True)

        cr2_id = ledger.connection.execute(
            "SELECT file_id FROM files WHERE relative_path='image.cr2'"
        ).fetchone()["file_id"]
        xmp_id = ledger.connection.execute(
            "SELECT file_id FROM files WHERE relative_path='image.xmp'"
        ).fetchone()["file_id"]

        # Select both, but manually create a proposal for only cr2 (orphaning xmp)
        selection = create_selection(ledger, file_ids=[cr2_id, xmp_id], query={"test": 4}, root_id=None)

        proposal_spec = {
            "selection_id": selection["selection_id"],
            "operations": [
                {
                    "file_id": cr2_id,
                    "action": "move",
                    "destination_relative_path": "Archived/image.cr2",
                }
            ],
        }

        # create_proposal would normally expand unless already in selection; here xmp is in selection but not in operations
        prop = create_proposal(ledger, proposal_spec)

        # Preflight must fail with orphaned_companion
        report = preflight(ledger, prop["proposal_id"])
        assert report["ok"] is False
        assert any(i.get("reason") == "orphaned_companion" for i in report["issues"])

        # With allow_unpaired=True, it passes
        report_allowed = preflight(ledger, prop["proposal_id"], allow_unpaired=True)
        assert not any(i.get("reason") == "orphaned_companion" for i in report_allowed["issues"])
