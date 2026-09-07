#!/usr/bin/env python3
"""Offline, bounded SigLIP2 image/text embedding JSONL worker."""
from __future__ import annotations

import argparse, json, math, os, resource, sys, time
from pathlib import Path
from typing import Any


def emit(value: dict[str, Any]) -> None:
    print(json.dumps(value, separators=(",", ":")), flush=True)


def peak_rss() -> int:
    value = int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    return value if sys.platform == "darwin" else value * 1024


def image_path(request: dict[str, Any]) -> Path | None:
    for evidence in request.get("evidence_inputs", []):
        thumbnail = evidence.get("payload", {}).get("thumbnail", {})
        path = thumbnail.get("path") if evidence.get("kind") == "media.normalized-thumbnail" else None
        if isinstance(path, str) and path:
            return Path(path)
    path = request.get("absolute_path")
    return Path(path) if isinstance(path, str) and path else None


class Embedder:
    def __init__(self, args: argparse.Namespace) -> None:
        os.environ["HF_HUB_OFFLINE"] = "1"; os.environ["TRANSFORMERS_OFFLINE"] = "1"
        os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
        from huggingface_hub import snapshot_download
        import torch
        from transformers import AutoModel, AutoProcessor
        if args.device == "mps" and not torch.backends.mps.is_available():
            raise RuntimeError("MPS was requested but is unavailable")
        self.args, self.torch = args, torch
        self.snapshot = Path(snapshot_download(repo_id=args.model, revision=args.revision,
            cache_dir=args.cache_dir, local_files_only=True)).resolve()
        started = time.perf_counter()
        self.processor = AutoProcessor.from_pretrained(str(self.snapshot), local_files_only=True, trust_remote_code=False)
        self.model = AutoModel.from_pretrained(str(self.snapshot), local_files_only=True, trust_remote_code=False).to(args.device).eval()
        self.model_load_ms = (time.perf_counter() - started) * 1000
        actual_dimensions = int(getattr(self.model.config, "projection_dim", 0)) or int(
            getattr(self.model.config.text_config, "projection_size", 0)
        )
        if actual_dimensions != args.dimensions:
            raise ValueError("pinned model dimensions differ from provider declaration")

    def encode(self, requests: list[dict[str, Any]]) -> list[dict[str, Any]]:
        images, texts, modes = [], [], []
        for request in requests:
            text, path = str(request.get("text", "")).strip(), image_path(request)
            if text and path is not None: raise ValueError("request must contain exactly one image or text query")
            if text:
                if len(text) > self.args.max_text_characters: raise ValueError("text query exceeds pinned character ceiling")
                texts.append(text); modes.append("text_query")
            elif path is not None:
                if not path.is_file() or path.stat().st_size > self.args.max_image_bytes: raise ValueError("image unavailable or exceeds pinned byte ceiling")
                from PIL import Image
                with Image.open(path) as opened: images.append(opened.convert("RGB"))
                modes.append("image_retrieval")
            else: raise ValueError("SigLIP2 requires an image or text query")
        if images and texts: raise ValueError("image and text requests must not share a worker batch")
        inputs = self.processor(images=images or None, text=texts or None,
            padding="max_length" if texts else False, return_tensors="pt")
        inputs = {key: value.to(self.args.device) for key, value in inputs.items()}
        started = time.perf_counter()
        with self.torch.inference_mode():
            vectors = self.model.get_image_features(**inputs) if images else self.model.get_text_features(**inputs)
            vectors = self.torch.nn.functional.normalize(vectors, p=2, dim=1).to("cpu", dtype=self.torch.float32)
        if self.args.device == "mps": self.torch.mps.synchronize()
        elapsed = time.perf_counter() - started
        results = []
        for mode, vector in zip(modes, vectors, strict=True):
            values = [float(value) for value in vector.tolist()]
            norm = math.sqrt(math.fsum(value * value for value in values))
            if len(values) != self.args.dimensions or not math.isfinite(norm) or abs(norm - 1) > 1e-4:
                raise ValueError("embedding violates dimension/normalization contract")
            results.append({"schema_version": 1, "status": "completed", "confidence": 1.0,
                "model": self.args.model, "version": self.args.revision,
                "payload": {"embedding": values, "dtype": "float32", "normalization": "l2", "task": mode},
                "measurements": {"device": self.args.device, "offline": True, "model_load_ms": self.model_load_ms,
                    "batch_item_count": len(requests), "inference_latency_ms": elapsed * 1000,
                    "throughput_items_per_second": len(requests) / elapsed if elapsed else None,
                    "dimensions": len(values), "vector_bytes": len(values) * 4, "worker_peak_memory_bytes": peak_rss(),
                    "input_size": self.args.input_size, "image_preprocessing": "SigLIPImageProcessor:auto-rgb-resize-center-crop-normalize",
                    "text_preprocessing": "SigLIPTokenizer:auto-padding-max-length"},
                "privacy": {"scope": "local", "bytes_uploaded": 0}})
        return results


def args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    for name in ("model", "revision"): parser.add_argument(f"--{name}", required=True)
    parser.add_argument("--device", default="mps")
    for name in ("dimensions", "input-size", "max-batch-items"): parser.add_argument(f"--{name}", type=int, required=True)
    parser.add_argument("--max-image-bytes", type=int, default=16 * 1024 * 1024)
    parser.add_argument("--max-text-characters", type=int, default=4096); parser.add_argument("--cache-dir")
    value = parser.parse_args()
    if min(value.dimensions, value.input_size, value.max_batch_items, value.max_image_bytes, value.max_text_characters) < 1: parser.error("bounds must be positive")
    return value


def main() -> None:
    value = args(); started = time.perf_counter(); embedder = Embedder(value)
    emit({"schema_version": 1, "type": "ready", "model": value.model, "revision": value.revision,
        "dimensions": value.dimensions, "input_size": value.input_size, "normalization": "l2", "pooling": "model-projection",
        "image_preprocessing": "SigLIPImageProcessor:auto-rgb-resize-center-crop-normalize", "text_preprocessing": "SigLIPTokenizer:auto-padding-max-length",
        "offline": True, "runtime": "transformers", "observed_memory_bytes": peak_rss(), "model_load_ms": (time.perf_counter() - started) * 1000})
    for line in sys.stdin:
        frame = json.loads(line)
        if frame.get("type") == "shutdown": break
        batch_id = frame.get("batch_id")
        try:
            requests = frame.get("requests")
            if frame.get("type") != "batch" or not isinstance(requests, list) or not requests or len(requests) > value.max_batch_items: raise ValueError("expected a bounded batch frame")
            emit({"schema_version": 1, "type": "heartbeat", "batch_id": batch_id})
            for request, result in zip(requests, embedder.encode(requests), strict=True):
                emit({"schema_version": 1, "type": "result", "batch_id": batch_id, "request_id": request["request_id"], "result": result})
        except Exception as exc: emit({"schema_version": 1, "type": "error", "batch_id": batch_id, "error": f"{type(exc).__name__}: {exc}"})


if __name__ == "__main__": main()
