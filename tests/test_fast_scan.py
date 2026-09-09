from __future__ import annotations

import time
from pathlib import Path

import pytest

from pfi.db import Ledger
from pfi.scanner import scan_root, hash_files
from pfi.util import fast_probe_hash, sha256_file


def test_ignore_patterns_skip_subtrees(tmp_path: Path):
    root_dir = tmp_path / "project"
    root_dir.mkdir()

    # Create normal file
    (root_dir / "app.py").write_text("print('hello')", encoding="utf-8")

    # Create node_modules and .git dirs (should be skipped by default)
    nm = root_dir / "node_modules" / "express"
    nm.mkdir(parents=True)
    (nm / "index.js").write_text("module.exports = {}", encoding="utf-8")

    git = root_dir / ".git" / "objects"
    git.mkdir(parents=True)
    (git / "dummy.pack").write_bytes(b"\x00" * 50)

    # Create .pfiignore with custom ignore pattern
    (root_dir / ".pfiignore").write_text("build/\n*.tmp\n", encoding="utf-8")

    build = root_dir / "build"
    build.mkdir()
    (build / "out.bin").write_bytes(b"\x01" * 100)
    (root_dir / "scratch.tmp").write_text("temporary", encoding="utf-8")

    ledger = Ledger(tmp_path / "ledger.sqlite3")
    result = scan_root(ledger, root_dir, include_hidden=True)
    assert result["state"] == "complete"

    rows = ledger.connection.execute(
        "SELECT relative_path FROM files WHERE status='active' ORDER BY relative_path"
    ).fetchall()
    rel_paths = [r["relative_path"] for r in rows]

    assert "app.py" in rel_paths
    assert ".pfiignore" in rel_paths
    # Default ignored and .pfiignore matched paths must not be cataloged
    assert not any("node_modules" in p for p in rel_paths)
    assert not any(".git" in p for p in rel_paths)
    assert not any("build" in p for p in rel_paths)
    assert not any("scratch.tmp" in p for p in rel_paths)


def test_large_files_generate_probe_hash_rapidly(tmp_path: Path):
    root_dir = tmp_path / "large_files"
    root_dir.mkdir()

    # Create a 2MB file (greater than 128KB threshold)
    large_file = root_dir / "large.bin"
    size = 2 * 1024 * 1024
    with open(large_file, "wb") as f:
        f.seek(size - 1)
        f.write(b"\x01")

    # Fast probe hash should compute fast
    t0 = time.perf_counter()
    probe = fast_probe_hash(large_file, size)
    elapsed = time.perf_counter() - t0
    assert elapsed < 0.05  # milliseconds
    assert len(probe) == 64

    # Scan root with hash_all=True
    ledger = Ledger(tmp_path / "ledger.sqlite3")
    scan_root(ledger, root_dir, hash_all=True)

    row = ledger.connection.execute(
        "SELECT content_sha256 FROM files WHERE relative_path='large.bin'"
    ).fetchone()
    assert row["content_sha256"].startswith("probe:")
    assert row["content_sha256"] == f"probe:{probe}"


def test_colliding_probe_hashes_trigger_full_sha256_verification(tmp_path: Path):
    root_dir = tmp_path / "collision_test"
    root_dir.mkdir()

    # Create two 200KB files with identical first 64KB and last 64KB, but different middle bytes
    chunk = 64 * 1024
    middle = 72 * 1024
    head = b"H" * chunk
    tail = b"T" * chunk

    file1 = root_dir / "file1.bin"
    file1.write_bytes(head + b"A" * middle + tail)

    file2 = root_dir / "file2.bin"
    file2.write_bytes(head + b"B" * middle + tail)

    # Check that their probe hashes collide!
    probe1 = fast_probe_hash(file1)
    probe2 = fast_probe_hash(file2)
    assert probe1 == probe2  # Colliding probe hash!

    # But their real SHA-256 hashes differ!
    real1 = sha256_file(file1)
    real2 = sha256_file(file2)
    assert real1 != real2

    ledger = Ledger(tmp_path / "ledger.sqlite3")
    scan_root(ledger, root_dir, hash_all=True)

    rows = ledger.connection.execute(
        "SELECT relative_path, content_sha256 FROM files ORDER BY relative_path"
    ).fetchall()
    by_rel = {r["relative_path"]: r["content_sha256"] for r in rows}

    # Neither should have probe: prefix, both must have their true cryptographic SHA-256!
    assert by_rel["file1.bin"] == real1
    assert by_rel["file2.bin"] == real2
    assert not by_rel["file1.bin"].startswith("probe:")
    assert not by_rel["file2.bin"].startswith("probe:")
