#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import resource
import sys
import time
from pathlib import Path
from typing import Any, Callable


def _emit(value: dict[str, Any]) -> None:
    print(json.dumps(value, separators=(",", ":"), ensure_ascii=False), flush=True)


def _peak_rss_bytes() -> int:
    value = int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    return value if sys.platform == "darwin" else value * 1024


def _source_text(request: dict[str, Any]) -> tuple[str, str]:
    for evidence in request.get("evidence_inputs", []):
        if evidence.get("kind") in {"text.extract", "document.ocr"}:
            text = evidence.get("payload", {}).get("text")
            if isinstance(text, str) and text:
                return str(evidence["kind"]), text
    raise ValueError("text embedding requires text or text.extract/document.ocr evidence")


def _text(request: dict[str, Any]) -> str:
    try:
        _, text = _source_text(request)
    except ValueError:
        text = str(request.get("text", ""))
    # Chunk vectors are bound to exact source offsets and hashes.  Their
    # internal requests therefore preserve leading/trailing source characters;
    # ordinary document and query requests retain the established trim policy.
    if request.get("_preserve_text"):
        if text:
            return text
    else:
        text = text.strip()
        if text:
            return text
    raise ValueError("text embedding requires text or text.extract/document.ocr evidence")


def _segment_limits(request: dict[str, Any], *, model_max_tokens: int) -> tuple[int, int]:
    config = request.get("requirement", {}).get("config", {})
    segmenter = config.get("segmenter", {})
    if not isinstance(segmenter, dict):
        raise ValueError("segmenter configuration must be an object")
    max_tokens = int(segmenter.get("max_tokens", 384))
    max_segments = int(segmenter.get("max_segments_per_file", 64))
    if not 1 <= max_tokens <= model_max_tokens or not 1 <= max_segments <= 64:
        raise ValueError("segmenter limits are outside the pinned model bounds")
    return max_tokens, max_segments


def _chunk_end(text: str, start: int, candidate: int) -> int:
    """Prefer a whitespace boundary without dropping or duplicating source text."""
    if candidate >= len(text):
        return len(text)
    boundary = max(text.rfind(" ", start + 1, candidate), text.rfind("\n", start + 1, candidate))
    return boundary + 1 if boundary > start else candidate


def _segment_text(
    text: str, *, max_tokens: int, max_segments: int, token_count: Callable[[str], int],
) -> list[tuple[int, int, int]]:
    """Create deterministic contiguous source ranges that are safe for BGE input."""
    if not text:
        raise ValueError("cannot segment empty text")
    segments: list[tuple[int, int, int]] = []
    start = 0
    while start < len(text):
        low, high = start + 1, len(text)
        best = 0
        while low <= high:
            middle = (low + high) // 2
            count = token_count(text[start:middle])
            if count <= max_tokens:
                best = middle
                low = middle + 1
            else:
                high = middle - 1
        if not best:
            raise ValueError("one source character exceeds the pinned segment token limit")
        end = _chunk_end(text, start, best)
        count = token_count(text[start:end])
        while count > max_tokens and end > start + 1:
            end -= 1
            count = token_count(text[start:end])
        if count > max_tokens:
            raise ValueError("unable to make a non-truncated document segment")
        segments.append((start, end, count))
        if len(segments) > max_segments:
            raise ValueError(f"document exceeds explicit segment limit {max_segments}")
        start = end
    return segments


def _segment_source_kind(request: dict[str, Any]) -> tuple[str, str]:
    allowed = request.get("requirement", {}).get("config", {}).get("segmenter", {}).get("source_kinds", [])
    if not isinstance(allowed, list):
        raise ValueError("segment source_kinds must be a list")
    source_kind, text = _source_text(request)
    if allowed and source_kind not in {str(value) for value in allowed}:
        raise ValueError("current evidence input is not an allowed segment source")
    return source_kind, text


class Embedder:
    def __init__(self, args: argparse.Namespace) -> None:
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["TRANSFORMERS_OFFLINE"] = "1"
        os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
        from huggingface_hub import snapshot_download
        import torch

        if args.device == "mps" and not torch.backends.mps.is_available():
            raise RuntimeError("MPS was requested but is unavailable")
        self.args = args
        self.torch = torch
        self.snapshot = Path(
            snapshot_download(
                repo_id=args.model,
                revision=args.revision,
                local_files_only=True,
            )
        ).resolve()
        load_started = time.perf_counter()
        if args.backend == "sentence-transformers":
            from sentence_transformers import SentenceTransformer

            self.model = SentenceTransformer(
                str(self.snapshot),
                device=args.device,
                local_files_only=True,
                trust_remote_code=False,
            )
            self.model.max_seq_length = args.max_tokens
            self.tokenizer = self.model.tokenizer
        else:
            from transformers import AutoModel, AutoTokenizer

            self.tokenizer = AutoTokenizer.from_pretrained(
                str(self.snapshot), local_files_only=True, trust_remote_code=False
            )
            self.model = AutoModel.from_pretrained(
                str(self.snapshot), local_files_only=True, trust_remote_code=False
            ).to(args.device)
            self.model.eval()
        self.model_load_ms = (time.perf_counter() - load_started) * 1000

    def _sync(self) -> None:
        if self.args.device == "mps":
            self.torch.mps.synchronize()

    def _prepared(self, request: dict[str, Any]) -> tuple[str, str]:
        task = str(request.get("task", "search_document"))
        if task not in {"search_document", "search_query"}:
            raise ValueError(f"unsupported embedding task: {task}")
        prefix = self.args.query_prefix if task == "search_query" else self.args.document_prefix
        return prefix + _text(request)[: self.args.max_characters], task

    def _document_token_count(self, text: str) -> int:
        """Count the exact prepared document input without applying truncation."""
        original_limit = self.tokenizer.model_max_length
        try:
            self.tokenizer.model_max_length = max(original_limit, len(text) + len(self.args.document_prefix) + 2)
            encoded = self.tokenizer(
                self.args.document_prefix + text,
                padding=False,
                truncation=False,
                return_attention_mask=False,
            )
        finally:
            self.tokenizer.model_max_length = original_limit
        return len(encoded["input_ids"])

    def _encode_segments(self, requests: list[dict[str, Any]]) -> list[dict[str, Any]]:
        prepared: list[tuple[str, str, list[tuple[int, int, int]]]] = []
        flat_segments: list[tuple[int, int, str]] = []
        for request_index, request in enumerate(requests):
            source_kind, source_text = _segment_source_kind(request)
            max_tokens, max_segments = _segment_limits(request, model_max_tokens=self.args.max_tokens)
            boundaries = _segment_text(
                source_text, max_tokens=max_tokens, max_segments=max_segments,
                token_count=self._document_token_count,
            )
            prepared.append((source_kind, source_text, boundaries))
            flat_segments.extend(
                (request_index, ordinal, source_text[start:end])
                for ordinal, (start, end, _) in enumerate(boundaries)
            )

        # The persistent worker receives several document requests at once.
        # Flatten their segments before invoking the model so one-segment
        # documents still occupy the model's declared batch envelope.
        embedded: dict[tuple[int, int], dict[str, Any]] = {}
        batch_sizes: dict[int, list[int]] = {index: [] for index in range(len(requests))}
        for offset in range(0, len(flat_segments), self.args.max_batch_items):
            batch = flat_segments[offset:offset + self.args.max_batch_items]
            results = self.encode([
                {
                    "kind": "embedding.text", "task": "search_document",
                    "text": text, "evidence_inputs": [], "_preserve_text": True,
                }
                for _, _, text in batch
            ])
            for (request_index, ordinal, _), result in zip(batch, results, strict=True):
                embedded[(request_index, ordinal)] = result
                batch_sizes[request_index].append(len(batch))

        responses: list[dict[str, Any]] = []
        for request_index, (source_kind, source_text, boundaries) in enumerate(prepared):
            document_embedded = [embedded[(request_index, ordinal)] for ordinal in range(len(boundaries))]
            embedded_measurements = [
                dict(result.get("measurements", {})) for result in document_embedded
            ]
            inference_latency_ms = sum(
                float(value.get("inference_latency_ms") or 0)
                for value in embedded_measurements
            )
            input_token_count = sum(
                int(value.get("input_token_count") or 0)
                for value in embedded_measurements
            )
            segments = []
            for ordinal, ((start, end, token_count), embedded_result) in enumerate(
                zip(boundaries, document_embedded, strict=True)
            ):
                if embedded_result["measurements"]["truncated"]:
                    raise ValueError("segment encoder reported truncation")
                vector = embedded_result["payload"]["embedding"]
                segments.append(
                    {
                        "ordinal": ordinal, "source_kind": source_kind,
                        "character_start": start, "character_end": end,
                        "text_sha256": hashlib.sha256(source_text[start:end].encode("utf-8")).hexdigest(),
                        "token_count": token_count, "embedding": vector,
                        "dtype": "float32", "normalization": "l2",
                    }
                )
            responses.append(
                {
                    "schema_version": 1, "status": "completed", "confidence": 1.0,
                    "model": self.args.model, "version": self.args.revision,
                    "payload": {"segments": segments},
                    "measurements": {
                        "backend": self.args.backend, "device": self.args.device,
                        "offline": True, "model_load_ms": self.model_load_ms,
                        "segment_count": len(segments), "max_segment_tokens": max_tokens,
                        "segment_embedding_batch_count": len(batch_sizes[request_index]),
                        "max_segment_embedding_batch_items": max(batch_sizes[request_index]),
                        "inference_latency_ms": inference_latency_ms,
                        "throughput_items_per_second": (
                            len(segments) / (inference_latency_ms / 1000)
                            if inference_latency_ms else None
                        ),
                        "input_token_count": input_token_count,
                        "truncated": False, "pooling": self.args.pooling,
                        "query_prefix": self.args.query_prefix,
                        "document_prefix": self.args.document_prefix,
                        "dimensions": self.args.dimensions,
                        "vector_bytes": len(segments) * self.args.dimensions * 4,
                        "worker_peak_memory_bytes": _peak_rss_bytes(),
                    },
                    "privacy": {"scope": "local", "bytes_uploaded": 0},
                }
            )
        return responses

    def encode(self, requests: list[dict[str, Any]]) -> list[dict[str, Any]]:
        segment_requests = [
            request for request in requests
            if request.get("kind") == "embedding.text.segment"
            and str(request.get("task", "search_document")) != "search_query"
        ]
        if segment_requests:
            if len(segment_requests) != len(requests):
                raise ValueError("segment and ordinary document requests must not share one worker frame")
            return self._encode_segments(requests)
        prepared = [self._prepared(request) for request in requests]
        texts = [value[0] for value in prepared]
        # The capped token count alone cannot tell an exactly-512-token input
        # from one that was cut to 512.  Capture the prepared-input length
        # before truncation so the ledger records a truthful boundary signal.
        original_tokenizer_limit = self.tokenizer.model_max_length
        try:
            # Input has already been bounded by max_characters.  Raising this
            # tokenizer warning threshold just for the uncapped measurement
            # avoids a misleading warning for an input we will safely cap.
            self.tokenizer.model_max_length = max(
                original_tokenizer_limit, self.args.max_characters + 2
            )
            uncapped = self.tokenizer(
                texts,
                padding=False,
                truncation=False,
                return_attention_mask=False,
            )
        finally:
            self.tokenizer.model_max_length = original_tokenizer_limit
        uncapped_token_counts = [len(ids) for ids in uncapped["input_ids"]]
        tokenized = self.tokenizer(
            texts,
            padding=True,
            truncation=True,
            max_length=self.args.max_tokens,
            return_tensors="pt",
        )
        token_counts = tokenized["attention_mask"].sum(dim=1).tolist()
        started = time.perf_counter()
        with self.torch.inference_mode():
            if self.args.backend == "sentence-transformers":
                vectors = self.model.encode(
                    texts,
                    batch_size=min(len(texts), self.args.max_batch_items),
                    normalize_embeddings=True,
                    convert_to_numpy=True,
                    show_progress_bar=False,
                )
            else:
                encoded = {key: value.to(self.args.device) for key, value in tokenized.items()}
                output = self.model(**encoded).last_hidden_state
                if self.args.pooling == "cls":
                    pooled = output[:, 0]
                else:
                    mask = encoded["attention_mask"].unsqueeze(-1).to(output.dtype)
                    pooled = (output * mask).sum(dim=1) / mask.sum(dim=1).clamp(min=1)
                vectors = self.torch.nn.functional.normalize(pooled, p=2, dim=1).cpu().numpy()
        self._sync()
        elapsed = time.perf_counter() - started
        results = []
        for request, (_, task), token_count, uncapped_token_count, vector in zip(
            requests, prepared, token_counts, uncapped_token_counts, vectors, strict=True
        ):
            values = [float(value) for value in vector[: self.args.dimensions]]
            norm = math.sqrt(math.fsum(value * value for value in values))
            if not math.isfinite(norm) or norm == 0:
                raise ValueError("embedding output has an invalid norm")
            values = [value / norm for value in values]
            if len(values) != self.args.dimensions or not all(math.isfinite(value) for value in values):
                raise ValueError("embedding output violates the pinned dimension/finite contract")
            results.append(
                {
                    "schema_version": 1,
                    "status": "completed",
                    "confidence": 1.0,
                    "model": self.args.model,
                    "version": self.args.revision,
                    "payload": {
                        "embedding": values,
                        "dtype": "float32",
                        "normalization": "l2",
                        "task": task,
                    },
                    "measurements": {
                        "backend": self.args.backend,
                        "device": self.args.device,
                        "offline": True,
                        "model_load_ms": self.model_load_ms,
                        "batch_item_count": len(requests),
                        "inference_latency_ms": elapsed * 1000,
                        "throughput_items_per_second": len(requests) / elapsed if elapsed else None,
                        "input_token_count": int(token_count),
                        "max_tokens": self.args.max_tokens,
                        "truncated": int(uncapped_token_count) > self.args.max_tokens,
                        "pooling": self.args.pooling,
                        "query_prefix": self.args.query_prefix,
                        "document_prefix": self.args.document_prefix,
                        "dimensions": len(values),
                        "vector_bytes": len(values) * 4,
                        "worker_peak_memory_bytes": _peak_rss_bytes(),
                    },
                    "privacy": {"scope": "local", "bytes_uploaded": 0},
                }
            )
        return results


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--backend", choices=["transformers", "sentence-transformers"], required=True)
    parser.add_argument("--device", default="mps")
    parser.add_argument("--dimensions", type=int, required=True)
    parser.add_argument("--max-tokens", type=int, required=True)
    parser.add_argument("--max-characters", type=int, default=100_000)
    parser.add_argument("--max-batch-items", type=int, default=8)
    parser.add_argument("--pooling", choices=["cls", "mean", "model"], required=True)
    parser.add_argument("--query-prefix", default="")
    parser.add_argument("--document-prefix", default="")
    args = parser.parse_args()
    if args.dimensions < 1 or args.max_tokens < 1 or args.max_batch_items < 1:
        parser.error("dimensions, max tokens, and max batch items must be positive")
    if args.backend == "transformers" and args.pooling == "model":
        parser.error("transformers backend requires cls or mean pooling")
    if args.backend == "sentence-transformers" and args.pooling != "model":
        parser.error("sentence-transformers backend must use model pooling")
    return args


def main() -> None:
    args = _arguments()
    started = time.perf_counter()
    embedder = Embedder(args)
    _emit(
        {
            "schema_version": 1,
            "type": "ready",
            "model": args.model,
            "revision": args.revision,
            "observed_memory_bytes": _peak_rss_bytes(),
            "model_load_ms": (time.perf_counter() - started) * 1000,
        }
    )
    for line in sys.stdin:
        frame = json.loads(line)
        if frame.get("type") == "shutdown":
            break
        batch_id = frame.get("batch_id")
        try:
            requests = frame.get("requests")
            if frame.get("type") != "batch" or not isinstance(requests, list):
                raise ValueError("expected a batch frame")
            if not requests or len(requests) > args.max_batch_items:
                raise ValueError("batch item count exceeds worker limit")
            _emit({"schema_version": 1, "type": "heartbeat", "batch_id": batch_id})
            results = embedder.encode(requests)
            for request, result in zip(requests, results, strict=True):
                _emit(
                    {
                        "schema_version": 1,
                        "type": "result",
                        "batch_id": batch_id,
                        "request_id": request["request_id"],
                        "result": result,
                    }
                )
        except Exception as exc:
            _emit(
                {
                    "schema_version": 1,
                    "type": "error",
                    "batch_id": batch_id,
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )


if __name__ == "__main__":
    main()
