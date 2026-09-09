from __future__ import annotations

import os
import shutil
import pytest
from pathlib import Path
from unittest.mock import patch

from pfi.db import Ledger
from pfi.plans import apply_proposal, create_approval, create_proposal, preflight, _copy_verified
from pfi.scanner import scan_root
from pfi.search import create_selection
from pfi.util import apfs_clone


def test_apfs_clone_on_local_filesystem(tmp_path: Path) -> None:
    src = tmp_path / "source.txt"
    dst = tmp_path / "clone.txt"
    src.write_text("test apfs cloning contents", encoding="utf-8")

    # apfs_clone returns bool
    cloned = apfs_clone(src, dst)
    # On macOS APFS it should return True; in any case _copy_verified must succeed
    assert dst.exists() or not cloned

    dst2 = tmp_path / "copy_verified.txt"
    digest = _copy_verified(src, dst2)
    assert dst2.exists()
    assert dst2.read_text(encoding="utf-8") == "test apfs cloning contents"


def test_apfs_fallback_when_clonefile_fails(tmp_path: Path) -> None:
    src = tmp_path / "source.txt"
    dst = tmp_path / "fallback.txt"
    src.write_text("fallback content", encoding="utf-8")

    with patch("pfi.plans.apfs_clone", return_value=False):
        digest = _copy_verified(src, dst)
        assert dst.exists()
        assert dst.read_text(encoding="utf-8") == "fallback content"


def test_free_space_preflight_guard(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    large_file = root / "large.bin"
    large_file.write_bytes(b"X" * 1024)

    ledger_path = tmp_path / "ledger.sqlite3"
    with Ledger(ledger_path) as ledger:
        scan_root(ledger, root, hash_all=True)
        file_id = ledger.connection.execute("SELECT file_id FROM files").fetchone()["file_id"]

        selection = create_selection(ledger, file_ids=[file_id], query={"test": "space"}, root_id=None)
        proposal_spec = {
            "selection_id": selection["selection_id"],
            "operations": [
                {
                    "file_id": file_id,
                    "action": "copy",
                    "destination_relative_path": "Copied/large.bin",
                }
            ],
        }
        prop = create_proposal(ledger, proposal_spec)

        # Mock shutil.disk_usage to simulate low free space (e.g. 500 MB free, which is below 2GB buffer)
        fake_usage = shutil._ntuple_diskusage(10 * 1024**3, int(9.5 * 1024**3), 500 * 1024 * 1024)
        with patch("shutil.disk_usage", return_value=fake_usage):
            report = preflight(ledger, prop["proposal_id"])
            assert report["ok"] is False
            assert any(i.get("reason") == "insufficient_disk_space" for i in report["issues"])
