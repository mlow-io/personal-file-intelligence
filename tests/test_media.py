from __future__ import annotations

import json
from pathlib import Path

import pytest

pytest.importorskip("PIL")
from PIL import Image, ImageDraw

from pfi.db import Ledger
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
