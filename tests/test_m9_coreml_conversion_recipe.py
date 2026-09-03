from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest


REPOSITORY = Path(__file__).resolve().parents[1]
SCRIPT = REPOSITORY / "scripts/m9_coreml_convert_bge.py"
FIXTURE = REPOSITORY / "tests/fixtures/m9/bge_small_en_v1_5_reference.v1.json"
LOCK = REPOSITORY / "config/toolchains/m9-coreml-bge-conversion.v1.json"


def _module():
    spec = importlib.util.spec_from_file_location("m9_coreml_convert_bge", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_conversion_lock_cross_checks_public_bge_contract_without_ml_imports() -> None:
    module = _module()
    fixture, lock, _ = module.load_contract(FIXTURE, LOCK)
    assert fixture["contract"]["max_tokens"] == 512
    assert lock["conversion"]["sequence_length"] == {"lower_bound": 1, "upper_bound": 512}
    assert [item["name"] for item in lock["conversion"]["inputs"]] == [
        "input_ids", "attention_mask", "token_type_ids"
    ]
    assert lock["conversion"]["output"] == {"name": "last_hidden_state", "dtype": "float32"}
    assert lock["conversion"]["compute_precision"] == "float32"
    assert fixture["reference_runtime"]["torch"] == "2.7.1"
    assert lock["parity_thresholds"] == {
        "max_abs_error": 1e-5,
        "rmse": 2e-6,
        "cosine_similarity": 0.99999,
        "normalized_cls_norm_tolerance": 1e-4,
        "rank_margin": 1e-4,
    }


def test_output_is_external_new_mlpackage_and_never_overwritten(tmp_path: Path) -> None:
    module = _module()
    target = tmp_path / "bge.mlpackage"
    observed, metadata = module.validate_output_path(target)
    assert observed == target.resolve()
    assert metadata.name == "bge.metadata.json"
    target.mkdir()
    with pytest.raises(FileExistsError):
        module.validate_output_path(target)
    with pytest.raises(ValueError):
        module.validate_output_path(REPOSITORY / "generated.mlpackage")


def test_parity_metric_thresholds_fail_closed_without_converting_a_model() -> None:
    module = _module()
    _, lock, _ = module.load_contract(FIXTURE, LOCK)
    valid = {
        "max_abs_error": 1e-6,
        "rmse": 1e-7,
        "cosine_similarity": 0.999999,
        "reference_norm": 1.0,
        "coreml_norm": 1.0,
    }
    module.assert_metrics(valid, lock["parity_thresholds"])
    invalid = dict(valid, rmse=3e-6)
    with pytest.raises(RuntimeError, match="RMSE"):
        module.assert_metrics(invalid, lock["parity_thresholds"])
    invalid = dict(valid, cosine_similarity=float("nan"))
    with pytest.raises(RuntimeError, match="finite"):
        module.assert_metrics(invalid, lock["parity_thresholds"])


def test_conversion_lock_refuses_weakened_or_nonfinite_thresholds(tmp_path: Path) -> None:
    module = _module()
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    lock["parity_thresholds"]["cosine_similarity"] = 0.0
    weakened = tmp_path / "weakened.json"
    weakened.write_text(json.dumps(lock), encoding="utf-8")
    with pytest.raises(ValueError, match="frozen parity thresholds"):
        module.load_contract(FIXTURE, weakened)


def test_metadata_writer_is_atomic_and_bundle_digest_is_stable(tmp_path: Path) -> None:
    module = _module()
    package = tmp_path / "bge.mlpackage"
    (package / "Data").mkdir(parents=True)
    (package / "Data" / "weights.bin").write_bytes(b"weights")
    first = module._sha256_tree(package)
    second = module._sha256_tree(package)
    assert first == second and len(first) == 64
    path = tmp_path / "bge.metadata.json"
    module._atomic_json(path, {"schema_version": 1, "digest": first})
    assert json.loads(path.read_text(encoding="utf-8"))["digest"] == first
