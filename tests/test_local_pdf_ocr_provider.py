from __future__ import annotations

import importlib.util
import shutil
import sys
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFont


RUNNER_PATH = Path(__file__).parents[1] / "providers" / "local-pdf-ocr" / "run.py"
SPEC = importlib.util.spec_from_file_location("pfi_local_pdf_ocr", RUNNER_PATH)
assert SPEC is not None and SPEC.loader is not None
RUNNER = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = RUNNER
SPEC.loader.exec_module(RUNNER)


pytestmark = pytest.mark.skipif(
    not all(shutil.which(command) for command in ("pdfinfo", "pdftoppm", "tesseract")),
    reason="requires the explicitly local Poppler and Tesseract baseline",
)


def _scanned_pdf(path: Path) -> None:
    image = Image.new("RGB", (1800, 700), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", 96)
    draw.multiline_text(
        (100, 120), "Cedar Receipt 0042\nTotal 18.50 USD", fill="black", font=font, spacing=36
    )
    image.save(path, "PDF", resolution=144.0)


def test_local_tesseract_pdf_ocr_returns_page_locators_without_upload(tmp_path: Path) -> None:
    source = tmp_path / "public-receipt.pdf"
    _scanned_pdf(source)
    result = RUNNER.run({
        "kind": "document.ocr",
        "absolute_path": str(source),
        "requirement": {"config": {
            "max_pdf_pages": 1,
            "max_pdf_page_pixels": 16_000_000,
            "render_dpi": 144,
            "max_ocr_characters": 10_000,
            "page_timeout_seconds": 30,
        }},
    })

    assert result["privacy"] == {"scope": "local", "bytes_uploaded": 0}
    assert result["payload"]["engine"] == "Tesseract+Poppler"
    assert "cedar receipt 0042" in result["payload"]["text"].lower()
    assert result["payload"]["pages"] == [{
        "page_index": 1,
        "character_start": 0,
        "character_end": len(result["payload"]["text"]),
        "text": result["payload"]["text"],
        "confidence": result["confidence"],
    }]
    assert result["confidence"] >= 0.7


def test_local_tesseract_pdf_ocr_refuses_an_out_of_bounds_page_limit(tmp_path: Path) -> None:
    source = tmp_path / "public-receipt.pdf"
    _scanned_pdf(source)
    with pytest.raises(RUNNER.ProviderFailure, match="max_pdf_pages"):
        RUNNER.run({
            "kind": "document.ocr",
            "absolute_path": str(source),
            "requirement": {"config": {"max_pdf_pages": 0}},
        })


def test_local_tesseract_pdf_ocr_refuses_a_non_file_source(tmp_path: Path) -> None:
    with pytest.raises(RUNNER.ProviderFailure, match="regular file"):
        RUNNER.run({
            "kind": "document.ocr",
            "absolute_path": str(tmp_path),
            "requirement": {"config": {}},
        })
