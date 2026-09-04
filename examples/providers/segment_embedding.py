#!/usr/bin/env python3
"""Deterministic public-fixture provider for bounded document segment tests."""
from __future__ import annotations

import hashlib
import json
import sys


def _source(request: dict) -> tuple[str, str]:
    for evidence in request.get("evidence_inputs", []):
        if evidence.get("kind") in {"text.extract", "document.ocr"}:
            text = evidence.get("payload", {}).get("text")
            if isinstance(text, str) and text:
                return str(evidence["kind"]), text
    raise ValueError("segment fixture requires text.extract or document.ocr input")


def _segments(source_kind: str, text: str) -> list[dict]:
    rows = []
    offset = 0
    for line in text.splitlines(keepends=True):
        end = offset + len(line)
        value = line.strip()
        if value:
            lower = value.lower()
            vector = [1.0, 0.0] if "receipt" in lower else [0.0, 1.0]
            rows.append(
                {
                    "ordinal": len(rows), "source_kind": source_kind,
                    "character_start": offset, "character_end": end,
                    "text_sha256": hashlib.sha256(text[offset:end].encode("utf-8")).hexdigest(),
                    "token_count": 1, "embedding": vector,
                    "dtype": "float32", "normalization": "l2",
                }
            )
        offset = end
    if not rows:
        raise ValueError("segment fixture received no non-empty text")
    return rows


def main() -> None:
    request = json.loads(sys.stdin.read())
    if request.get("task") == "search_query":
        query = str(request.get("text", "")).lower()
        embedding = [1.0, 0.0] if "receipt" in query else [0.0, 1.0]
        payload = {"embedding": embedding, "dtype": "float32", "normalization": "l2"}
    else:
        source_kind, text = _source(request)
        payload = {"segments": _segments(source_kind, text)}
    print(json.dumps({
        "schema_version": 1, "status": "completed", "confidence": 1.0,
        "model": "fixture-segment-embedding", "version": "1", "payload": payload,
        "privacy": {"scope": "local", "bytes_uploaded": 0},
    }))


if __name__ == "__main__":
    main()
