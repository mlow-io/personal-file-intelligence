from __future__ import annotations

import json
import sys


request = json.load(sys.stdin)
inputs = request.get("evidence_inputs", [])
text = str(request.get("text", "")) or next(
    (
        str(item.get("payload", {}).get("text", ""))
        for item in inputs if item.get("kind") == "text.extract"
    ),
    "",
)
if not text:
    raise ValueError("expected text.extract evidence")
length = float(len(text))
json.dump(
    {
        "schema_version": 1, "model": "example-evidence-embedding",
        "version": "1", "status": "completed",
        "confidence": 1.0,
        "payload": {"embedding": [length / max(length, 1), 0.0, 0.0], "normalization": "l2"},
    },
    sys.stdout,
)
