#!/usr/bin/env python3
from __future__ import annotations

import json
import sys


def emit(value: dict) -> None:
    print(json.dumps(value, sort_keys=True, separators=(",", ":")), flush=True)


emit({
    "schema_version": 1,
    "type": "ready",
    "worker_id": "pfi-persistent-stub",
    "observed_memory_bytes": 1048576,
})
for line in sys.stdin:
    frame = json.loads(line)
    if frame.get("type") == "shutdown":
        break
    if frame.get("type") != "batch":
        emit({"schema_version": 1, "type": "error", "error": "expected batch"})
        continue
    batch_id = frame["batch_id"]
    emit({"schema_version": 1, "type": "heartbeat", "batch_id": batch_id})
    for request in frame["requests"]:
        emit({
            "schema_version": 1,
            "type": "result",
            "batch_id": batch_id,
            "request_id": request["request_id"],
            "result": {
                "schema_version": 1,
                "status": "completed",
                "confidence": 1.0,
                "model": "persistent-stub",
                "version": "1",
                "payload": {"relative_path": request.get("relative_path"), "loaded_once": True},
            },
        })

