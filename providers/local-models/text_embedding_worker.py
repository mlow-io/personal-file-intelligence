#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import math
import os
import resource
import sys
import time
from pathlib import Path
from typing import Any


def _emit(value: dict[str, Any]) -> None:
    print(json.dumps(value, separators=(",", ":"), ensure_ascii=False), flush=True)


def _peak_rss_bytes() -> int:
    value = int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    return value if sys.platform == "darwin" else value * 1024


def _ready_contract() -> dict[str, Any]:
    raw = os.environ.get("PFI_WORKER_READY_CONTRACT")
    if raw is None:
        return {}
    value = json.loads(raw)
    if not isinstance(value, dict) or any(key in value for key in {"schema_version", "type"}):
        raise ValueError("invalid worker ready contract")
    return value


def _text(request: dict[str, Any]) -> str:
    for evidence in request.get("evidence_inputs", []):
        if evidence.get("kind") in {"text.extract", "document.ocr"}:
            text = str(evidence.get("payload", {}).get("text", "")).strip()
            if text:
                return text
    text = str(request.get("text", "")).strip()
    if not text:
        raise ValueError("text embedding requires text or text.extract/document.ocr evidence")
    return text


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

    def encode(self, requests: list[dict[str, Any]]) -> list[dict[str, Any]]:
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
    ready = {
        "schema_version": 1,
        "type": "ready",
        "model": args.model,
        "revision": args.revision,
        "observed_memory_bytes": _peak_rss_bytes(),
        "model_load_ms": (time.perf_counter() - started) * 1000,
    }
    ready.update(_ready_contract())
    _emit(ready)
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
