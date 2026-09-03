from __future__ import annotations

import json
import os
import re
import select
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from .contracts import MAX_CONTRACT_BYTES, validate_contract
from .util import canonical_json


_SECRET_RE = re.compile(
    r"(?i)\b(api[_-]?key|token|secret|authorization|password)\b\s*[:=]\s*[^\s,;]+"
)
_QUOTED_RE = re.compile(r'''("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')''')
_ABSOLUTE_PATH_RE = re.compile(r"(?<![\w:])/(?:[^\s/'\"]+/)*[^\s'\"]*")
_URL_QUERY_RE = re.compile(r"(https?://[^\s?]+)\?[^\s]+", re.IGNORECASE)
_MAX_READY_CONTRACT_BYTES = 16_384


def _redact_stderr(value: bytes, *, limit: int) -> str:
    text = value.decode("utf-8", errors="replace")
    text = _SECRET_RE.sub(r"\1=<redacted>", text)
    text = _URL_QUERY_RE.sub(r"\1?<redacted>", text)
    text = _ABSOLUTE_PATH_RE.sub("<path>", text)
    text = _QUOTED_RE.sub("<quoted>", text)
    lines = [" ".join(line.split())[:512] for line in text.splitlines() if line.strip()]
    redacted = " | ".join(lines)
    if not redacted:
        return "<redacted stderr omitted>" if value else ""
    return redacted[-limit:]


class PersistentJSONLWorker:
    """Supervise one pinned, line-framed worker for a bounded job run."""

    def __init__(
        self,
        command: list[str],
        *,
        timeout_seconds: int,
        repository_relative: bool = False,
        expected_ready: dict[str, Any] | None = None,
        stderr_tail_bytes: int = 4096,
    ) -> None:
        resolved = list(command)
        if repository_relative:
            resolved[0] = str(Path(__file__).resolve().parents[2] / resolved[0])
        self.command = resolved
        self.timeout_seconds = timeout_seconds
        if expected_ready is not None:
            if not isinstance(expected_ready, dict):
                raise ValueError("worker_ready_contract must be an object")
            if any(key in expected_ready for key in {"schema_version", "type"}):
                raise ValueError("worker_ready_contract cannot replace framing fields")
            encoded_ready = canonical_json(expected_ready).encode("utf-8")
            if len(encoded_ready) > _MAX_READY_CONTRACT_BYTES:
                raise ValueError("worker_ready_contract exceeds its byte ceiling")
        self.expected_ready = dict(expected_ready) if expected_ready is not None else None
        self.stderr_tail_bytes = max(256, min(int(stderr_tail_bytes), 65_536))
        self.process: subprocess.Popen[bytes] | None = None
        self.ready: dict[str, Any] | None = None
        self.start_count = 0
        self._stderr_tail = bytearray()
        self._stderr_lock = threading.Lock()
        self._stderr_thread: threading.Thread | None = None

    def _drain_stderr(self, stream: Any) -> None:
        try:
            while chunk := stream.read(1024):
                with self._stderr_lock:
                    self._stderr_tail.extend(chunk)
                    overflow = len(self._stderr_tail) - self.stderr_tail_bytes
                    if overflow > 0:
                        del self._stderr_tail[:overflow]
        except OSError:
            return

    def _diagnostic_stderr_tail(self) -> str:
        process = self.process
        thread = self._stderr_thread
        if process is not None and process.poll() is not None and thread is not None:
            thread.join(timeout=0.1)
        with self._stderr_lock:
            value = bytes(self._stderr_tail)
        return _redact_stderr(value, limit=self.stderr_tail_bytes)

    def _failure(self, message: str) -> str:
        tail = self._diagnostic_stderr_tail()
        return f"{message} [worker stderr tail: {tail}]" if tail else message

    def _read_frame(self, deadline: float) -> dict[str, Any]:
        assert self.process is not None and self.process.stdout is not None
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(self._failure("persistent worker timed out"))
        readable, _, _ = select.select([self.process.stdout], [], [], remaining)
        if not readable:
            raise TimeoutError(self._failure("persistent worker timed out"))
        line = self.process.stdout.readline(MAX_CONTRACT_BYTES + 1)
        if not line:
            raise ValueError(self._failure(f"persistent worker exited with code {self.process.poll()}"))
        if len(line) > MAX_CONTRACT_BYTES:
            raise ValueError(self._failure("persistent worker frame exceeds contract byte ceiling"))
        try:
            frame = json.loads(line.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(self._failure("persistent worker emitted malformed JSON")) from exc
        if not isinstance(frame, dict) or not isinstance(frame.get("type"), str):
            raise ValueError(self._failure("persistent worker emitted an invalid frame"))
        return frame

    def start(self) -> dict[str, Any]:
        if self.process is not None and self.process.poll() is None and self.ready is not None:
            return self.ready
        self.close()
        with self._stderr_lock:
            self._stderr_tail.clear()
        environment = dict(os.environ)
        if self.expected_ready is not None:
            environment["PFI_WORKER_READY_CONTRACT"] = canonical_json(self.expected_ready)
        self.process = subprocess.Popen(
            self.command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
            env=environment,
        )
        assert self.process.stderr is not None
        self._stderr_thread = threading.Thread(
            target=self._drain_stderr,
            args=(self.process.stderr,),
            name="pfi-worker-stderr",
            daemon=True,
        )
        self._stderr_thread.start()
        self.start_count += 1
        try:
            frame = self._read_frame(time.monotonic() + self.timeout_seconds)
        except BaseException:
            self.close()
            raise
        if frame.get("type") != "ready" or frame.get("schema_version") != 1:
            message = self._failure("persistent worker did not emit a v1 ready frame")
            self.close()
            raise ValueError(message)
        if self.expected_ready is not None:
            mismatches = [
                key for key, expected in self.expected_ready.items() if frame.get(key) != expected
            ]
            if mismatches:
                message = self._failure(
                    f"persistent worker ready identity mismatch: {','.join(sorted(mismatches))}"
                )
                self.close()
                raise ValueError(message)
        self.ready = frame
        return frame

    def execute(self, requests: list[dict[str, Any]], *, max_batch_items: int, max_batch_bytes: int) -> list[dict[str, Any]]:
        if not requests or len(requests) > max_batch_items:
            raise ValueError("persistent worker batch item count is outside its declared bound")
        request_ids = [request.get("request_id") for request in requests]
        if any(not isinstance(request_id, str) or not request_id for request_id in request_ids):
            raise ValueError("persistent worker requests require non-empty request_id values")
        if len(set(request_ids)) != len(request_ids):
            raise ValueError("persistent worker batch contains duplicate request_id values")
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
                raise ValueError(self._failure(f"persistent worker error: {frame.get('error', 'unknown error')}"))
            if frame["type"] != "result" or frame.get("batch_id") != batch_id:
                raise ValueError(self._failure("persistent worker emitted an unexpected frame"))
            request_id = frame.get("request_id")
            if request_id not in pending:
                raise ValueError(self._failure("persistent worker emitted a duplicate or unknown request result"))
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
        if process is None:
            return
        if process.poll() is None:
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
        thread = self._stderr_thread
        self._stderr_thread = None
        if thread is not None:
            thread.join(timeout=0.2)
