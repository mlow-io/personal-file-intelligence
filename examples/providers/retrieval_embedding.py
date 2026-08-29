#!/usr/bin/env python3
from __future__ import annotations

import json
import math
import sys


request = json.load(sys.stdin)
text = str(request.get("text", ""))
for evidence in request.get("evidence_inputs", []):
    if evidence.get("kind") == "text.extract":
        text = str(evidence.get("payload", {}).get("text", text))
        break
terms = text.lower()
axes = ["receipt", "tax", "clinic", "flight", "warranty", "vehicle"]
vector = [1.0 if term in terms else 0.0 for term in axes]
if not any(vector):
    vector = [1 / math.sqrt(len(axes))] * len(axes)
norm = math.sqrt(sum(value * value for value in vector))
vector = [value / norm for value in vector]
json.dump(
    {
        "schema_version": 1,
        "status": "completed",
        "confidence": 1.0,
        "model": "retrieval-fixture",
        "version": "1",
        "payload": {"embedding": vector, "dtype": "float32", "normalization": "l2"},
        "measurements": {
            "inference_latency_ms": 0.01,
            "input_token_count": len(text.split()),
            "dimensions": len(vector),
            "vector_bytes": len(vector) * 4,
        },
        "privacy": {"scope": "local", "bytes_uploaded": 0},
    },
    sys.stdout,
)
