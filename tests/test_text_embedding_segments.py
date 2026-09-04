from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest


WORKER_PATH = Path(__file__).parents[1] / "providers" / "local-models" / "text_embedding_worker.py"
SPEC = importlib.util.spec_from_file_location("text_embedding_worker", WORKER_PATH)
assert SPEC is not None and SPEC.loader is not None
WORKER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(WORKER)


def test_segment_ranges_are_contiguous_bounded_and_lossless() -> None:
    text = "alpha beta\ngamma delta\n"
    segments = WORKER._segment_text(
        text,
        max_tokens=2,
        max_segments=2,
        token_count=lambda value: len(value.split()),
    )
    assert [start for start, _, _ in segments] == [0, segments[0][1]]
    assert segments[-1][1] == len(text)
    assert "".join(text[start:end] for start, end, _ in segments) == text
    assert all(1 <= count <= 2 for _, _, count in segments)
    with pytest.raises(ValueError, match="explicit segment limit"):
        WORKER._segment_text(
            text,
            max_tokens=2,
            max_segments=1,
            token_count=lambda value: len(value.split()),
        )


def test_segment_encoding_preserves_exact_source_text_while_queries_remain_trimmed() -> None:
    assert WORKER._text({"text": "  source boundary  ", "_preserve_text": True}) == "  source boundary  "
    assert WORKER._text({"text": "  query boundary  "}) == "query boundary"
