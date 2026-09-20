"""Probe hashes are heuristic keys, never verified content identity.

A probe-prefixed ``content_sha256`` covers only size plus the head/tail 64 KiB
of a large file.  These tests pin the invariants that keep it out of every
verified-content consumer: duplicate grouping, exact relationships, cluster
exact-content edges, and all "SHA-256 pinned" gates.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

from pfi.clusters import _exact_edges
from pfi.db import Ledger
from pfi.eval_manifests import import_retrieval_manifest
from pfi.evidence import put_artifact, reuse_content_evidence
from pfi.knowledge import build_exact_duplicate_relationships, list_relationships
from pfi.maintenance import doctor
from pfi.scanner import exact_duplicate_groups, scan_root
from pfi.summaries import duplicate_summary
from pfi.util import sha256_file


HEAD = b"H" * (64 * 1024)
TAIL = b"T" * (64 * 1024)
MIDDLE_BYTES = 72 * 1024  # total 200 KiB, above the 128 KiB probe threshold


def _write_probe_file(path: Path, marker: bytes) -> None:
    """Write a >128 KiB file whose probe window (size+head+tail) is constant."""
    middle = (marker * (MIDDLE_BYTES // len(marker) + 1))[:MIDDLE_BYTES]
    path.write_bytes(HEAD + middle + TAIL)


def _active_hashes(ledger: Ledger) -> dict[str, tuple[str, str]]:
    rows = ledger.connection.execute(
        """
        SELECT f.file_id, f.relative_path, f.content_sha256, r.path AS root_path
        FROM files f JOIN roots r ON r.root_id=f.root_id WHERE f.status='active'
        """
    ).fetchall()
    return {
        str(Path(row["root_path"]) / row["relative_path"]): (row["file_id"], row["content_sha256"])
        for row in rows
    }


def test_cross_root_probe_collision_promotes_both_to_verified_identity(tmp_path: Path):
    root_a = tmp_path / "root_a"
    root_b = tmp_path / "root_b"
    root_a.mkdir()
    root_b.mkdir()
    file_a = root_a / "big.bin"
    file_b = root_b / "big.bin"
    _write_probe_file(file_a, b"A")
    _write_probe_file(file_b, b"B")

    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        scan_root(ledger, root_a, hash_all=True)
        scan_root(ledger, root_b, hash_all=True)

        by_path = _active_hashes(ledger)
        id_a, hash_a = by_path[str(file_a)]
        id_b, hash_b = by_path[str(file_b)]
        # (a) Neither file retains a probe hash; both were promoted.
        assert not hash_a.startswith("probe:")
        assert not hash_b.startswith("probe:")
        # (b) The verified digests differ because the middle bytes differ.
        assert hash_a == sha256_file(file_a)
        assert hash_b == sha256_file(file_b)
        assert hash_a != hash_b

        # (c) No duplicate group is reported for the probe collision.
        groups = exact_duplicate_groups(ledger)
        assert groups["group_count"] == 0
        assert not any(id_a == item["file_id"] or id_b == item["file_id"]
                       for group in groups["groups"] for item in group["items"])

        # (d) No exact-duplicate relationship is created between them.
        result = build_exact_duplicate_relationships(ledger)
        assert result["group_count"] == 0
        assert result["relationship_count"] == 0
        assert list_relationships(ledger, id_a)["relationships"] == []


def test_cross_root_identical_large_files_become_verified_exact_duplicates(tmp_path: Path):
    root_a = tmp_path / "root_a"
    root_b = tmp_path / "root_b"
    root_a.mkdir()
    root_b.mkdir()
    file_a = root_a / "same.bin"
    file_b = root_b / "same.bin"
    _write_probe_file(file_a, b"A")
    _write_probe_file(file_b, b"A")

    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        scan_root(ledger, root_a, hash_all=True)
        scan_root(ledger, root_b, hash_all=True)

        by_path = _active_hashes(ledger)
        id_a, hash_a = by_path[str(file_a)]
        id_b, hash_b = by_path[str(file_b)]
        assert not hash_a.startswith("probe:")
        assert not hash_b.startswith("probe:")
        assert hash_a == hash_b == sha256_file(file_a)
        assert re.fullmatch(r"[0-9a-f]{64}", hash_a)

        groups = exact_duplicate_groups(ledger)
        assert groups["group_count"] == 1
        group = groups["groups"][0]
        assert group["sha256"] == hash_a
        assert {item["file_id"] for item in group["items"]} == {id_a, id_b}

        relationships = build_exact_duplicate_relationships(ledger)
        assert relationships["relationship_count"] == 1


def test_lone_large_file_keeps_probe_hash_and_is_excluded_from_verified_views(tmp_path: Path):
    root = tmp_path / "lone"
    root.mkdir()
    large = root / "lone.bin"
    _write_probe_file(large, b"A")

    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        scan_root(ledger, root, hash_all=True)
        # A second unchanged scan documents the intended fast path: the probe
        # key is reused, never silently treated as a verified digest.
        scan_root(ledger, root, hash_all=True)
        lone_id, lone_hash = _active_hashes(ledger)[str(large)]
        assert lone_hash.startswith("probe:")

        assert exact_duplicate_groups(ledger)["group_count"] == 0
        summary = duplicate_summary(ledger)
        assert summary["group_count"] == 0
        assert summary["potential_redundant_bytes"] == 0
        assert build_exact_duplicate_relationships(ledger)["relationship_count"] == 0

        rows = [
            dict(row) for row in ledger.connection.execute(
                "SELECT file_id, content_sha256 FROM files WHERE status='active'"
            ).fetchall()
        ]
        edges: dict[tuple[str, str], dict[str, float]] = {}
        assert _exact_edges(rows, edges) == {}
        assert edges == {}

        report = doctor(ledger, verify_paths=False)
        assert report["probe_hashed_files"] == 1
        assert report["ok"] is True


def test_changed_large_file_content_gets_verified_identity_not_stale_probe(tmp_path: Path):
    root_a = tmp_path / "root_a"
    root_a.mkdir()
    file = root_a / "big.bin"
    _write_probe_file(file, b"A")

    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        scan_root(ledger, root_a, hash_all=True)
        file_id, original = _active_hashes(ledger)[str(file)]
        assert original.startswith("probe:")

        # Middle bytes change while size and the probe window stay identical;
        # the mtime moves with the rewrite and is bumped explicitly.
        _write_probe_file(file, b"B")
        os.utime(file, ns=(file.stat().st_atime_ns, file.stat().st_mtime_ns + 1_000_000))
        scan_root(ledger, root_a, hash_all=True)

        changed_id, changed = _active_hashes(ledger)[str(file)]
        assert changed_id == file_id
        assert not changed.startswith("probe:")
        assert changed == sha256_file(file)
        assert changed != original

        # A different-content file sharing only the probe window, in another
        # root, must never be reported as an exact duplicate of the changed file.
        root_b = tmp_path / "root_b"
        root_b.mkdir()
        other = root_b / "other.bin"
        _write_probe_file(other, b"C")
        scan_root(ledger, root_b, hash_all=True)
        _, other_hash = _active_hashes(ledger)[str(other)]
        assert other_hash != changed

        groups = exact_duplicate_groups(ledger)
        assert groups["group_count"] == 0
        assert build_exact_duplicate_relationships(ledger)["relationship_count"] == 0
        assert list_relationships(ledger, file_id)["relationships"] == []


def test_probe_hash_rejected_by_content_scoped_evidence_and_pinned_gates(tmp_path: Path):
    root = tmp_path / "gates"
    root.mkdir()
    large = root / "large.bin"
    _write_probe_file(large, b"A")

    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        scan_root(ledger, root, hash_all=True)
        file_id, probe_hash = _active_hashes(ledger)[str(large)]
        assert probe_hash.startswith("probe:")

        with pytest.raises(ValueError, match="probe hash"):
            put_artifact(
                ledger,
                file_id=file_id,
                kind="text.extract",
                provider="builtin-text",
                model="native",
                version="1",
                payload={"text": "large"},
                content_scope=True,
            )
        assert reuse_content_evidence(
            ledger, file_id=file_id, kind="embedding.text",
            provider="fixture", provider_release_id="fixture",
        ) is None

        with pytest.raises(ValueError, match="SHA-256 pinned"):
            import_retrieval_manifest(
                ledger,
                {
                    "schema_version": 1,
                    "name": "probe-candidates",
                    "version": "1",
                    "candidate_paths": ["large.bin"],
                    "queries": [{"text": "large", "relevant_paths": {"large.bin": 1}}],
                },
                root=str(root),
            )
