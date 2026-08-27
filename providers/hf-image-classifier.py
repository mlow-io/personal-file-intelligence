#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import math
import sys


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--unsafe-label", action="append", required=True)
    parser.add_argument("--safe-threshold", type=float, default=0.15)
    parser.add_argument("--unsafe-threshold", type=float, default=0.85)
    parser.add_argument("--device", default="mps")
    args = parser.parse_args()
    request = json.load(sys.stdin)
    try:
        from transformers import pipeline
    except ImportError as exc:
        raise RuntimeError("install PFI's optional ML dependencies before using this provider") from exc
    device = args.device
    classifier = pipeline(
        "image-classification", model=args.model, revision=args.revision,
        device=device, use_fast=False,
    )
    scores = classifier(request["absolute_path"], top_k=None)
    unsafe_labels = {label.casefold() for label in args.unsafe_label}
    unsafe_score = math.fsum(
        float(item["score"]) for item in scores
        if str(item["label"]).casefold() in unsafe_labels
    )
    if unsafe_score <= args.safe_threshold:
        decision = "safe"
    elif unsafe_score >= args.unsafe_threshold:
        decision = "unsafe"
    else:
        decision = "ambiguous"
    json.dump(
        {
            "schema_version": 1, "status": "completed",
            "confidence": max(unsafe_score, 1 - unsafe_score),
            "model": args.model, "version": args.revision,
            "payload": {
                "decision": decision, "unsafe_score": unsafe_score,
                "confidence": max(unsafe_score, 1 - unsafe_score),
                "scores": [{"label": str(item["label"]), "score": float(item["score"])} for item in scores],
                "thresholds": {"safe": args.safe_threshold, "unsafe": args.unsafe_threshold},
            },
            "privacy": {"scope": "local", "bytes_uploaded": 0},
        },
        sys.stdout,
    )


if __name__ == "__main__":
    main()
