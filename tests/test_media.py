from __future__ import annotations

import json
from pathlib import Path

import pytest

pytest.importorskip("PIL")
from PIL import Image, ImageDraw

from pfi.db import Ledger
from pfi.evidence import put_artifact
from pfi.jobs import create_evidence_job, register_policy, register_provider, run_job
from pfi.knowledge import build_near_duplicate_relationships, register_workflow
from pfi.media import process_media
from pfi.scanner import scan_root


def _pattern(path: Path, *, quality: int) -> None:
    image = Image.new("RGB", (320, 200), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((25, 20, 280, 170), fill="navy")
    draw.ellipse((75, 45, 210, 180), fill="orange")
    draw.line((0, 0, 319, 199), fill="red", width=8)
    image.save(path, quality=quality)


def _hash_fixture(ledger: Ledger, root: Path, hashes: list[tuple[str, str]]) -> dict:
    for index, _ in enumerate(hashes):
        (root / f"fixture-{index}.bin").write_bytes(f"public-fixture-{index}".encode())
    scan = scan_root(ledger, root, hash_all=True)
    rows = ledger.connection.execute("SELECT * FROM files ORDER BY relative_path").fetchall()
    for row, (phash, dhash) in zip(rows, hashes, strict=True):
        put_artifact(
            ledger, file_id=row["file_id"], kind="media.perceptual-hash", provider="fixture",
            model="fixture", version="1", confidence=1.0, payload={"phash": phash, "dhash": dhash},
        )
    ledger.connection.commit()
    return scan


def test_media_decode_refuses_pixel_budget_before_conversion(tmp_path: Path) -> None:
    path = tmp_path / "wide.png"
    Image.new("RGB", (20, 20), "white").save(path)
    with pytest.raises(ValueError, match="decode ceiling"):
        process_media(path, "media.perceptual-hash", tmp_path / "derived", None, max_pixels=399)


def test_media_fingerprints_and_near_duplicate_relationship(tmp_path: Path) -> None:
    root = tmp_path / "images"
    root.mkdir()
    _pattern(root / "original.jpg", quality=96)
    _pattern(root / "recompressed.jpg", quality=60)
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        scan = scan_root(ledger, root, hash_all=True)
        register_provider(
            ledger,
            {
                "schema_version": 1, "provider_id": "media", "adapter": "builtin-media",
                "capabilities": [
                    {"kind": "media.normalized-thumbnail"},
                    {"kind": "media.perceptual-hash"},
                ],
                "config": {"thumbnail_size": 512, "phash_bits": 64},
            },
        )
        register_policy(
            ledger,
            {
                "name": "media", "version": "1",
                "tiers": [{"provider": "media", "kinds": ["*"], "minimum_confidence": 1.0}],
            },
        )
        register_workflow(
            ledger,
            {
                "schema_version": 1, "name": "fingerprints", "version": "1",
                "requirements": [
                    {"kind": "media.normalized-thumbnail", "provider": "media"},
                    {"kind": "media.perceptual-hash", "provider": "media"},
                ],
            },
        )
        job = create_evidence_job(
            ledger, workflow="fingerprints", policy="media", root_id=scan["root_id"]
        )
        result = run_job(ledger, job["job_id"], worker_id="pytest")
        assert result["state"] == "completed"
        assert result["processed"] == 4
        hashes = [
            json.loads(row["payload_json"])
            for row in ledger.connection.execute(
                "SELECT payload_json FROM artifacts WHERE kind='media.perceptual-hash'"
            )
        ]
        assert all(len(value["phash"]) == 16 and len(value["dhash"]) == 16 for value in hashes)
        thumbnails = list((tmp_path / "state" / "derived" / "thumbnails").rglob("*.png"))
        assert len(thumbnails) == 2

        relationships = build_near_duplicate_relationships(
            ledger, scan["root_id"], phash_distance=12, dhash_distance=12
        )
        assert relationships["relationship_count"] == 1
        row = ledger.connection.execute(
            "SELECT authority, review_status, payload_json FROM relationships WHERE relation_type='near-visual-duplicate-of'"
        ).fetchone()
        assert row["authority"] == "inferred"
        assert row["review_status"] == "unreviewed"


def test_near_duplicate_bands_keep_exact_threshold_matches_without_all_pairs(tmp_path: Path) -> None:
    root = tmp_path / "public-hash-fixtures"
    root.mkdir()
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        scan = _hash_fixture(ledger, root, [
            ("0000000000000000", "0000000000000000"),
            ("8000000000000000", "8000000000000000"),
            ("ffffffffffffffff", "ffffffffffffffff"),
        ])
        result = build_near_duplicate_relationships(
            ledger, scan["root_id"], phash_distance=1, dhash_distance=1, max_pairwise_comparisons=1
        )
        # The first two values differ in a single high bit and share the other
        # pigeonhole band, so they remain candidates and pass exact checks.
        assert result["possible_comparison_count"] == 3
        assert result["candidate_pair_count"] == result["comparison_count"] == 1
        assert result["relationship_count"] == 1
        assert result["candidate_strategy"] == "phash-pigeonhole-bands-exact-dual-hamming"
        relation = ledger.connection.execute("SELECT * FROM relationships").fetchone()
        assert relation["authority"] == "inferred" and relation["review_status"] == "unreviewed"


def test_near_duplicate_bands_skip_sparse_pairs_before_the_exact_budget(tmp_path: Path) -> None:
    root = tmp_path / "public-sparse-hash-fixtures"
    root.mkdir()
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        scan = _hash_fixture(ledger, root, [
            ("0000000000000000", "0000000000000000"),
            ("1111111111111111", "1111111111111111"),
            ("2222222222222222", "2222222222222222"),
            ("3333333333333333", "3333333333333333"),
        ])
        result = build_near_duplicate_relationships(
            ledger, scan["root_id"], phash_distance=0, dhash_distance=0, max_pairwise_comparisons=0
        )
        assert result["possible_comparison_count"] == 6
        assert result["candidate_pair_count"] == result["comparison_count"] == 0
        assert result["relationship_count"] == 0
