#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--device", default="mps")
    args = parser.parse_args()
    request = json.load(sys.stdin)
    query_text = str(request.get("text", "")).strip()
    image_path = None
    for evidence in request.get("evidence_inputs", []):
        thumbnail = evidence.get("payload", {}).get("thumbnail", {})
        if evidence.get("kind") == "media.normalized-thumbnail" and thumbnail.get("path"):
            image_path = thumbnail["path"]
            break
    image_path = image_path or request.get("absolute_path")
    if not image_path and not query_text:
        raise ValueError("SigLIP2 visual embedding requires a thumbnail or image path")
    try:
        import torch
        from PIL import Image
        from transformers import AutoModel, AutoProcessor
    except ImportError as exc:
        raise RuntimeError("install PFI's optional ML dependencies before using this provider") from exc
    processor = AutoProcessor.from_pretrained(args.model, revision=args.revision)
    model = AutoModel.from_pretrained(args.model, revision=args.revision).to(args.device).eval()
    if query_text:
        inputs = processor(text=[query_text], padding="max_length", return_tensors="pt")
    else:
        with Image.open(Path(image_path)) as opened:
            image = opened.convert("RGB")
            inputs = processor(images=[image], return_tensors="pt")
    inputs = {key: value.to(args.device) for key, value in inputs.items()}
    with torch.inference_mode():
        vector = (
            model.get_text_features(**inputs)[0]
            if query_text else model.get_image_features(**inputs)[0]
        )
        vector = vector / vector.norm(p=2)
    values = vector.detach().to("cpu", dtype=torch.float32).tolist()
    json.dump(
        {
            "schema_version": 1, "status": "completed", "confidence": 1.0, "model": args.model,
            "version": args.revision,
            "payload": {
                "embedding": values, "dtype": "float32", "normalization": "l2",
                "task": "text_query" if query_text else "image_retrieval",
            },
            "privacy": {"scope": "local", "bytes_uploaded": 0},
        },
        sys.stdout,
    )


if __name__ == "__main__":
    main()
