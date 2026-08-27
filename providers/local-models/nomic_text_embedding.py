#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--dimensions", type=int, default=768)
    parser.add_argument("--device", default="mps")
    args = parser.parse_args()
    request = json.load(sys.stdin)
    text = ""
    for evidence in request.get("evidence_inputs", []):
        if evidence.get("kind") in {"text.extract", "document.ocr"}:
            text = str(evidence.get("payload", {}).get("text", "")).strip()
            if text:
                break
    text = text or str(request.get("text", "")).strip()
    if not text:
        raise ValueError("Nomic text embedding requires text.extract/document.ocr evidence or request.text")
    try:
        from sentence_transformers import SentenceTransformer
    except ImportError as exc:
        raise RuntimeError("install PFI's optional ML dependencies before using this provider") from exc
    model = SentenceTransformer(
        args.model, revision=args.revision, trust_remote_code=True, device=args.device
    )
    task = str(request.get("task", "search_document"))
    if task not in {"search_document", "search_query"}:
        raise ValueError(f"unsupported Nomic embedding task: {task}")
    vector = model.encode(
        [f"{task}: {text[:100_000]}"], normalize_embeddings=True,
        convert_to_numpy=True, show_progress_bar=False,
    )[0]
    if args.dimensions > len(vector) or args.dimensions <= 0:
        raise ValueError(f"invalid Matryoshka dimensions {args.dimensions} for output {len(vector)}")
    vector = vector[: args.dimensions]
    norm = float((vector * vector).sum() ** 0.5)
    if norm:
        vector = vector / norm
    json.dump(
        {
            "schema_version": 1, "status": "completed", "confidence": 1.0, "model": args.model,
            "version": args.revision,
            "payload": {
                "embedding": [float(value) for value in vector], "dtype": "float32",
                "normalization": "l2", "task": task,
            },
            "privacy": {"scope": "local", "bytes_uploaded": 0},
        },
        sys.stdout,
    )


if __name__ == "__main__":
    main()
