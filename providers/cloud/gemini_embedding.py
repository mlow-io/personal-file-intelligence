#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from pathlib import Path


def _usage(metadata: object) -> dict[str, int | float | None]:
    tokens = getattr(metadata, "prompt_token_count", None) or getattr(metadata, "input_token_count", None)
    return {
        "input_tokens": int(tokens) if tokens is not None else None,
        "output_tokens": 0,
        "api_cost_usd": float(tokens) * 0.20 / 1_000_000 if tokens is not None else None,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="gemini-embedding-2")
    parser.add_argument("--dimensions", type=int, default=768)
    args = parser.parse_args()
    if not os.environ.get("GEMINI_API_KEY"):
        raise RuntimeError("GEMINI_API_KEY is required; credentials are never stored in PFI")
    try:
        from google import genai
        from google.genai import types
    except ImportError as exc:
        raise RuntimeError("install PFI's optional cloud dependencies") from exc
    request = json.load(sys.stdin)
    text = str(request.get("text", "")).strip()
    for evidence in request.get("evidence_inputs", []):
        if not text and evidence.get("kind") in {"text.extract", "document.ocr"}:
            text = str(evidence.get("payload", {}).get("text", "")).strip()
    uploaded_bytes = 0
    if text:
        contents = text[:200_000]
    else:
        image_path = None
        for evidence in request.get("evidence_inputs", []):
            thumbnail = evidence.get("payload", {}).get("thumbnail", {})
            if thumbnail.get("path"):
                image_path = thumbnail["path"]
                break
        image_path = image_path or request.get("absolute_path")
        if not image_path:
            raise ValueError("Gemini embedding requires text evidence or a bounded media path")
        data = Path(image_path).read_bytes()
        uploaded_bytes = len(data)
        contents = [types.Part.from_bytes(data=data, mime_type=request.get("mime_type", "image/png"))]
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    response = client.models.embed_content(
        model=args.model, contents=contents,
        config=types.EmbedContentConfig(output_dimensionality=args.dimensions),
    )
    values = [float(value) for value in response.embeddings[0].values]
    norm = math.sqrt(sum(value * value for value in values))
    if norm:
        values = [value / norm for value in values]
    usage = _usage(getattr(response, "usage_metadata", None))
    if uploaded_bytes:
        usage["api_cost_usd"] = 0.00012
    usage["bytes_uploaded"] = uploaded_bytes or len(text.encode("utf-8"))
    json.dump(
        {
            "schema_version": 1, "status": "completed", "confidence": 1.0, "model": args.model,
            "version": "stable-observed-2026-08-25",
            "payload": {
                "embedding": values, "dtype": "float32",
                "normalization": "l2", "dimensions": args.dimensions,
            },
            "usage": usage,
            "privacy": {
                "scope": "cloud", "provider": "google-gemini-developer-api",
                "data_tier": os.environ.get("PFI_GEMINI_DATA_TIER", "unspecified"),
            },
        },
        sys.stdout,
    )


if __name__ == "__main__":
    main()
