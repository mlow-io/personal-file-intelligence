from __future__ import annotations

import errno
import json
import os
import shutil
from pathlib import Path
from typing import Any

import pytest

from pfi.db import Ledger
from pfi.knowledge import build_exact_duplicate_relationships
from pfi.maintenance import doctor
from pfi.plans import (
    InvalidPackageOperationError,
    apply_proposal,
    create_approval,
    create_proposal,
    preflight,
    undo_transaction,
)
from pfi.scanner import register_root, scan_root
from pfi.search import create_selection
from pfi.specs import (
    compile_organization_spec,
    parse_query_dsl,
    run_query_spec,
)
from pfi.summaries import directory_tree_summary, format_compact_table
from pfi.util import sha256_file


def create_pilot_dataset(root: Path) -> dict[str, Any]:
    """Populates root with a realistic ~40-file mixed-format directory tree."""
    # 1. Financial Documents
    fin_dir = root / "Finance"
    (fin_dir / "Receipts").mkdir(parents=True, exist_ok=True)
    (fin_dir / "Taxes").mkdir(parents=True, exist_ok=True)
    (fin_dir / "Paystubs").mkdir(parents=True, exist_ok=True)
    (fin_dir / "Invoices").mkdir(parents=True, exist_ok=True)

    (fin_dir / "Receipts" / "receipt_2026_01.pdf").write_bytes(b"%PDF-1.4\nReceipt 01 Office Supplies\n%%EOF")
    (fin_dir / "Receipts" / "receipt_2026_02.pdf").write_bytes(b"%PDF-1.4\nReceipt 02 Cloud Services\n%%EOF")
    (fin_dir / "Taxes" / "w2_2025.pdf").write_bytes(b"%PDF-1.4\nForm W2 Wage and Tax Statement 2025\n%%EOF")
    (fin_dir / "Taxes" / "1099_misc.pdf").write_bytes(b"%PDF-1.4\nForm 1099 MISC Consulting Income\n%%EOF")
    (fin_dir / "Paystubs" / "paystub_2026_01.pdf").write_bytes(b"%PDF-1.4\nPaystub Period 2026 Jan\n%%EOF")
    (fin_dir / "Invoices" / "invoice_1001.pdf").write_bytes(b"%PDF-1.4\nInvoice 1001 Client Retainer\n%%EOF")
    (fin_dir / "Invoices" / "invoice_1002.pdf").write_bytes(b"%PDF-1.4\nInvoice 1002 Graphic Design\n%%EOF")
    (fin_dir / "summary_2025.txt").write_text("Annual Financial Summary for Fiscal Year 2025", encoding="utf-8")
    (fin_dir / "notes.txt").write_text("Tax preparation checklist and notes", encoding="utf-8")
    # Large report > 128KB to exercise two-tier fast hashing (probe:)
    (fin_dir / "large_ledger_report.pdf").write_bytes(b"%PDF-1.4\n" + b"DUMMY_REPORT_DATA_" * 8500 + b"\n%%EOF")

    # 2. Photos with XMP sidecars & Live Photos (.heic + .mov)
    photos_dir = root / "Photos" / "2026"
    photos_dir.mkdir(parents=True, exist_ok=True)
    (photos_dir / "vacation_001.CR2").write_bytes(b"RAW_CANON_DATA_001")
    (photos_dir / "vacation_001.xmp").write_text("<x:xmpmeta>color_rating=5</x:xmpmeta>", encoding="utf-8")
    (photos_dir / "vacation_002.CR2").write_bytes(b"RAW_CANON_DATA_002")
    (photos_dir / "vacation_002.xmp").write_text("<x:xmpmeta>color_rating=4</x:xmpmeta>", encoding="utf-8")
    (photos_dir / "family_portrait.jpg").write_bytes(b"JPEG_PORTRAIT_DATA_ORIGINAL")
    (photos_dir / "family_portrait.xmp").write_text("<x:xmpmeta>face_tags=family</x:xmpmeta>", encoding="utf-8")
    (photos_dir / "live_photo_01.heic").write_bytes(b"HEIC_LIVE_PHOTO_IMAGE")
    (photos_dir / "live_photo_01.mov").write_bytes(b"MOV_LIVE_PHOTO_VIDEO")
    (photos_dir / "live_photo_02.HEIC").write_bytes(b"HEIC_LIVE_PHOTO_IMAGE_2")
    (photos_dir / "live_photo_02.MOV").write_bytes(b"MOV_LIVE_PHOTO_VIDEO_2")

    # 3. Backups
    backups_dir = root / "Backups"
    backups_dir.mkdir(parents=True, exist_ok=True)
    (backups_dir / "archive_original.zip").write_bytes(b"ZIP_ORIGINAL_BACKUP_BYTES_12345")

    # 4. Downloads folder with exact duplicates (using real-world naming patterns)
    downloads_dir = root / "Downloads"
    downloads_dir.mkdir(parents=True, exist_ok=True)
    (downloads_dir / "w2_2025_copy(1).pdf").write_bytes((fin_dir / "Taxes" / "w2_2025.pdf").read_bytes())
    (downloads_dir / "receipt_2026_01 - copy.pdf").write_bytes((fin_dir / "Receipts" / "receipt_2026_01.pdf").read_bytes())
    (downloads_dir / "family_portrait_copy.jpg").write_bytes((photos_dir / "family_portrait.jpg").read_bytes())
    (downloads_dir / "archive_backup.zip").write_bytes((backups_dir / "archive_original.zip").read_bytes())

    # 5. Code & Project Files
    app_dir = root / "Projects" / "App"
    (app_dir / "src").mkdir(parents=True, exist_ok=True)
    (app_dir / "tests").mkdir(parents=True, exist_ok=True)
    (app_dir / "main.py").write_text("def main(): print('hello')\nif __name__ == '__main__': main()", encoding="utf-8")
    (app_dir / "config.yaml").write_text("version: 1\nenv: test", encoding="utf-8")
    (app_dir / "README.md").write_text("# App Project", encoding="utf-8")
    (app_dir / "requirements.txt").write_text("pytest>=8.0\n", encoding="utf-8")
    (app_dir / "src" / "engine.py").write_text("class Engine: pass\n", encoding="utf-8")
    (app_dir / "src" / "utils.py").write_text("def helper(): pass\n", encoding="utf-8")
    (app_dir / "tests" / "test_engine.py").write_text("def test(): assert True\n", encoding="utf-8")
    (app_dir / "package.json").write_text('{"name": "app", "version": "1.0.0"}', encoding="utf-8")

    # 6. General Documents
    docs_dir = root / "Documents"
    docs_dir.mkdir(parents=True, exist_ok=True)
    (docs_dir / "todo.txt").write_text("1. Tax prep\n2. Clean downloads\n", encoding="utf-8")
    (docs_dir / "meeting_notes.md").write_text("Quarterly review meeting notes", encoding="utf-8")
    (docs_dir / "contract.pdf").write_bytes(b"%PDF-1.4\nIndependent Contractor Agreement\n%%EOF")
    (docs_dir / "specs.docx").write_bytes(b"DOCX_DATA_SPECS")
    (docs_dir / "presentation.key").write_bytes(b"KEYNOTE_PRESENTATION")
    (docs_dir / "data.csv").write_text("id,name,value\n1,Alpha,10\n2,Beta,20\n", encoding="utf-8")
    (docs_dir / "schema.json").write_text('{"type": "object"}', encoding="utf-8")

    # 7. Package Bundle (.app)
    plist_dir = app_dir / "MyApp.app" / "Contents"
    plist_dir.mkdir(parents=True, exist_ok=True)
    (plist_dir / "Info.plist").write_bytes(b"<plist><dict/></plist>")

    # 8. Ignored directories and files (.git and node_modules)
    git_dir = root / ".git"
    (git_dir / "objects").mkdir(parents=True, exist_ok=True)
    (git_dir / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    (git_dir / "config").write_text("[core]\nrepositoryformatversion = 0\n", encoding="utf-8")
    (git_dir / "objects" / "dummy.blob").write_bytes(b"git blob data")

    node_dir = app_dir / "node_modules" / "dummy_pkg"
    node_dir.mkdir(parents=True, exist_ok=True)
    (node_dir / "index.js").write_text("module.exports = {};\n", encoding="utf-8")

    # 9. Adversarial edge cases (Unicode, emojis, trailing space, complex dups, zero-byte, broken symlink, deep nesting)
    adv_dir = root / "Adversarial"
    adv_dir.mkdir(parents=True, exist_ok=True)
    (adv_dir / "Résumé_2026.pdf").write_bytes(b"%PDF-1.4\nUnicode Resume Sample\n%%EOF")
    (adv_dir / "Données_financières_2025.txt").write_text("Données financières avec accents éèàç", encoding="utf-8")
    (adv_dir / "📸_vacation_emoji.jpg").write_bytes(b"JPEG_WITH_EMOJI_NAME")
    (adv_dir / "trailing_space .txt").write_text("Filename has a trailing space before extension", encoding="utf-8")
    (adv_dir / "zero_byte_sentinel.dat").write_bytes(b"")
    (adv_dir / "Report (1) copy - 2.pdf").write_bytes((fin_dir / "Invoices" / "invoice_1001.pdf").read_bytes())
    try:
        os.symlink("nonexistent_target_sentinel.txt", adv_dir / "broken_link.txt")
    except OSError:
        pass

    # Deep nesting (>15 levels)
    deep_path = adv_dir
    for level in range(1, 17):
        deep_path = deep_path / f"level_{level:02d}"
    deep_path.mkdir(parents=True, exist_ok=True)
    (deep_path / "deep_nested_sentinel.txt").write_text("Deep nested file at level 16", encoding="utf-8")

    return {
        "root": root,
        "fin_dir": fin_dir,
        "photos_dir": photos_dir,
        "downloads_dir": downloads_dir,
        "backups_dir": backups_dir,
        "app_dir": app_dir,
        "docs_dir": docs_dir,
        "adv_dir": adv_dir,
    }


def test_owner_pilot_full_acceptance_lifecycle(tmp_path: Path) -> None:
    """Executes the complete 9-step owner pilot acceptance sequence."""
    pilot_root = tmp_path / "OwnerPilotRoot"
    pilot_root.mkdir()
    fixture = create_pilot_dataset(pilot_root)

    custom_trash = tmp_path / "macOS_Trash"
    custom_trash.mkdir()

    ledger_path = tmp_path / "pilot_ledger.sqlite3"

    with Ledger(ledger_path) as ledger:
        # =====================================================================
        # STEP 1: Root Registration & Nested Path Protection (RM-1)
        # =====================================================================
        root_info = register_root(ledger, pilot_root)
        root_id = root_info["root_id"]
        assert root_info["path"] == str(pilot_root.resolve())

        # Attempting to register a nested child folder must raise ValueError
        with pytest.raises(ValueError, match="already covered by parent root"):
            register_root(ledger, pilot_root / "Finance")

        # Attempting to register an enclosing parent folder must raise ValueError
        with pytest.raises(ValueError, match="encloses existing child root"):
            register_root(ledger, pilot_root.parent)

        # Idempotent re-registration returns the existing root record
        re_root = register_root(ledger, pilot_root)
        assert re_root["root_id"] == root_id

        # =====================================================================
        # STEP 2: Two-Tier Scan & FTS Indexing (RM-5, RM-6)
        # =====================================================================
        # Scan root with hash_all=True (two-tier probe hashing for >128KB)
        scan_stats = scan_root(ledger, pilot_root, hash_all=True)
        assert scan_stats["state"] == "complete"
        assert scan_stats["discovered_count"] >= 40
        active_count = ledger.connection.execute(
            "SELECT COUNT(*) AS c FROM files WHERE root_id=? AND status='active'", (root_id,)
        ).fetchone()["c"]
        assert active_count >= 40

        # Verify ignored trees (.git and node_modules) are completely omitted
        ignored_files = ledger.connection.execute(
            """
            SELECT COUNT(*) AS c FROM files
            WHERE relative_path LIKE '%.git/%' OR relative_path LIKE '%node_modules/%'
            """
        ).fetchone()["c"]
        assert ignored_files == 0

        ignored_dirs = ledger.connection.execute(
            """
            SELECT COUNT(*) AS c FROM directories
            WHERE relative_path LIKE '%.git%' OR relative_path LIKE '%node_modules%'
            """
        ).fetchone()["c"]
        assert ignored_dirs == 0

        # Verify two-tier probe hash on large files (>128KB)
        large_row = ledger.connection.execute(
            "SELECT content_sha256, byte_size FROM files WHERE relative_path='Finance/large_ledger_report.pdf'"
        ).fetchone()
        assert large_row is not None
        assert large_row["byte_size"] > 128 * 1024
        assert str(large_row["content_sha256"]).startswith("probe:")

        # Verify directories table rollups (RM-5)
        dir_rows = ledger.connection.execute(
            "SELECT * FROM directories WHERE root_id=?", (root_id,)
        ).fetchall()
        assert len(dir_rows) >= 7

        fin_dir_row = next(d for d in dir_rows if d["relative_path"] == "Finance")
        assert fin_dir_row["cached_file_count"] >= 10
        assert fin_dir_row["cached_byte_size"] > 100_000

        # Verify FTS index has searchable text from text documents
        fts_hits = ledger.connection.execute(
            "SELECT COUNT(*) AS c FROM search_fts WHERE search_fts MATCH 'receipt'"
        ).fetchone()["c"]
        assert fts_hits > 0

        # Verify adversarial fixtures cataloged cleanly
        unicode_file = ledger.connection.execute(
            "SELECT relative_path, byte_size FROM files WHERE relative_path='Adversarial/Résumé_2026.pdf'"
        ).fetchone()
        assert unicode_file is not None

        emoji_file = ledger.connection.execute(
            "SELECT relative_path FROM files WHERE relative_path LIKE '%📸%'"
        ).fetchone()
        assert emoji_file is not None

        zero_byte = ledger.connection.execute(
            "SELECT content_sha256 FROM files WHERE relative_path='Adversarial/zero_byte_sentinel.dat'"
        ).fetchone()
        assert zero_byte is not None
        assert zero_byte["content_sha256"] == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"

        deep_file = ledger.connection.execute(
            "SELECT relative_path FROM files WHERE relative_path LIKE '%deep_nested_sentinel.txt'"
        ).fetchone()
        assert deep_file is not None
        assert "level_16" in deep_file["relative_path"]

        # =====================================================================
        # STEP 3: Progressive Semantic Zoom (Tree Summary) (RM-5)
        # =====================================================================
        tree_summary = directory_tree_summary(ledger, root_id=root_id, depth=2)
        assert tree_summary["schema_version"] == 1
        assert tree_summary["summary_type"] == "directory_tree"
        assert tree_summary["total_files"] >= 40
        rendered_tree = tree_summary["rendered"]
        assert "Finance/" in rendered_tree
        assert "Photos/" in rendered_tree
        assert "Downloads/" in rendered_tree
        assert "Projects/" in rendered_tree
        assert "Documents/" in rendered_tree

        # =====================================================================
        # STEP 4: Query Micro-DSL & Duplicate Discovery (RM-7)
        # =====================================================================
        # Index duplicate relationships
        dup_rel_stats = build_exact_duplicate_relationships(ledger, root_id)
        assert dup_rel_stats["relationship_count"] >= 4

        # Query 1: ext:pdf
        pdf_query_spec = parse_query_dsl("ext:pdf", root=str(pilot_root))
        pdf_results = run_query_spec(ledger, pdf_query_spec)
        assert pdf_results["count"] >= 9

        # Query 2: duplicate:yes
        dup_query_spec = parse_query_dsl("duplicate:yes", root=str(pilot_root))
        dup_results = run_query_spec(ledger, dup_query_spec)
        assert dup_results["count"] >= 4

        # Verify compact table formatting
        compact_table = format_compact_table(ledger, dup_results)
        assert "ID" in compact_table
        assert "PATH" in compact_table
        assert "SIZE" in compact_table
        assert "Downloads/w2_2025_copy(1).pdf" in compact_table
        assert "Downloads/receipt_2026_01 - copy.pdf" in compact_table

        # =====================================================================
        # STEP 5: Organization Compilation & Compound Co-Movement (RM-2, RM-3)
        # =====================================================================
        # We target:
        # - vacation_001.CR2 (must co-move vacation_001.xmp)
        # - live_photo_01.heic (must co-move live_photo_01.mov)
        # - Downloads/w2_2025_copy(1).pdf (action: trash)
        # - Downloads/receipt_2026_01 - copy.pdf (action: trash)
        # - Finance receipts to Finance/Organized/
        raw_photo_row = ledger.connection.execute(
            "SELECT file_id FROM files WHERE relative_path='Photos/2026/vacation_001.CR2'"
        ).fetchone()
        live_photo_row = ledger.connection.execute(
            "SELECT file_id FROM files WHERE relative_path='Photos/2026/live_photo_01.heic'"
        ).fetchone()
        dup_w2_row = ledger.connection.execute(
            "SELECT file_id FROM files WHERE relative_path='Downloads/w2_2025_copy(1).pdf'"
        ).fetchone()
        dup_receipt_row = ledger.connection.execute(
            "SELECT file_id FROM files WHERE relative_path='Downloads/receipt_2026_01 - copy.pdf'"
        ).fetchone()
        receipt1_row = ledger.connection.execute(
            "SELECT file_id FROM files WHERE relative_path='Finance/Receipts/receipt_2026_01.pdf'"
        ).fetchone()

        selected_ids = [
            raw_photo_row["file_id"],
            live_photo_row["file_id"],
            dup_w2_row["file_id"],
            dup_receipt_row["file_id"],
            receipt1_row["file_id"],
        ]
        selection = create_selection(ledger, file_ids=selected_ids, query={"test": "owner-pilot"}, root_id=root_id)

        org_spec = {
            "schema_version": 1,
            "selection_id": selection["selection_id"],
            "rules": [
                {
                    "name": "archive_raw_and_live_photos",
                    "when": [{"op": "extension_in", "values": [".cr2", ".heic"]}],
                    "action": "move",
                    "destination_folder": "Photos/Organized",
                },
                {
                    "name": "trash_duplicate_downloads",
                    "when": [{"op": "path_glob", "pattern": "Downloads/*"}],
                    "action": "trash",
                },
                {
                    "name": "archive_receipts",
                    "when": [{"op": "path_glob", "pattern": "Finance/Receipts/*"}],
                    "action": "move",
                    "destination_folder": "Finance/Organized",
                },
            ],
        }

        compiled = compile_organization_spec(ledger, org_spec, persist_proposal=True)
        ops = compiled["operations"]
        proposal = compiled["proposal"]

        # Verify co-movement expansion:
        # vacation_001.CR2 -> vacation_001.xmp must also be in operations with co_movement_parent
        xmp_op = next((op for op in ops if op["destination_relative_path"] == "Photos/Organized/vacation_001.xmp"), None)
        assert xmp_op is not None
        assert xmp_op.get("co_movement_parent") == raw_photo_row["file_id"]

        # live_photo_01.heic -> live_photo_01.mov must also be in operations with co_movement_parent
        mov_op = next((op for op in ops if op["destination_relative_path"] == "Photos/Organized/live_photo_01.mov"), None)
        assert mov_op is not None
        assert mov_op.get("co_movement_parent") == live_photo_row["file_id"]

        # Trash operations verified
        trash_ops = [op for op in ops if op["action"] == "trash"]
        assert len(trash_ops) == 2
        trash_file_ids = {op["file_id"] for op in trash_ops}
        assert dup_w2_row["file_id"] in trash_file_ids
        assert dup_receipt_row["file_id"] in trash_file_ids

        # =====================================================================
        # STEP 6: Preflight Safety Checks (RM-2, RM-4)
        # =====================================================================
        report = preflight(ledger, proposal["proposal_id"], trash_dir=custom_trash)
        assert report["ok"] is True
        assert len(report["issues"]) == 0

        # Verify package boundary invariant: direct operation on package contents is refused
        plist_row = ledger.connection.execute(
            "SELECT file_id FROM files WHERE relative_path LIKE '%MyApp.app/Contents/Info.plist'"
        ).fetchone()
        assert plist_row is not None
        plist_sel = create_selection(ledger, file_ids=[plist_row["file_id"]], query={"test": "pkg"}, root_id=root_id)
        with pytest.raises(InvalidPackageOperationError, match="Cannot operate inside package bundle"):
            create_proposal(
                ledger,
                {
                    "selection_id": plist_sel["selection_id"],
                    "operations": [
                        {
                            "file_id": plist_row["file_id"],
                            "action": "move",
                            "destination_relative_path": "Exfiltrated/Info.plist",
                        }
                    ],
                },
            )

        # =====================================================================
        # STEP 7: Capability Approval Minting
        # =====================================================================
        # Approval without 'trash' effect MUST fail
        with pytest.raises(ValueError, match="approval effects must cover"):
            create_approval(
                ledger,
                proposal["proposal_id"],
                proposal["plan_hash"],
                actor="owner-pilot",
                effects=["move", "copy"],
            )

        # Valid approval minted with both 'move' and 'trash'
        approval = create_approval(
            ledger,
            proposal["proposal_id"],
            proposal["plan_hash"],
            actor="owner-pilot",
            effects=["move", "trash"],
        )
        assert approval["state"] == "active"
        assert approval["plan_hash"] == proposal["plan_hash"]

        # Record original file content hashes for verification
        orig_w2_hash = sha256_file(pilot_root / "Downloads/w2_2025_copy(1).pdf")
        orig_receipt_hash = sha256_file(pilot_root / "Downloads/receipt_2026_01 - copy.pdf")
        orig_raw_hash = sha256_file(pilot_root / "Photos/2026/vacation_001.CR2")
        orig_xmp_hash = sha256_file(pilot_root / "Photos/2026/vacation_001.xmp")
        orig_heic_hash = sha256_file(pilot_root / "Photos/2026/live_photo_01.heic")
        orig_mov_hash = sha256_file(pilot_root / "Photos/2026/live_photo_01.mov")

        # =====================================================================
        # STEP 8: Proposal Execution (APFS Zero-Byte Clone & Trash) (RM-3, RM-4)
        # =====================================================================
        applied = apply_proposal(
            ledger,
            proposal["proposal_id"],
            approval["approval_id"],
            trash_dir=custom_trash,
            actor="owner-pilot",
        )
        assert applied["state"] == "completed"
        transaction_id = applied["transaction_id"]

        # Filesystem verification:
        # Moved files and their companion sidecars exist at destination
        assert (pilot_root / "Photos/Organized/vacation_001.CR2").exists()
        assert (pilot_root / "Photos/Organized/vacation_001.xmp").exists()
        assert (pilot_root / "Photos/Organized/live_photo_01.heic").exists()
        assert (pilot_root / "Photos/Organized/live_photo_01.mov").exists()
        assert (pilot_root / "Finance/Organized/receipt_2026_01.pdf").exists()

        # Original source files no longer at previous paths
        assert not (pilot_root / "Photos/2026/vacation_001.CR2").exists()
        assert not (pilot_root / "Photos/2026/vacation_001.xmp").exists()
        assert not (pilot_root / "Photos/2026/live_photo_01.heic").exists()
        assert not (pilot_root / "Photos/2026/live_photo_01.mov").exists()

        # Trashed files moved into custom_trash and absent from root
        assert not (pilot_root / "Downloads/w2_2025_copy(1).pdf").exists()
        assert not (pilot_root / "Downloads/receipt_2026_01 - copy.pdf").exists()
        assert (custom_trash / "w2_2025_copy(1).pdf").exists()
        assert (custom_trash / "receipt_2026_01 - copy.pdf").exists()

        # Database state:
        trashed_files_db = ledger.connection.execute(
            "SELECT status FROM files WHERE file_id IN (?, ?)",
            (dup_w2_row["file_id"], dup_receipt_row["file_id"]),
        ).fetchall()
        for tf in trashed_files_db:
            assert tf["status"] == "trashed"

        # Search FTS does not contain trashed items
        fts_trashed_count = ledger.connection.execute(
            "SELECT COUNT(*) AS c FROM search_fts WHERE file_id IN (?, ?)",
            (dup_w2_row["file_id"], dup_receipt_row["file_id"]),
        ).fetchone()["c"]
        assert fts_trashed_count == 0

        # =====================================================================
        # STEP 9: Byte-for-Byte Reversible Transaction Undo (RM-3)
        # =====================================================================
        undone = undo_transaction(
            ledger,
            transaction_id,
            approval=transaction_id,
            actor="owner-pilot",
        )
        assert undone["state"] == "undone"
        assert len(undone["errors"]) == 0

        # Filesystem verification:
        # All moved files restored to original locations
        assert (pilot_root / "Photos/2026/vacation_001.CR2").exists()
        assert (pilot_root / "Photos/2026/vacation_001.xmp").exists()
        assert (pilot_root / "Photos/2026/live_photo_01.heic").exists()
        assert (pilot_root / "Photos/2026/live_photo_01.mov").exists()
        assert (pilot_root / "Finance/Receipts/receipt_2026_01.pdf").exists()

        # Organized destination folders vacated
        assert not (pilot_root / "Photos/Organized/vacation_001.CR2").exists()
        assert not (pilot_root / "Photos/Organized/vacation_001.xmp").exists()

        # Trashed files restored back to Downloads
        assert (pilot_root / "Downloads/w2_2025_copy(1).pdf").exists()
        assert (pilot_root / "Downloads/receipt_2026_01 - copy.pdf").exists()
        assert not (custom_trash / "w2_2025_copy(1).pdf").exists()
        assert not (custom_trash / "receipt_2026_01 - copy.pdf").exists()

        # 100% Byte-for-byte SHA-256 verification
        assert sha256_file(pilot_root / "Downloads/w2_2025_copy(1).pdf") == orig_w2_hash
        assert sha256_file(pilot_root / "Downloads/receipt_2026_01 - copy.pdf") == orig_receipt_hash
        assert sha256_file(pilot_root / "Photos/2026/vacation_001.CR2") == orig_raw_hash
        assert sha256_file(pilot_root / "Photos/2026/vacation_001.xmp") == orig_xmp_hash
        assert sha256_file(pilot_root / "Photos/2026/live_photo_01.heic") == orig_heic_hash
        assert sha256_file(pilot_root / "Photos/2026/live_photo_01.mov") == orig_mov_hash

        # Database active status and FTS restored
        for fid in selected_ids:
            row = ledger.connection.execute(
                "SELECT status FROM files WHERE file_id=?", (fid,)
            ).fetchone()
            assert row["status"] == "active"

        # Maintenance doctor verifies zero issues and zero catalog drift
        diagnostics = doctor(ledger, verify_paths=True)
        assert diagnostics["ok"] is True
        assert len(diagnostics["issues"]) == 0
