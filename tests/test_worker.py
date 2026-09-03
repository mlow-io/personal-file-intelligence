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


def _request(request_id: str) -> dict:
    return {
        "schema_version": 1,
        "request_id": request_id,
        "provider_id": "fixture",
        "kind": "fixture.kind",
        "file_id": f"file-{request_id}",
        "absolute_path": "/private/fixture",
    }


def test_worker_rejects_duplicate_request_ids_before_starting_a_process(tmp_path: Path) -> None:
    worker_path = _worker_script(tmp_path / "should_not_start.py", "raise AssertionError('must not start')")
    runtime = PersistentJSONLWorker([sys.executable, str(worker_path)], timeout_seconds=1)
    with pytest.raises(ValueError, match="duplicate request_id"):
        runtime.execute([_request("same"), _request("same")], max_batch_items=2, max_batch_bytes=4096)
    assert runtime.process is None


def test_worker_accepts_out_of_order_results_and_preserves_request_order(tmp_path: Path) -> None:
    worker_path = _worker_script(
        tmp_path / "reordered.py",
        """
import json, sys
print(json.dumps({'schema_version': 1, 'type': 'ready'}), flush=True)
for line in sys.stdin:
    frame = json.loads(line)
    if frame.get('type') == 'shutdown': break
    print(json.dumps({'schema_version': 1, 'type': 'heartbeat', 'batch_id': frame['batch_id']}), flush=True)
    for request in reversed(frame['requests']):
        result = {'schema_version': 1, 'status': 'completed', 'confidence': 1.0,
                  'model': 'fixture', 'version': '1', 'payload': {'value': request['request_id']},
                  'privacy': {'scope': 'local', 'bytes_uploaded': 0}}
        print(json.dumps({'schema_version': 1, 'type': 'result', 'batch_id': frame['batch_id'],
                          'request_id': request['request_id'], 'result': result}), flush=True)
""",
    )
    runtime = PersistentJSONLWorker([sys.executable, str(worker_path)], timeout_seconds=2)
    try:
        results = runtime.execute([_request("first"), _request("second")], max_batch_items=2, max_batch_bytes=4096)
    finally:
        runtime.close()
    assert [result["payload"]["value"] for result in results] == ["first", "second"]


@pytest.mark.parametrize("result_id", ["unknown", "one"])
def test_worker_rejects_unknown_or_duplicate_results(tmp_path: Path, result_id: str) -> None:
    worker_path = _worker_script(
        tmp_path / f"bad-{result_id}.py",
        f"""
import json, sys
print(json.dumps({{'schema_version': 1, 'type': 'ready'}}), flush=True)
for line in sys.stdin:
    frame = json.loads(line)
    if frame.get('type') == 'shutdown': break
    result = {{'schema_version': 1, 'status': 'completed', 'confidence': 1.0,
              'model': 'fixture', 'version': '1', 'payload': {{}},
              'privacy': {{'scope': 'local', 'bytes_uploaded': 0}}}}
    for request_id in ['{result_id}', '{result_id}']:
        print(json.dumps({{'schema_version': 1, 'type': 'result', 'batch_id': frame['batch_id'],
                          'request_id': request_id, 'result': result}}), flush=True)
""",
    )
    runtime = PersistentJSONLWorker([sys.executable, str(worker_path)], timeout_seconds=2)
    requests = [_request("one"), _request("two")] if result_id == "one" else [_request("one")]
    try:
        with pytest.raises(ValueError, match="duplicate or unknown"):
            runtime.execute(requests, max_batch_items=2, max_batch_bytes=4096)
    finally:
        runtime.close()


@pytest.mark.parametrize("body, error", [
    ("sys.stdout.write('{not-json}\\n'); sys.stdout.flush()", "malformed JSON"),
    ("sys.stdout.buffer.write(b'x' * 1048577); sys.stdout.buffer.flush()", "frame exceeds"),
])
def test_worker_reaps_malformed_or_oversized_output(tmp_path: Path, body: str, error: str) -> None:
    worker_path = _worker_script(
        tmp_path / "malformed.py",
        f"""
import json, sys
print(json.dumps({{'schema_version': 1, 'type': 'ready'}}), flush=True)
for line in sys.stdin:
    if json.loads(line).get('type') == 'shutdown': break
    {body}
""",
    )
    runtime = PersistentJSONLWorker([sys.executable, str(worker_path)], timeout_seconds=2)
    try:
        with pytest.raises(ValueError, match=error):
            runtime.execute([_request("one")], max_batch_items=1, max_batch_bytes=4096)
    finally:
        runtime.close()
    assert runtime.process is None


def test_worker_timeout_and_mid_batch_exit_are_reaped(tmp_path: Path) -> None:
    timeout_path = _worker_script(
        tmp_path / "timeout.py",
        """
import json, sys, time
print(json.dumps({'schema_version': 1, 'type': 'ready'}), flush=True)
for line in sys.stdin:
    if json.loads(line).get('type') == 'shutdown': break
    time.sleep(5)
""",
    )
    timeout = PersistentJSONLWorker([sys.executable, str(timeout_path)], timeout_seconds=0.15)
    try:
        with pytest.raises(TimeoutError, match="timed out"):
            timeout.execute([_request("one")], max_batch_items=1, max_batch_bytes=4096)
    finally:
        timeout.close()
    assert timeout.process is None

    exit_path = _worker_script(
        tmp_path / "exit.py",
        """
import json, sys
print(json.dumps({'schema_version': 1, 'type': 'ready'}), flush=True)
for line in sys.stdin:
    frame = json.loads(line)
    if frame.get('type') == 'shutdown': break
    print(json.dumps({'schema_version': 1, 'type': 'heartbeat', 'batch_id': frame['batch_id']}), flush=True)
    raise SystemExit(23)
""",
    )
    exited = PersistentJSONLWorker([sys.executable, str(exit_path)], timeout_seconds=2)
    try:
        with pytest.raises(ValueError, match="exited with code 23"):
            exited.execute([_request("one")], max_batch_items=1, max_batch_bytes=4096)
    finally:
        exited.close()
    assert exited.process is None
