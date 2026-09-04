#!/usr/bin/env python3
"""Bounded local Tesseract/Poppler OCR provider for image and scanned-PDF evidence.

The provider creates only 0700 temporary page renders, processes one page at a
time, and returns evidence to PFI on stdout. It never modifies source files or
writes the ledger.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image


class ProviderFailure(RuntimeError):
    """A terminal local-provider refusal with no partial result."""


@dataclass(frozen=True)
class OCRLimits:
    max_pdf_pages: int
    max_pdf_page_pixels: int
    render_dpi: int
    max_ocr_characters: int
    page_timeout_seconds: int
    language: str
    page_segmentation_mode: int


def _integer(config: dict[str, Any], key: str, default: int, lower: int, upper: int) -> int:
    try:
        value = int(config.get(key, default))
    except (TypeError, ValueError) as exc:
        raise ProviderFailure(f"{key} must be an integer") from exc
    if not lower <= value <= upper:
        raise ProviderFailure(f"{key} is outside the supported local bounds")
    return value


def _limits(request: dict[str, Any]) -> OCRLimits:
    config = request.get("requirement", {}).get("config", {})
    if not isinstance(config, dict):
        raise ProviderFailure("OCR requirement config must be an object")
    language = str(config.get("language", "eng"))
    if not re.fullmatch(r"[A-Za-z0-9_+.-]{1,64}", language):
        raise ProviderFailure("OCR language is invalid")
    return OCRLimits(
        max_pdf_pages=_integer(config, "max_pdf_pages", 100, 1, 100),
        max_pdf_page_pixels=_integer(config, "max_pdf_page_pixels", 16_000_000, 1_000_000, 40_000_000),
        render_dpi=_integer(config, "render_dpi", 144, 72, 300),
        max_ocr_characters=_integer(config, "max_ocr_characters", 2_000_000, 1, 2_000_000),
        page_timeout_seconds=_integer(config, "page_timeout_seconds", 90, 1, 300),
        language=language,
        page_segmentation_mode=_integer(config, "page_segmentation_mode", 3, 0, 13),
    )


def _require_binary(name: str) -> str:
    path = shutil.which(name)
    if not path:
        raise ProviderFailure(f"required local executable is unavailable: {name}")
    return path


def _run(command: list[str], *, timeout: int) -> str:
    try:
        completed = subprocess.run(
            command, check=True, capture_output=True, text=True, timeout=timeout
        )
    except subprocess.TimeoutExpired as exc:
        raise ProviderFailure(f"local OCR command timed out after {timeout} seconds") from exc
    except subprocess.CalledProcessError as exc:
        detail = exc.stderr.strip()[-500:] if exc.stderr else "no diagnostic"
        raise ProviderFailure(f"local OCR command failed: {detail}") from exc
    return completed.stdout


def _pdf_page_count(path: Path, *, timeout: int) -> int:
    output = _run([_require_binary("pdfinfo"), str(path)], timeout=timeout)
    match = re.search(r"^Pages:\s+(\d+)\s*$", output, flags=re.MULTILINE)
    if match is None:
        raise ProviderFailure("could not determine PDF page count")
    return int(match.group(1))


def _assert_pixels(path: Path, *, limit: int) -> None:
    try:
        with Image.open(path) as image:
            width, height = image.size
    except (OSError, ValueError) as exc:
        raise ProviderFailure("local OCR input could not be decoded as an image") from exc
    if width <= 0 or height <= 0 or width * height > limit:
        raise ProviderFailure(f"rendered page exceeds the configured {limit}-pixel limit")


def _render_pdf_page(source: Path, page_index: int, directory: Path, limits: OCRLimits) -> Path:
    prefix = directory / f"page-{page_index}"
    _run(
        [
            _require_binary("pdftoppm"), "-f", str(page_index), "-l", str(page_index),
            "-singlefile", "-r", str(limits.render_dpi), "-png", str(source), str(prefix),
        ],
        timeout=limits.page_timeout_seconds,
    )
    rendered = prefix.with_suffix(".png")
    if not rendered.is_file():
        raise ProviderFailure(f"PDF page {page_index} did not render")
    _assert_pixels(rendered, limit=limits.max_pdf_page_pixels)
    return rendered


def _word_confidence(tsv: str) -> float | None:
    values: list[float] = []
    for line in tsv.splitlines()[1:]:
        fields = line.split("\t")
        if len(fields) != 12 or not fields[11].strip():
            continue
        try:
            confidence = float(fields[10])
        except ValueError:
            continue
        if confidence >= 0:
            values.append(confidence / 100.0)
    return sum(values) / len(values) if values else None


def _ocr_page(path: Path, limits: OCRLimits) -> tuple[str, float]:
    tesseract = _require_binary("tesseract")
    shared = [tesseract, str(path), "stdout", "-l", limits.language, "--psm", str(limits.page_segmentation_mode)]
    text = _run(shared, timeout=limits.page_timeout_seconds).strip()
    if not text:
        raise ProviderFailure("Tesseract did not recognize text")
    confidence = _word_confidence(_run([*shared, "tsv"], timeout=limits.page_timeout_seconds))
    return text, confidence if confidence is not None else 0.0


def _version() -> str:
    output = _run([_require_binary("tesseract"), "--version"], timeout=10)
    return output.splitlines()[0].strip() or "tesseract-system"


def _page_payload(page_index: int, start: int, text: str, confidence: float) -> dict[str, Any]:
    end = start + len(text)
    return {
        "page_index": page_index,
        "character_start": start,
        "character_end": end,
        "text": text,
        "confidence": confidence,
    }


def run(request: dict[str, Any]) -> dict[str, Any]:
    if request.get("kind") != "document.ocr":
        raise ProviderFailure("local PDF OCR only supports document.ocr")
    source = Path(str(request.get("absolute_path", ""))).resolve(strict=True)
    if not source.is_file():
        raise ProviderFailure("local OCR source must be a regular file")
    limits = _limits(request)
    is_pdf = source.suffix.lower() == ".pdf"
    text = ""
    documents: list[dict[str, Any]] = []
    pages: list[dict[str, Any]] = []
    confidences: list[float] = []

    with tempfile.TemporaryDirectory(prefix="pfi-local-pdf-ocr-") as temporary:
        directory = Path(temporary)
        page_count = _pdf_page_count(source, timeout=limits.page_timeout_seconds) if is_pdf else 1
        if not 1 <= page_count <= limits.max_pdf_pages:
            raise ProviderFailure(f"PDF has {page_count} pages above the configured OCR limit")
        for page_index in range(1, page_count + 1):
            rendered = _render_pdf_page(source, page_index, directory, limits) if is_pdf else source
            try:
                page_text, confidence = _ocr_page(rendered, limits)
            finally:
                if is_pdf:
                    rendered.unlink(missing_ok=True)
            separator = "" if not text else "\n\f\n"
            start = len(text) + len(separator)
            if start + len(page_text) > limits.max_ocr_characters:
                raise ProviderFailure(
                    f"OCR text exceeds the configured {limits.max_ocr_characters}-character limit"
                )
            text += separator + page_text
            page = _page_payload(page_index, start, page_text, confidence)
            pages.append(page)
            documents.append({
                "title": None,
                "text": page_text,
                "paragraphs": [line for line in page_text.splitlines() if line],
                "tables": [],
                "lists": [],
                "confidence": confidence,
                "page_index": page_index,
            })
            confidences.append(confidence)

    return {
        "schema_version": 1,
        "status": "completed",
        "confidence": sum(confidences) / len(confidences),
        "model": "Tesseract+Poppler",
        "version": _version(),
        "payload": {
            "text": text,
            "character_count": len(text),
            "engine": "Tesseract+Poppler" if is_pdf else "Tesseract",
            "documents": documents,
            "pages": pages,
        },
        "measurements": {
            "page_count": page_count,
            "render_dpi": limits.render_dpi if is_pdf else None,
            "max_pdf_page_pixels": limits.max_pdf_page_pixels,
        },
        "privacy": {"scope": "local", "bytes_uploaded": 0},
    }


def main() -> int:
    try:
        response = run(json.load(sys.stdin))
        json.dump(response, sys.stdout, separators=(",", ":"))
        return 0
    except Exception as error:
        print(f"local-pdf-ocr: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
