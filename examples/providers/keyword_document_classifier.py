from __future__ import annotations

import json
import sys
from pathlib import Path


request = json.load(sys.stdin)
path = Path(request["absolute_path"])
text = path.read_text(encoding="utf-8", errors="replace")[:200_000].lower()

if "receipt" in text:
    label, confidence = "receipt", 0.9
elif "invoice" in text:
    label, confidence = "invoice", 0.85
else:
    label, confidence = "unknown", 0.4

json.dump(
    {
        "schema_version": 1,
        "model": "example-keyword-document-classifier",
        "version": "1",
        "status": "completed",
        "confidence": confidence,
        "payload": {"label": label, "labels": ["finance"] if label != "unknown" else []},
    },
    sys.stdout,
)
