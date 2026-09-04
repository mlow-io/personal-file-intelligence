#!/usr/bin/env python3
"""Repository-safe local OCR fixture provider used only by M10 acceptance tests.

It deliberately has no ledger import and no filesystem write capability.  The
caller supplies a file request; this process returns the public fixture OCR
payload needed to exercise PFI's ordinary command-provider boundary.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path


def main() -> int:
    request = json.load(sys.stdin)
    if request.get("kind") != "document.ocr":
        raise ValueError("fixture provider only supports document.ocr")
    filename = Path(str(request.get("absolute_path", ""))).name
    if filename not in {"scanned-receipt.png", "scanned-receipt.pdf"}:
        raise ValueError("fixture provider only accepts the public scanned image or PDF fixture")
    text = "Cedar Market\nReceipt 0042\nTotal $18.50"
    page = {
        "page_index": 1,
        "character_start": 0,
        "character_end": len(text),
        "text": text,
        "confidence": 0.98,
    }
    document = {
        "title": "Receipt 0042",
        "text": text,
        "paragraphs": ["Cedar Market", "Receipt 0042", "Total $18.50"],
        "tables": [],
        "lists": [],
        "confidence": 0.98,
        "page_index": 1,
    }
    payload = {
        "text": text,
        "character_count": len(text),
        "engine": "fixture-local-ocr-pdf" if filename.endswith(".pdf") else "fixture-local-ocr",
        "documents": [document],
        "pages": [page],
    }
    json.dump({
        "schema_version": 1,
        "status": "completed",
        "confidence": 0.98,
        "model": "fixture-local-ocr",
        "version": "1",
        "payload": payload,
        "privacy": {"scope": "local", "bytes_uploaded": 0},
    }, sys.stdout)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        print(f"m10_fixture_local_ocr: {error}", file=sys.stderr)
        raise SystemExit(1)
