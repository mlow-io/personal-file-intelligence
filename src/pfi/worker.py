from __future__ import annotations

import json
import select
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any

from .contracts import MAX_CONTRACT_BYTES, validate_contract
from .util import canonical_json


class PersistentJSONLWorker:
    """Supervise one pinned, line-framed worker for a bounded job run."""

    def __init__(self, command: list[str], *, timeout_seconds: int, repository_relative: bool = False) -> None:
        resolved = list(command)
        if repository_relative:
            resolved[0] = str(Path(__file__).resolve().parents[2] / resolved[0])
        self.command = resolved
        self.timeout_seconds = timeout_seconds
        self.process: subprocess.Popen[bytes] | None = None
        self.ready: dict[str, Any] | None = None
        self.start_count = 0

    def _read_frame(self, deadline: float) -> dict[str, Any]:
        assert self.process is not None and self.process.stdout is not None
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("persistent worker timed out")
        readable, _, _ = select.select([self.process.stdout], [], [], remaining)
        if not readable:
            raise TimeoutError("persistent worker timed out")
        line = self.process.stdout.readline(MAX_CONTRACT_BYTES + 1)
        if not line:
            raise ValueError(f"persistent worker exited with code {self.process.poll()}")
        if len(line) > MAX_CONTRACT_BYTES:
            raise ValueError("persistent worker frame exceeds contract byte ceiling")
        frame = json.loads(line.decode("utf-8"))
        if not isinstance(frame, dict) or not isinstance(frame.get("type"), str):
            raise ValueError("persistent worker emitted an invalid frame")
        return frame

    def start(self) -> dict[str, Any]:
        if self.process is not None and self.process.poll() is None and self.ready is not None:
            return self.ready
        self.close()
        self.process = subprocess.Popen(
            self.command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            bufsize=0,
        )
        self.start_count += 1
        frame = self._read_frame(time.monotonic() + self.timeout_seconds)
        if frame.get("type") != "ready" or frame.get("schema_version") != 1:
            self.close()
            raise ValueError("persistent worker did not emit a v1 ready frame")
        self.ready = frame
        return frame

    def execute(self, requests: list[dict[str, Any]], *, max_batch_items: int, max_batch_bytes: int) -> list[dict[str, Any]]:
        if not requests or len(requests) > max_batch_items:
            raise ValueError("persistent worker batch item count is outside its declared bound")
        encoded_requests = canonical_json(requests).encode("utf-8")
        if len(encoded_requests) > max_batch_bytes:
            raise ValueError("persistent worker batch exceeds its declared byte bound")
        ready = self.start()
        assert self.process is not None and self.process.stdin is not None
        batch_id = str(uuid.uuid4())
        self.process.stdin.write((canonical_json({
            "schema_version": 1, "type": "batch", "batch_id": batch_id, "requests": requests,
        }) + "\n").encode("utf-8"))
        self.process.stdin.flush()
        pending = {request["request_id"] for request in requests}
        results: dict[str, dict[str, Any]] = {}
        heartbeat_count = 0
        deadline = time.monotonic() + self.timeout_seconds
        while pending:
            frame = self._read_frame(deadline)
            if frame["type"] == "heartbeat" and frame.get("batch_id") == batch_id:
                heartbeat_count += 1
                deadline = time.monotonic() + self.timeout_seconds
                continue
            if frame["type"] == "error" and frame.get("batch_id") == batch_id:
                raise ValueError(f"persistent worker error: {frame.get('error', 'unknown error')}")
            if frame["type"] != "result" or frame.get("batch_id") != batch_id:
                raise ValueError("persistent worker emitted an unexpected frame")
            request_id = frame.get("request_id")
            if request_id not in pending:
                raise ValueError("persistent worker emitted a duplicate or unknown request result")
            result = validate_contract("provider-result", frame.get("result"))
            measurements = dict(result.get("measurements", {}))
            measurements.update({
                "persistent_worker_start_count": self.start_count,
                "persistent_worker_heartbeats": heartbeat_count,
                "worker_observed_memory_bytes": ready.get("observed_memory_bytes"),
            })
            result["measurements"] = measurements
            results[request_id] = result
            pending.remove(request_id)
        return [results[request["request_id"]] for request in requests]

    def close(self) -> None:
        process = self.process
        self.process = None
        self.ready = None
        if process is None or process.poll() is not None:
            return
        try:
            if process.stdin is not None:
                process.stdin.write(
                    (canonical_json({"schema_version": 1, "type": "shutdown"}) + "\n").encode("utf-8")
                )
                process.stdin.flush()
            process.wait(timeout=2)
        except (OSError, subprocess.SubprocessError):
            process.kill()
            process.wait()
