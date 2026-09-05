"""Bounded text-only cloud semantic evidence providers.

This module owns transport translation only.  The engine owns identity checks,
job state, provenance, and SQLite writes.  It deliberately accepts a compact
context assembled from current source evidence rather than a filesystem path.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

from .contracts import validate_contract
from .db import Ledger
from .util import canonical_json, stable_hash


class CloudProviderError(ValueError):
    """A bounded cloud request failed without yielding validated evidence."""


@dataclass(frozen=True)
class CloudContext:
    content_sha256: str
    chunks: list[dict[str, Any]]
    source_artifact_id: str
    segment_artifact_id: str


def _semantic_schema() -> dict[str, Any]:
    # The provider-facing schema is intentionally the same restrictive subset
    # supported by every selected vendor.  Engine-side validation remains the
    # authority even when a vendor advertises JSON Schema conformance.
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["schema_version", "summary", "document_type", "labels", "entities", "dates", "uncertainty"],
        "properties": {
            "schema_version": {"const": 1},
            "summary": {
                "type": "array", "minItems": 1, "maxItems": 5,
                "items": {
                    "type": "object", "additionalProperties": False,
                    "required": ["text", "citations"],
                    "properties": {
                        "text": {"type": "string", "minLength": 1, "maxLength": 600},
                        "citations": {"type": "array", "minItems": 1, "maxItems": 6, "items": {"type": "string"}},
                    },
                },
            },
            "document_type": {
                "type": "object", "additionalProperties": False,
                "required": ["value", "citations"],
                "properties": {
                    "value": {"type": "string", "minLength": 1, "maxLength": 120},
                    "citations": {"type": "array", "minItems": 1, "maxItems": 6, "items": {"type": "string"}},
                },
            },
            "labels": {"type": "array", "minItems": 1, "maxItems": 3, "items": {"type": "string"}},
            "entities": {"type": "array", "maxItems": 10, "items": {
                "type": "object", "additionalProperties": False,
                "required": ["value", "citations"],
                "properties": {
                    "value": {"type": "string", "minLength": 1, "maxLength": 240},
                    "normalized_value": {"type": "string", "minLength": 1, "maxLength": 240},
                    "citations": {"type": "array", "minItems": 1, "maxItems": 6, "items": {"type": "string"}},
                },
            }},
            "dates": {"type": "array", "maxItems": 10, "items": {
                "type": "object", "additionalProperties": False,
                "required": ["value", "citations"],
                "properties": {
                    "value": {"type": "string", "minLength": 1, "maxLength": 240},
                    "normalized_value": {"type": "string", "minLength": 1, "maxLength": 240},
                    "citations": {"type": "array", "minItems": 1, "maxItems": 6, "items": {"type": "string"}},
                },
            }},
            "uncertainty": {
                "type": "object", "additionalProperties": False,
                "required": ["level", "reasons"],
                "properties": {
                    "level": {"enum": ["low", "medium", "high", "unknown"]},
                    "reasons": {"type": "array", "maxItems": 5, "items": {"type": "string", "maxLength": 240}},
                },
            },
        },
    }


def _input_artifact(request: dict[str, Any], kind: str) -> dict[str, Any]:
    matches = [value for value in request.get("evidence_inputs", []) if value.get("kind") == kind]
    if len(matches) != 1:
        raise CloudProviderError(f"semantic evidence requires exactly one current {kind} artifact")
    return matches[0]


def _stratified_ordinals(count: int, maximum: int) -> list[int]:
    if count < 1:
        return []
    take = min(count, maximum)
    if take == 1:
        return [0]
    return sorted({round(index * (count - 1) / (take - 1)) for index in range(take)})


def compile_semantic_context(ledger: Ledger, request: dict[str, Any], config: dict[str, Any]) -> CloudContext:
    """Compile only current source chunks; paths and filenames never cross this boundary."""
    text_input = _input_artifact(request, "text.extract")
    segment_input = _input_artifact(request, "embedding.text.segment")
    payload = text_input.get("payload")
    if not isinstance(payload, dict) or not isinstance(payload.get("text"), str):
        raise CloudProviderError("text.extract input has no text payload")
    text = payload["text"]
    rows = ledger.connection.execute(
        """
        SELECT ordinal, character_start, character_end, text_sha256, token_count
        FROM segment_vector_artifacts WHERE artifact_id=? ORDER BY ordinal
        """,
        (segment_input["artifact_id"],),
    ).fetchall()
    maximum = int(config.get("max_context_segments", 6))
    byte_limit = int(config.get("max_context_bytes", 16_384))
    if maximum < 1 or maximum > 16 or byte_limit < 1 or byte_limit > 65_536:
        raise CloudProviderError("cloud context bounds are outside the supported range")
    chunks: list[dict[str, Any]] = []
    for ordinal in _stratified_ordinals(len(rows), maximum):
        row = rows[ordinal]
        start, end = int(row["character_start"]), int(row["character_end"])
        value = text[start:end]
        if not value or hashlib.sha256(value.encode("utf-8")).hexdigest() != row["text_sha256"]:
            raise CloudProviderError("segment locator no longer matches its source extraction")
        chunks.append({
            "id": f"segment:{row['ordinal']}", "ordinal": int(row["ordinal"]),
            "character_start": start, "character_end": end, "text": value,
            "text_sha256": row["text_sha256"], "token_count": int(row["token_count"]),
        })
    if not chunks:
        raise CloudProviderError("semantic evidence requires bounded source segments")
    encoded = canonical_json(chunks).encode("utf-8")
    if len(encoded) > byte_limit:
        raise CloudProviderError("selected semantic source chunks exceed their byte ceiling")
    return CloudContext(
        content_sha256=str(request.get("content_sha256") or ""), chunks=chunks,
        source_artifact_id=str(text_input["artifact_id"]), segment_artifact_id=str(segment_input["artifact_id"]),
    )


def _prompt(config: dict[str, Any], context: CloudContext) -> str:
    template_path = str(config.get("prompt_template", "")).strip()
    if not template_path:
        raise CloudProviderError("cloud provider has no pinned prompt template")
    root = Path(__file__).resolve().parents[2]
    candidate = (root / template_path).resolve()
    if root not in candidate.parents or not candidate.is_file():
        raise CloudProviderError("cloud prompt template is unavailable inside the repository")
    raw_template = candidate.read_bytes()
    expected_hash = str(config.get("prompt_template_hash", ""))
    if not expected_hash or hashlib.sha256(raw_template).hexdigest() != expected_hash:
        raise CloudProviderError("cloud prompt template does not match its pinned SHA-256")
    try:
        prompt_spec = json.loads(raw_template)
        instructions = prompt_spec["instructions"]
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        raise CloudProviderError("cloud prompt template is malformed") from exc
    if not isinstance(instructions, list) or not all(isinstance(value, str) for value in instructions):
        raise CloudProviderError("cloud prompt template instructions are malformed")
    source = "\n\n".join(
        f"[{chunk['id']}; source_sha256={context.content_sha256}; "
        f"char_start={chunk['character_start']}; char_end={chunk['character_end']}]\n{chunk['text']}"
        for chunk in context.chunks
    )
    return "\n".join(instructions) + f"\n\nSOURCE CHUNKS (cite only their IDs):\n{source}"


def _request_body(config: dict[str, Any], prompt: str) -> tuple[str, dict[str, str], dict[str, Any]]:
    transport = str(config.get("transport"))
    endpoint = str(config.get("endpoint", "")).strip()
    model = str(config.get("model_id", "")).strip()
    if not endpoint or not model:
        raise CloudProviderError("cloud provider endpoint/model identity is incomplete")
    schema = _semantic_schema()
    if transport == "openai-responses":
        return endpoint, {"Content-Type": "application/json"}, {
            "model": model, "reasoning": {"effort": "none"}, "input": prompt,
            "text": {"format": {"type": "json_schema", "name": "pfi_semantic_document", "schema": schema, "strict": True}},
            "max_output_tokens": int(config.get("max_output_tokens", 600)),
            "store": False,
        }
    if transport == "gemini-interactions":
        return endpoint, {"Content-Type": "application/json"}, {
            "model": model, "input": prompt,
            "generation_config": {"thinking_level": "minimal"},
            "response_format": {"type": "text", "mime_type": "application/json", "schema": schema},
        }
    if transport == "deepseek-responses":
        return endpoint, {"Content-Type": "application/json"}, {
            "model": model, "thinking": {"type": "disabled"}, "input": prompt,
            "text": {"format": {"type": "json_schema", "name": "pfi_semantic_document", "schema": schema}},
            "max_output_tokens": int(config.get("max_output_tokens", 600)),
        }
    raise CloudProviderError(f"unsupported cloud transport: {transport}")


def _response_text(transport: str, body: dict[str, Any]) -> str:
    if transport in {"openai-responses", "deepseek-responses"}:
        value = body.get("output_text")
        if isinstance(value, str) and value:
            return value
        for item in body.get("output", []):
            for content in item.get("content", []):
                if isinstance(content, dict) and isinstance(content.get("text"), str):
                    return content["text"]
    if transport == "gemini-interactions":
        value = body.get("output_text")
        if isinstance(value, str) and value:
            return value
    raise CloudProviderError("cloud response has no structured output text")


def _usage(
    transport: str, body: dict[str, Any], config: dict[str, Any], request_bytes: int, elapsed_ms: float,
) -> dict[str, Any]:
    usage = body.get("usage") or body.get("usage_metadata") or {}
    input_tokens = usage.get("input_tokens", usage.get("prompt_token_count"))
    output_tokens = usage.get("output_tokens", usage.get("candidates_token_count"))
    price_in = float(config.get("price_usd_per_million_input", 0))
    price_out = float(config.get("price_usd_per_million_output", 0))
    cost = None
    if isinstance(input_tokens, int) and isinstance(output_tokens, int):
        cost = (input_tokens * price_in + output_tokens * price_out) / 1_000_000
    return {
        "input_tokens": input_tokens, "output_tokens": output_tokens,
        "api_cost_usd": cost, "bytes_uploaded": request_bytes,
        "latency_ms": elapsed_ms,
    }


def _reserve_job_cost(ledger: Ledger, request: dict[str, Any], config: dict[str, Any], prompt: str) -> None:
    """Fail before transport if this resumable job's declared USD cap is spent."""
    item_id = request.get("job_item_id")
    limit = float(config.get("max_total_cost_usd", 0))
    if not item_id or limit <= 0:
        return
    row = ledger.connection.execute("SELECT job_id FROM job_items WHERE item_id=?", (item_id,)).fetchone()
    if row is None:
        raise CloudProviderError("cloud request is not bound to a durable job item")
    prior = 0.0
    attempts = ledger.connection.execute(
        """
        SELECT ja.result_json FROM job_attempts ja JOIN job_items ji ON ji.item_id=ja.item_id
        WHERE ji.job_id=? AND ja.result_json IS NOT NULL
        """,
        (row["job_id"],),
    ).fetchall()
    for attempt in attempts:
        try:
            prior += float(json.loads(attempt["result_json"]).get("usage", {}).get("api_cost_usd") or 0)
        except (TypeError, ValueError, json.JSONDecodeError):
            continue
    # The prompt is the sole input text; its UTF-8 size is a conservative,
    # tokenizer-agnostic upper estimate at one token per byte.
    reserve = (
        len(prompt.encode("utf-8")) * float(config.get("price_usd_per_million_input", 0))
        + int(config.get("max_output_tokens", 0)) * float(config.get("price_usd_per_million_output", 0))
    ) / 1_000_000
    if prior + reserve > limit:
        raise CloudProviderError(
            f"cloud job cost reservation ${prior + reserve:.4f} exceeds the ${limit:.2f} ceiling"
        )


def _validate_citations(semantic: dict[str, Any], context: CloudContext) -> None:
    """Reject any locator that was not sent in this request.

    The checked-in contract defines citation object shape.  This second check
    binds each citation to the exact source SHA and segment range compiled by
    the engine, so a provider cannot fabricate a valid-looking locator.
    """
    expected = {
        chunk["id"]: (context.content_sha256, chunk["character_start"], chunk["character_end"])
        for chunk in context.chunks
    }
    def check(citations: list[Any]) -> None:
        for citation in citations:
            if isinstance(citation, str):
                if citation not in expected:
                    raise CloudProviderError("semantic result cites an unavailable source segment")
                continue
            if not isinstance(citation, dict):
                raise CloudProviderError("semantic result has malformed citations")
            segment_id = citation.get("segment_id")
            actual = (citation.get("source_sha256"), citation.get("char_start"), citation.get("char_end"))
            if segment_id not in expected or actual != expected[segment_id]:
                raise CloudProviderError("semantic result cites an unavailable source segment")
    for statement in semantic.get("summary", semantic.get("summary_statements", [])):
        check(statement.get("citations", []))
    document_type = semantic.get("document_type", {})
    if isinstance(document_type, dict):
        check(document_type.get("citations", []))
    for label in semantic.get("labels", []):
        if isinstance(label, dict):
            check(label.get("citations", []))
    for mention in semantic.get("mentions", semantic.get("entities", []) + semantic.get("dates", [])):
        if isinstance(mention, dict):
            check(mention.get("citations", []))


def _validate_labels(semantic: dict[str, Any], config: dict[str, Any]) -> None:
    labels = config.get("taxonomy_labels")
    if not isinstance(labels, list) or not labels or not all(isinstance(value, str) for value in labels):
        raise CloudProviderError("cloud provider has no pinned taxonomy label set")
    if not set(semantic.get("labels", [])) <= set(labels):
        raise CloudProviderError("semantic result returned a label outside the pinned taxonomy")
    taxonomy = semantic.get("taxonomy")
    if taxonomy is not None and taxonomy != config.get("taxonomy"):
        raise CloudProviderError("semantic result taxonomy does not match the pinned taxonomy")


def execute_cloud_json(ledger: Ledger, request: dict[str, Any], config: dict[str, Any]) -> dict[str, Any]:
    """Execute one opt-in text-only request and return the common provider result."""
    if request.get("kind") != "semantic.document":
        raise CloudProviderError("cloud-json accepts semantic.document only")
    if not bool(config.get("text_only", False)) or not bool(config.get("tools_disabled", False)):
        raise CloudProviderError("cloud provider must explicitly disable non-text inputs and tools")
    credential = os.environ.get(str(config.get("credential_env", "")))
    if not credential:
        raise CloudProviderError("cloud credential is absent; no request was sent")
    context = compile_semantic_context(ledger, request, config)
    prompt = _prompt(config, context)
    _reserve_job_cost(ledger, request, config, prompt)
    endpoint, headers, body = _request_body(config, prompt)
    transport = str(config["transport"])
    headers = dict(headers)
    if transport == "gemini-interactions":
        headers["x-goog-api-key"] = credential
    else:
        headers["Authorization"] = f"Bearer {credential}"
    headers["Idempotency-Key"] = str(request["request_id"])
    encoded = canonical_json(body).encode("utf-8")
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(urllib.request.Request(endpoint, data=encoded, headers=headers, method="POST"), timeout=int(config.get("timeout_seconds", 60))) as response:
            raw = response.read(int(config.get("max_response_bytes", 262_144)) + 1)
    except urllib.error.HTTPError as exc:
        raise CloudProviderError(f"cloud HTTP {exc.code}") from exc
    except urllib.error.URLError as exc:
        raise CloudProviderError("cloud transport failed before a response") from exc
    if len(raw) > int(config.get("max_response_bytes", 262_144)):
        raise CloudProviderError("cloud response exceeds the byte ceiling")
    try:
        response_body = json.loads(raw.decode("utf-8"))
        semantic = json.loads(_response_text(transport, response_body))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CloudProviderError("cloud response is not valid structured JSON") from exc
    semantic = validate_contract("semantic-document-result", semantic)
    _validate_citations(semantic, context)
    _validate_labels(semantic, config)
    elapsed_ms = (time.perf_counter() - started) * 1000
    usage = _usage(transport, response_body, config, len(encoded), elapsed_ms)
    return {
        "schema_version": 1, "status": "completed", "confidence": None,
        "model": str(config["model_id"]), "version": str(config.get("model_version", "observed")),
        "payload": semantic,
        "usage": usage,
        "privacy": {"scope": "explicit-cloud-text", "bytes_uploaded": len(encoded), "raw_response_retained": False},
        "measurements": {
            "source_content_sha256": context.content_sha256,
            "source_artifact_id": context.source_artifact_id,
            "segment_artifact_id": context.segment_artifact_id,
            "context_segment_ids": [chunk["id"] for chunk in context.chunks],
            "prompt_template_hash": str(config.get("prompt_template_hash", "")),
            "semantic_schema_version": 1,
            "provider_response_id": response_body.get("id"),
            "response_sha256": stable_hash(response_body),
            "request_sha256": stable_hash({"endpoint": endpoint, "body": body, "context": context.chunks}),
        },
    }
