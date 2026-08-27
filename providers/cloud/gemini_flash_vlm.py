#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="gemini-3.7-flash")
    parser.add_argument("--thinking-level", choices=["low", "medium", "high"], default="low")
    args = parser.parse_args()
    if not os.environ.get("GEMINI_API_KEY"):
        raise RuntimeError("GEMINI_API_KEY is required; credentials are never stored in PFI")
    try:
        from google import genai
        from google.genai import types
    except ImportError as exc:
        raise RuntimeError("install PFI's optional cloud dependencies") from exc
    request = json.load(sys.stdin)
    path = Path(request["absolute_path"])
    data = path.read_bytes()
    prompt = request.get("requirement", {}).get("config", {}).get(
        "prompt",
        "Describe and classify this file for personal search and organization. Return concise JSON with summary, labels, document_type, dates, and ambiguous_fields.",
    )
    part = types.Part.from_bytes(data=data, mime_type=request.get("mime_type", "application/octet-stream"))
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    response = client.models.generate_content(
        model=args.model,
        contents=[prompt, part],
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            thinking_config=types.ThinkingConfig(thinking_level=args.thinking_level),
        ),
    )
    payload = json.loads(response.text)
    if not isinstance(payload, dict):
        raise ValueError("Gemini VLM structured response must be an object")
    metadata = getattr(response, "usage_metadata", None)
    input_tokens = int(getattr(metadata, "prompt_token_count", 0) or 0)
    output_tokens = int(getattr(metadata, "candidates_token_count", 0) or 0)
    thinking_tokens = int(getattr(metadata, "thoughts_token_count", 0) or 0)
    json.dump(
        {
            "schema_version": 1, "status": "completed", "model": args.model,
            "version": "stable-observed-2026-08-25", "payload": payload,
            "usage": {
                "input_tokens": input_tokens, "output_tokens": output_tokens + thinking_tokens,
                "api_cost_usd": input_tokens * 0.75 / 1_000_000 + (output_tokens + thinking_tokens) * 3.75 / 1_000_000,
                "bytes_uploaded": len(data),
            },
            "privacy": {
                "scope": "cloud", "provider": "google-gemini-developer-api",
                "data_tier": os.environ.get("PFI_GEMINI_DATA_TIER", "unspecified"),
            },
        },
        sys.stdout,
    )


if __name__ == "__main__":
    main()
