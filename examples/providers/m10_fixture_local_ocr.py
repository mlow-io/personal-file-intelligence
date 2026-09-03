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
    if Path(str(request.get("absolute_path", ""))).name != "scanned-receipt.png":
        raise ValueError("fixture provider only accepts scanned-receipt.png")
    text = "Cedar Market\nReceipt 0042\nTotal $18.50"
    payload = {
        "text": text,
        "character_count": len(text),
        "engine": "fixture-local-ocr",
        "documents": [{
            "title": "Receipt 0042",
            "text": text,
            "paragraphs": ["Cedar Market", "Receipt 0042", "Total $18.50"],
            "tables": [],
            "lists": [],
            "confidence": 0.98,
        }],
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
