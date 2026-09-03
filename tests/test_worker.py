from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from pfi.worker import PersistentJSONLWorker


def _worker_script(path: Path, body: str) -> Path:
    path.write_text(body.lstrip(), encoding="utf-8")
    return path


def test_ready_contract_is_opt_in_and_revalidated_after_restart(tmp_path: Path) -> None:
    worker_path = _worker_script(
        tmp_path / "ready_worker.py",
        """
import json, os, sys
contract = json.loads(os.environ.get('PFI_WORKER_READY_CONTRACT', '{}'))
print(json.dumps({'schema_version': 1, 'type': 'ready', **contract}), flush=True)
for line in sys.stdin:
    if json.loads(line).get('type') == 'shutdown':
        break
""",
    )
    expected = {
        "provider_id": "fixture.native",
        "model": "fixture-model",
        "revision": "abc123",
        "output_contract_hash": "sha256:fixture",
    }
    runtime = PersistentJSONLWorker(
        [sys.executable, str(worker_path)], timeout_seconds=2, expected_ready=expected
    )
    try:
        assert runtime.start()["provider_id"] == "fixture.native"
        assert runtime.process is not None
        runtime.process.kill()
        runtime.process.wait()
        assert runtime.start()["revision"] == "abc123"
        assert runtime.start_count == 2
    finally:
        runtime.close()

    legacy = PersistentJSONLWorker([sys.executable, str(worker_path)], timeout_seconds=2)
    try:
        assert legacy.start()["type"] == "ready"
    finally:
        legacy.close()


def test_ready_contract_mismatch_is_rejected_and_worker_is_reaped(tmp_path: Path) -> None:
    worker_path = _worker_script(
        tmp_path / "wrong_worker.py",
        """
import json, sys
print(json.dumps({'schema_version': 1, 'type': 'ready', 'revision': 'wrong'}), flush=True)
for line in sys.stdin:
    pass
""",
    )
    runtime = PersistentJSONLWorker(
        [sys.executable, str(worker_path)],
        timeout_seconds=2,
        expected_ready={"revision": "pinned"},
    )
    with pytest.raises(ValueError, match="ready identity mismatch: revision"):
        runtime.start()
    assert runtime.process is None
    assert runtime.ready is None


def test_stderr_is_drained_bounded_and_redacted_only_on_failure(tmp_path: Path) -> None:
    worker_path = _worker_script(
        tmp_path / "noisy_worker.py",
        """
import json, sys
sys.stderr.write('x' * 200000)
sys.stderr.write(' api_key=visible-secret /Users/private/input.txt "private source phrase" ')
sys.stderr.flush()
print(json.dumps({'schema_version': 1, 'type': 'ready'}), flush=True)
for line in sys.stdin:
    frame = json.loads(line)
    if frame.get('type') == 'shutdown':
        break
    print(json.dumps({'schema_version': 1, 'type': 'error',
                      'batch_id': frame['batch_id'], 'error': 'fixture failed'}), flush=True)
""",
    )
    runtime = PersistentJSONLWorker(
        [sys.executable, str(worker_path)], timeout_seconds=3, stderr_tail_bytes=512
    )
    request = {
        "schema_version": 1,
        "request_id": "request-1",
        "provider_id": "fixture",
        "kind": "fixture.kind",
        "file_id": "file-1",
        "absolute_path": str(tmp_path / "input.txt"),
    }
    try:
        with pytest.raises(ValueError) as captured:
            runtime.execute([request], max_batch_items=1, max_batch_bytes=4096)
    finally:
        runtime.close()
    message = str(captured.value)
    assert "fixture failed" in message
    assert "visible-secret" not in message
    assert "/Users/private/input.txt" not in message
    assert "private source phrase" not in message
    assert "api_key=<redacted>" in message
    assert "<path>" in message
    assert "<quoted>" in message
    assert len(message) < 800


def test_ready_contract_rejects_reserved_or_non_object_values() -> None:
    with pytest.raises(ValueError, match="must be an object"):
        PersistentJSONLWorker(["unused"], timeout_seconds=1, expected_ready=[])
    with pytest.raises(ValueError, match="cannot replace framing fields"):
        PersistentJSONLWorker(
            ["unused"], timeout_seconds=1, expected_ready={"type": "not-ready"}
        )
