from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from pfi.contracts import validate_contract
from pfi.db import Ledger
from pfi.jobs import execute_provider_request, register_provider, set_provider_enabled


ROOT = Path(__file__).parents[1]
PROVIDERS = (
    "openai-gpt-5.6-luna",
    "gemini-3.5-flash-lite",
    "deepseek-v4-flash",
)
REQUIRED_CONFIG = {
    "transport",
    "endpoint",
    "credential_env",
    "model_id",
    "model_version",
    "prompt_template",
    "prompt_template_hash",
    "semantic_schema_version",
    "max_context_segments",
    "max_context_bytes",
    "max_output_tokens",
    "max_total_cost_usd",
    "price_usd_per_million_input",
    "price_usd_per_million_output",
    "text_only",
    "tools_disabled",
}


def _json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _contains_secretish_key(value: Any) -> bool:
    if isinstance(value, dict):
        for key, child in value.items():
            if key.lower() in {"api_key", "token", "secret", "password", "authorization"}:
                return True
            if _contains_secretish_key(child):
                return True
    elif isinstance(value, list):
        return any(_contains_secretish_key(child) for child in value)
    return False


def test_cloud_provider_manifests_are_disabled_bounded_and_credential_free() -> None:
    for provider_id in PROVIDERS:
        manifest = _json(ROOT / "config/providers" / f"{provider_id}.json")
        assert validate_contract("provider-manifest", manifest) == manifest
        assert manifest["adapter"] == "cloud-json"
        assert manifest["enabled"] is False
        assert not _contains_secretish_key(manifest)
        config = manifest["config"]
        assert REQUIRED_CONFIG <= config.keys()
        assert config["credential_env"].startswith("PFI_")
        assert config["credential_env"].endswith("_API_KEY")
        assert config["text_only"] is True
        assert config["tools_disabled"] is True
        assert config["max_context_segments"] == 6
        assert config["max_context_bytes"] == 16384
        assert config["max_output_tokens"] == 600
        assert manifest["resources"]["max_batch_items"] == 1


def test_cloud_releases_pin_prompt_taxonomy_and_cost_book() -> None:
    for provider_id in PROVIDERS:
        release = _json(ROOT / "config/model-releases" / f"{provider_id}.v1.json")
        config = release["config"]
        prompt = ROOT / config["prompt_template"]
        assert release["provider_id"] == provider_id
        assert release["mutability"] == "vendor_alias_not_immutable"
        assert config["semantic_schema"] == "semantic-document-result.v1"
        assert config["taxonomy"] == "personal-documents@1"
        assert config["text_only"] is True
        assert config["tools_disabled"] is True
        assert hashlib.sha256(prompt.read_bytes()).hexdigest() == config["prompt_template_hash"]
        assert config["price_book"]["currency"] == "USD"


def test_semantic_document_schema_requires_grounded_bounded_output() -> None:
    schema = _json(ROOT / "src/pfi/schemas/semantic-document-result.v1.json")
    validator = Draft202012Validator(schema)
    citation = "segment:0"
    valid = {
        "schema_version": 1,
        "summary": [{"text": "A bounded public fixture.", "citations": [citation]}],
        "document_type": {"text": "reference note", "citations": [citation]},
        "taxonomy": "personal-documents@1",
        "labels": ["reference"],
        "entities": [],
        "dates": [{"value": "2026-09-05", "citations": [citation]}],
        "uncertainty": {"level": "low", "reasons": ["The type is stated in the cited segment."]},
    }
    assert not list(validator.iter_errors(valid))
    assert validate_contract("semantic-document-result", valid) == valid
    invalid = json.loads(json.dumps(valid))
    invalid["summary"][0]["citations"] = []
    assert list(validator.iter_errors(invalid))


def test_public_semantic_evaluation_example_never_names_private_paths_or_keys() -> None:
    manifest = _json(ROOT / "examples/evaluation/cloud-semantic-public.example.json")
    rendered = json.dumps(manifest).lower()
    assert manifest["execution"]["text_only"] is True
    assert manifest["execution"]["tools_disabled"] is True
    assert manifest["execution"]["concurrency"] == 1
    assert "api_key" not in rendered
    assert "filesystem_path" not in rendered
    assert "desktop/" not in rendered


def test_cloud_provider_requires_both_arming_and_runtime_opt_in(tmp_path: Path, monkeypatch) -> None:
    """No credential or transport is reachable through the ordinary path."""
    manifest = ROOT / "config/providers/openai-gpt-5.6-luna.json"
    request = {
        "schema_version": 1, "request_id": "semantic-test", "kind": "semantic.document",
        "content_sha256": "a" * 64, "requirement": {}, "evidence_inputs": [],
    }
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        register_provider(ledger, manifest)
        with pytest.raises(ValueError, match="provider unavailable"):
            execute_provider_request(ledger, "openai-gpt-5.6-luna", request)
        set_provider_enabled(ledger, "openai-gpt-5.6-luna", enabled=True)
        with pytest.raises(ValueError, match="explicit allow_cloud_text"):
            execute_provider_request(ledger, "openai-gpt-5.6-luna", request)
        monkeypatch.delenv("PFI_OPENAI_API_KEY", raising=False)
        with pytest.raises(ValueError, match="credential is absent"):
            execute_provider_request(
                ledger, "openai-gpt-5.6-luna", request, allow_cloud_text=True,
            )
