from __future__ import annotations

import pytest
from pathlib import Path

from pfi.db import Ledger
from pfi.scanner import register_root, resolve_canonical_root, scan_root


def test_nested_roots_prevention(tmp_path: Path) -> None:
    parent = tmp_path / "parent"
    child = parent / "child"
    child.mkdir(parents=True)
    (parent / "file1.txt").write_text("parent", encoding="utf-8")
    (child / "file2.txt").write_text("child", encoding="utf-8")

    ledger_path = tmp_path / "ledger.sqlite3"
    with Ledger(ledger_path) as ledger:
        # Register parent
        p_record = register_root(ledger, parent)
        assert p_record["path"] == str(parent.resolve())

        # Attempt to register child under parent
        with pytest.raises(ValueError, match="already covered by parent root"):
            register_root(ledger, child)

        # Re-registering exact parent is idempotent
        p_record2 = register_root(ledger, parent)
        assert p_record2["root_id"] == p_record["root_id"]


def test_parent_enclosing_child_prevention(tmp_path: Path) -> None:
    parent = tmp_path / "parent"
    child = parent / "child"
    child.mkdir(parents=True)

    ledger_path = tmp_path / "ledger.sqlite3"
    with Ledger(ledger_path) as ledger:
        # Register child first
        c_record = register_root(ledger, child)
        assert c_record["path"] == str(child.resolve())

        # Attempt to register parent enclosing child
        with pytest.raises(ValueError, match="encloses existing child root"):
            register_root(ledger, parent)


def test_allow_nested_flag(tmp_path: Path) -> None:
    parent = tmp_path / "parent"
    child = parent / "child"
    child.mkdir(parents=True)

    ledger_path = tmp_path / "ledger.sqlite3"
    with Ledger(ledger_path) as ledger:
        p_record = register_root(ledger, parent)
        # allow_nested=True bypasses parent-coverage check
        c_record = register_root(ledger, child, allow_nested=True)
        assert c_record["root_id"] != p_record["root_id"]


def test_resolve_canonical_root(tmp_path: Path) -> None:
    parent = tmp_path / "parent"
    child = parent / "child"
    other = tmp_path / "other"
    child.mkdir(parents=True)
    other.mkdir()

    f1 = parent / "file1.txt"
    f2 = child / "file2.txt"
    f3 = other / "file3.txt"
    f1.write_text("1", encoding="utf-8")
    f2.write_text("2", encoding="utf-8")
    f3.write_text("3", encoding="utf-8")

    ledger_path = tmp_path / "ledger.sqlite3"
    with Ledger(ledger_path) as ledger:
        p_record = register_root(ledger, parent)
        c_record = register_root(ledger, child, allow_nested=True)

        # Resolving f1 matches parent
        res1 = resolve_canonical_root(ledger, f1)
        assert res1 == (p_record["root_id"], "file1.txt")

        # Resolving f2 matches more specific child root
        res2 = resolve_canonical_root(ledger, f2)
        assert res2 == (c_record["root_id"], "file2.txt")

        # Resolving outside file returns None
        assert resolve_canonical_root(ledger, f3) is None


def test_catalog_integrity_guard_against_cross_root_duplication(tmp_path: Path) -> None:
    parent = tmp_path / "parent"
    child = parent / "child"
    child.mkdir(parents=True)
    f2 = child / "file2.txt"
    f2.write_text("child file", encoding="utf-8")

    ledger_path = tmp_path / "ledger.sqlite3"
    with Ledger(ledger_path) as ledger:
        register_root(ledger, parent)
        register_root(ledger, child, allow_nested=True)

        # Scan parent first
        scan_root(ledger, parent)

        # Scanning child should hit catalog integrity violation for file2.txt
        with pytest.raises(ValueError, match="Catalog integrity violation"):
            scan_root(ledger, child, allow_nested=True)
