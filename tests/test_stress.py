from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("PIL")
from PIL import Image, ImageDraw

from pfi.db import Ledger
from pfi.evidence import extract_text
from pfi.pipeline import baseline_index
from pfi.summaries import duplicate_summary


def _similar_image(path: Path, quality: int) -> None:
    image = Image.new("RGB", (240, 160), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((20, 20, 220, 140), fill="blue")
    draw.ellipse((70, 35, 190, 150), fill="yellow")
    image.save(path, quality=quality)


def test_generated_stress_corpus_is_incremental_and_bounded(tmp_path: Path) -> None:
    root = tmp_path / "corpus"
    root.mkdir()
    for index in range(250):
        content = f"document {index // 2}" if index < 50 else f"unique document {index}"
        (root / f"document-{index:04d}.txt").write_text(content, encoding="utf-8")
    _similar_image(root / "visual-original.jpg", 96)
    _similar_image(root / "visual-recompressed.jpg", 55)
    oversized = root / "oversized.txt"
    oversized.write_bytes(b"x" * 2_000_001)

    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        first = baseline_index(
            ledger, root, catalog_batch_size=37, hash_page_size=31,
            max_media_items=10, max_pairwise_comparisons=10,
            resource_profile="interactive", worker_id="stress",
        )
        assert first["run"]["state"] == "complete"
        assert ledger.connection.execute(
            "SELECT COUNT(*) FROM files WHERE status='active'"
        ).fetchone()[0] == 253
        duplicates = duplicate_summary(
            ledger, root_id=first["run"]["root_ids"][0], limit=10, max_bytes=4096
        )
        assert duplicates["group_count"] == 25
        assert duplicates["byte_count"] <= 4096
        assert duplicates["truncated"] is True
        with pytest.raises(ValueError, match="extraction ceiling"):
            extract_text(oversized)

        repeated = baseline_index(
            ledger, root, catalog_batch_size=37, hash_page_size=31,
            max_media_items=10, max_pairwise_comparisons=10,
            resource_profile="interactive", worker_id="stress",
        )
        hash_step = next(step for step in repeated["steps"] if step["name"] == "hash")
        assert hash_step["result"]["hashed_count"] == 0
        assert ledger.connection.execute(
            "SELECT COUNT(*) FROM files WHERE status='active' AND content_sha256 IS NOT NULL"
        ).fetchone()[0] == 253
