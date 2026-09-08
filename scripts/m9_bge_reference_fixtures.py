#!/usr/bin/env python3
"""Generate or verify the offline BGE Phase-3 reference contract.

The fixture deliberately contains no private files or evaluation content.  It
pins the exact cached BGE snapshot assets, tokenizer behavior, input tensors,
and CPU reference-vector fingerprints that a native provider must match before
it can be considered for the M9 runtime gate.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import math
import os
import platform
import struct
import sys
from pathlib import Path
from typing import Any


REPOSITORY = Path(__file__).resolve().parents[1]
FIXTURE_PATH = REPOSITORY / "tests/fixtures/m9/bge_small_en_v1_5_reference.v1.json"
MODEL_ID = "BAAI/bge-small-en-v1.5"
REVISION = "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"
DIMENSIONS = 384
MAX_TOKENS = 512
MAX_CHARACTERS = 100_000
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "
REFERENCE_RUNNER = REPOSITORY / "providers/local-models/text_embedding_worker.py"
REFERENCE_RUNNER_SHA256 = "365f4df5e5e43019c356e685299b2bd62c0cd993c4aeed1d04d07759ce3453bc"
REFERENCE_RUNTIME = {
    "python": "3.13.2",
    "machine": "arm64",
    "torch": "2.7.1",
    "transformers": "4.56.0",
    "tokenizers": "0.22.0",
    "numpy": "1.26.3",
}

# The lock covers every file required to load and tokenize the selected cached
# release.  Hashes are of resolved blob contents, never symlink metadata.
LOCKED_ASSET_SHA256 = {
    "config.json": "094f8e891b932f2000c92cfc663bac4c62069f5d8af5b5278c4306aef3084750",
    "model.safetensors": "3c9f31665447c8911517620762200d2245a2518d6e7208acc78cd9db317e21ad",
    "special_tokens_map.json": "b6d346be366a7d1d48332dbc9fdf3bf8960b5d879522b7799ddba59e76237ee3",
    "tokenizer.json": "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66",
    "tokenizer_config.json": "9261e7d79b44c8195c1cada2b453e55b00aeb81e907a6664974b4d7776172ab3",
    "vocab.txt": "07eced375cec144d27c900241f3e339478dec958f92fddbc551f295c992038a3",
}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _snapshot() -> Path:
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    from huggingface_hub import snapshot_download

    return Path(
        snapshot_download(repo_id=MODEL_ID, revision=REVISION, local_files_only=True)
    ).resolve()


def verify_snapshot_assets(snapshot: Path) -> dict[str, str]:
    observed: dict[str, str] = {}
    for name, expected in LOCKED_ASSET_SHA256.items():
        path = snapshot / name
        if not path.is_file():
            raise RuntimeError(f"pinned BGE asset is missing: {name}")
        actual = _sha256(path)
        if actual != expected:
            raise RuntimeError(f"pinned BGE asset hash mismatch: {name}")
        observed[name] = actual
    return observed


def _source(case: dict[str, Any]) -> str:
    source = case["source"]
    if source["kind"] == "literal":
        return str(source["text"])
    if source["kind"] == "repeat":
        return " ".join([str(source["token"])] * int(source["count"]))
    raise ValueError(f"unsupported source kind: {source['kind']}")


def _prepared(case: dict[str, Any]) -> tuple[str, str, int, bool]:
    stripped = _source(case).strip()
    if not stripped:
        raise ValueError("reference fixture case must refuse empty or whitespace text")
    task = case["task"]
    if task not in {"search_document", "search_query"}:
        raise ValueError(f"unsupported fixture task: {task}")
    prefix = QUERY_PREFIX if task == "search_query" else ""
    return prefix + stripped[:MAX_CHARACTERS], task, len(stripped), len(stripped) > MAX_CHARACTERS


def _tensor_values(encoded: Any, name: str) -> list[int]:
    value = encoded.get(name)
    if value is None:
        raise RuntimeError(f"BGE tokenizer did not return {name}")
    return [int(item) for item in value[0].tolist()]


def _uncapped_tokenize(tokenizer: Any, text: str) -> Any:
    original_limit = tokenizer.model_max_length
    try:
        tokenizer.model_max_length = max(original_limit, MAX_CHARACTERS + 2)
        return tokenizer(text, truncation=False, return_tensors="pt")
    finally:
        tokenizer.model_max_length = original_limit


def _vector_fingerprint(values: list[float]) -> str:
    if len(values) != DIMENSIONS or not all(math.isfinite(value) for value in values):
        raise RuntimeError("BGE reference output violates the finite 384d contract")
    return hashlib.sha256(struct.pack(f"<{DIMENSIONS}f", *values)).hexdigest()


def _vector_base64(values: list[float]) -> str:
    return base64.b64encode(struct.pack(f"<{DIMENSIONS}f", *values)).decode("ascii")


def _reference_case(tokenizer: Any, model: Any, torch: Any, case: dict[str, Any]) -> dict[str, Any]:
    if case.get("refused"):
        # Preserve the tokenizer's [CLS]/[SEP] boundary for parity diagnostics
        # while explicitly proving that the provider must reject this input
        # before embedding it.
        raw = _source(case)
        uncapped = _uncapped_tokenize(tokenizer, raw)
        capped = tokenizer(raw, truncation=True, max_length=MAX_TOKENS, return_tensors="pt")
        return {
            "name": case["name"],
            "task": case["task"],
            "refused": True,
            "source_character_count": len(raw),
            "trimmed_character_count": len(raw.strip()),
            "input_ids": _tensor_values(capped, "input_ids"),
            "attention_mask": _tensor_values(capped, "attention_mask"),
            "token_type_ids": _tensor_values(capped, "token_type_ids"),
            "uncapped_token_count": len(_tensor_values(uncapped, "input_ids")),
            "input_token_count": len(_tensor_values(capped, "input_ids")),
            "truncated": False,
        }
    text, task, source_character_count, character_truncated = _prepared(case)
    uncapped = _uncapped_tokenize(tokenizer, text)
    capped = tokenizer(text, truncation=True, max_length=MAX_TOKENS, return_tensors="pt")
    uncapped_count = len(_tensor_values(uncapped, "input_ids"))
    input_ids = _tensor_values(capped, "input_ids")
    attention_mask = _tensor_values(capped, "attention_mask")
    token_type_ids = _tensor_values(capped, "token_type_ids")
    with torch.inference_mode():
        output = model(**capped).last_hidden_state[:, 0]
        vector = torch.nn.functional.normalize(output, p=2, dim=1)[0].to("cpu").tolist()
    values = [float(value) for value in vector]
    norm = math.sqrt(math.fsum(value * value for value in values))
    return {
        "name": case["name"],
        "task": task,
        "prepared_text_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "source_character_count": source_character_count,
        "prepared_character_count": len(text),
        "character_truncated": character_truncated,
        "input_ids": input_ids,
        "attention_mask": attention_mask,
        "token_type_ids": token_type_ids,
        "uncapped_token_count": uncapped_count,
        "input_token_count": len(input_ids),
        "truncated": uncapped_count > MAX_TOKENS,
        "dimensions": len(values),
        "normalization": "l2",
        "l2_norm": norm,
        "vector_sha256_f32le": _vector_fingerprint(values),
        "vector_f32le_base64": _vector_base64(values),
    }


def _cases() -> list[dict[str, Any]]:
    # "token" produces one WordPiece.  BERT adds [CLS] and [SEP], so these
    # exercise total token lengths 2, 64, 256, 511, 512, and 513 exactly.
    boundaries = [
        ("boundary-64", 62), ("boundary-256", 254),
        ("boundary-511", 509), ("boundary-512", 510), ("boundary-513", 511),
    ]
    values = [
        {"name": name, "task": "search_document", "source": {"kind": "repeat", "token": "token", "count": count}}
        for name, count in boundaries
    ]
    values[0:0] = [
        {
            "name": "boundary-2-empty-refusal", "task": "search_document", "refused": True,
            "source": {"kind": "literal", "text": ""},
        },
        {
            "name": "whitespace-space-refusal", "task": "search_document", "refused": True,
            "source": {"kind": "literal", "text": "   "},
        },
        {
            "name": "whitespace-newline-refusal", "task": "search_document", "refused": True,
            "source": {"kind": "literal", "text": "\n\t"},
        },
    ]
    values.extend(
        [
            {"name": "punctuation-document", "task": "search_document", "source": {"kind": "literal", "text": "Receipt #42: paid $19.95; card ending 1234."}},
            {"name": "unicode-query", "task": "search_query", "source": {"kind": "literal", "text": "Résumé café — naïve coöperation ✓"}},
            {"name": "trimmed-document", "task": "search_document", "source": {"kind": "literal", "text": " \nReceipt with outer whitespace.\t "}},
            {"name": "character-ceiling", "task": "search_document", "source": {"kind": "literal", "text": "a" * (MAX_CHARACTERS + 1)}},
        ]
    )
    return values


def build_fixture() -> dict[str, Any]:
    snapshot = _snapshot()
    assets = verify_snapshot_assets(snapshot)
    if _sha256(REFERENCE_RUNNER) != REFERENCE_RUNNER_SHA256:
        raise RuntimeError("pinned BGE reference runner hash mismatch")
    import torch
    import tokenizers
    import transformers
    import numpy
    from transformers import AutoModel, AutoTokenizer

    observed_runtime = {
        "python": platform.python_version(),
        "machine": platform.machine(),
        "torch": torch.__version__,
        "transformers": transformers.__version__,
        "tokenizers": tokenizers.__version__,
        "numpy": numpy.__version__,
    }
    if observed_runtime != REFERENCE_RUNTIME:
        raise RuntimeError(f"BGE reference fixture requires the pinned runtime: {REFERENCE_RUNTIME}")

    tokenizer = AutoTokenizer.from_pretrained(str(snapshot), local_files_only=True, trust_remote_code=False)
    model = AutoModel.from_pretrained(str(snapshot), local_files_only=True, trust_remote_code=False)
    model.eval()
    return {
        "schema_version": 1,
        "model": {
            "model_id": MODEL_ID,
            "revision": REVISION,
            "asset_sha256": assets,
            "reference_runner": "providers/local-models/text_embedding_worker.py",
            "reference_runner_sha256": REFERENCE_RUNNER_SHA256,
        },
        "reference_runtime": observed_runtime,
        "contract": {
            "dimensions": DIMENSIONS, "dtype": "float32", "pooling": "cls", "normalization": "l2",
            "max_tokens": MAX_TOKENS, "max_characters": MAX_CHARACTERS,
            "document_prefix": "", "query_prefix": QUERY_PREFIX, "offline_only": True,
        },
        "refusal_cases": ["", "   ", "\n\t"],
        "cases": [_reference_case(tokenizer, model, torch, case) for case in _cases()],
    }


def validate_fixture(value: dict[str, Any]) -> None:
    if value.get("schema_version") != 1 or value.get("model", {}).get("model_id") != MODEL_ID:
        raise ValueError("fixture does not pin the BGE reference model")
    if value["model"].get("revision") != REVISION or value["model"].get("asset_sha256") != LOCKED_ASSET_SHA256:
        raise ValueError("fixture does not pin the expected BGE assets")
    if value["model"].get("reference_runner_sha256") != REFERENCE_RUNNER_SHA256:
        raise ValueError("fixture does not pin the expected BGE reference runner")
    if value.get("reference_runtime") != REFERENCE_RUNTIME:
        raise ValueError("fixture does not pin the expected BGE reference runtime")
    contract = value.get("contract", {})
    expected_contract = {
        "dimensions": DIMENSIONS, "dtype": "float32", "pooling": "cls", "normalization": "l2",
        "max_tokens": MAX_TOKENS, "max_characters": MAX_CHARACTERS,
        "document_prefix": "", "query_prefix": QUERY_PREFIX, "offline_only": True,
    }
    if contract != expected_contract:
        raise ValueError("fixture does not pin the complete BGE preprocessing/output contract")
    expected = {
        "boundary-2-empty-refusal": (2, False), "boundary-64": (64, False),
        "boundary-256": (256, False), "boundary-511": (511, False),
        "boundary-512": (512, False), "boundary-513": (512, True),
    }
    observed = {case["name"]: (case["input_token_count"], case["truncated"]) for case in value.get("cases", [])}
    required_names = set(expected) | {
        "whitespace-space-refusal", "whitespace-newline-refusal", "punctuation-document",
        "unicode-query", "trimmed-document", "character-ceiling",
    }
    if set(observed) != required_names or any(observed.get(name) != result for name, result in expected.items()):
        raise ValueError("fixture lacks exact BGE boundary behavior")
    for case in value["cases"]:
        if len(case["input_ids"]) != case["input_token_count"]:
            raise ValueError("fixture input_ids length is inconsistent")
        if not (len(case["input_ids"]) == len(case["attention_mask"]) == len(case["token_type_ids"])):
            raise ValueError("fixture tokenizer tensors have different lengths")
        if case.get("refused"):
            if case["name"] not in {
                "boundary-2-empty-refusal", "whitespace-space-refusal", "whitespace-newline-refusal"
            }:
                raise ValueError("fixture has an unexpected refusal case")
            if case["trimmed_character_count"] != 0:
                raise ValueError("refusal fixture contains non-whitespace text")
            continue
        if case["dimensions"] != DIMENSIONS or case["normalization"] != "l2":
            raise ValueError("fixture vector contract is invalid")
        if not math.isfinite(float(case["l2_norm"])) or abs(float(case["l2_norm"]) - 1.0) > 1e-5:
            raise ValueError("fixture vector is not normalized")
        if len(str(case["vector_sha256_f32le"])) != 64:
            raise ValueError("fixture vector fingerprint is invalid")
        try:
            vector_bytes = base64.b64decode(case["vector_f32le_base64"], validate=True)
        except (KeyError, ValueError) as exc:
            raise ValueError("fixture vector bytes are invalid") from exc
        if len(vector_bytes) != DIMENSIONS * 4 or hashlib.sha256(vector_bytes).hexdigest() != case["vector_sha256_f32le"]:
            raise ValueError("fixture vector bytes do not match their fingerprint")
    character_case = next(case for case in value["cases"] if case["name"] == "character-ceiling")
    if (
        character_case["source_character_count"] != MAX_CHARACTERS + 1
        or character_case["prepared_character_count"] != MAX_CHARACTERS
        or character_case["character_truncated"] is not True
    ):
        raise ValueError("fixture does not enforce the BGE character ceiling")
    trimmed_case = next(case for case in value["cases"] if case["name"] == "trimmed-document")
    if trimmed_case["character_truncated"] is not False or trimmed_case["prepared_character_count"] != 30:
        raise ValueError("fixture does not enforce outer-whitespace trimming")


def _load_fixture(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> None:
    parser = argparse.ArgumentParser()
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--write-fixture", action="store_true")
    action.add_argument("--verify", action="store_true")
    parser.add_argument("--fixture", type=Path, default=FIXTURE_PATH)
    args = parser.parse_args()
    fixture_path = args.fixture.resolve()
    generated = build_fixture()
    if args.write_fixture:
        fixture_path.parent.mkdir(parents=True, exist_ok=True)
        fixture_path.write_text(json.dumps(generated, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        return
    expected = _load_fixture(fixture_path)
    validate_fixture(expected)
    if generated != expected:
        raise SystemExit("BGE reference fixture mismatch; refuse native parity qualification")


if __name__ == "__main__":
    main()
