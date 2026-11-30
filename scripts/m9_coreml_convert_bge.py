#!/usr/bin/env python3
"""Convert the pinned cached BGE reference model to a bounded Core ML package.

This is deliberately a qualification tool, not a runtime provider.  It never
downloads a model, writes only to an explicitly supplied location outside this
repository, and fails closed if the frozen reference fixture or toolchain lock
does not match.  The resulting .mlpackage and adjacent metadata file are
rebuildable artifacts and must remain untracked.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import importlib.metadata
import importlib.util
import json
import math
import os
import platform
import shutil
import subprocess
import struct
import sys
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any, Iterable


REPOSITORY = Path(__file__).resolve().parents[1]
FIXTURE_PATH = REPOSITORY / "tests/fixtures/m9/bge_small_en_v1_5_reference.v1.json"
LOCK_PATH = REPOSITORY / "config/toolchains/m9-coreml-bge-conversion.v1.json"
REFERENCE_SCRIPT = REPOSITORY / "scripts/m9_bge_reference_fixtures.py"
PACKAGE_SUFFIX = ".mlpackage"
EXPECTED_THRESHOLDS = {
    "max_abs_error": 1e-5,
    "rmse": 2e-6,
    "cosine_similarity": 0.99999,
    "normalized_cls_norm_tolerance": 1e-4,
    "rank_margin": 1e-4,
}


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _sha256_tree(path: Path) -> str:
    """Return a reproducible digest of a package's paths and file contents."""
    if not path.is_dir():
        raise ValueError(f"expected package directory: {path}")
    digest = hashlib.sha256()
    for child in sorted(path.rglob("*"), key=lambda value: value.relative_to(path).as_posix()):
        relative = child.relative_to(path).as_posix()
        if child.is_symlink():
            raise ValueError(f"refuse symlink in generated Core ML package: {relative}")
        if child.is_dir():
            digest.update(f"D {relative}\n".encode("utf-8"))
        elif child.is_file():
            digest.update(f"F {relative} {child.stat().st_size} ".encode("utf-8"))
            digest.update(bytes.fromhex(_sha256_file(child)))
            digest.update(b"\n")
        else:
            raise ValueError(f"refuse special generated package entry: {relative}")
    return digest.hexdigest()


def _atomic_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(value, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise


def _load_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"expected JSON object: {path}")
    return value


def _reference_module() -> Any:
    spec = importlib.util.spec_from_file_location("m9_bge_reference_fixtures", REFERENCE_SCRIPT)
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load the BGE reference-fixture helper")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_contract(fixture_path: Path = FIXTURE_PATH, lock_path: Path = LOCK_PATH) -> tuple[dict[str, Any], dict[str, Any], Any]:
    """Load and cross-check public fixture and conversion lock without ML imports."""
    fixture = _load_json(fixture_path)
    lock = _load_json(lock_path)
    reference = _reference_module()
    reference.validate_fixture(fixture)
    if lock.get("schema_version") != 1:
        raise ValueError("unsupported Core ML conversion lock schema")
    model = fixture["model"]
    locked_model = lock.get("model", {})
    if model.get("model_id") != locked_model.get("model_id") or model.get("revision") != locked_model.get("revision"):
        raise ValueError("fixture and toolchain lock select different BGE releases")
    if model["asset_sha256"].get("model.safetensors") != locked_model.get("model_safetensors_sha256"):
        raise ValueError("fixture and toolchain lock select different BGE artifacts")
    locked_reference_runtime = dict(lock.get("reference_runtime", {}))
    locked_reference_runtime.pop("executable", None)
    if fixture.get("reference_runtime") != locked_reference_runtime:
        raise ValueError("fixture and toolchain lock select different BGE reference runtimes")
    conversion = lock.get("conversion", {})
    names = [entry.get("name") for entry in conversion.get("inputs", [])]
    if names != ["input_ids", "attention_mask", "token_type_ids"]:
        raise ValueError("Core ML lock must define exactly the three BGE integer inputs")
    sequence = conversion.get("sequence_length", {})
    if sequence.get("lower_bound") != 1 or sequence.get("upper_bound") != fixture["contract"].get("max_tokens"):
        raise ValueError("Core ML sequence range does not match the BGE fixture")
    output = conversion.get("output", {})
    if output != {"name": "last_hidden_state", "dtype": "float32"}:
        raise ValueError("Core ML lock must expose float32 last_hidden_state")
    if conversion.get("minimum_deployment_target") != "macOS13":
        raise ValueError("Core ML conversion lock has an unsupported deployment target")
    if conversion.get("compute_precision") != "float32":
        raise ValueError("Core ML conversion lock must require float32 compute precision")
    thresholds = lock.get("parity_thresholds")
    if thresholds != EXPECTED_THRESHOLDS:
        raise ValueError("Core ML conversion lock must preserve the frozen parity thresholds")
    if not all(math.isfinite(float(value)) and float(value) >= 0 for value in thresholds.values()):
        raise ValueError("Core ML parity thresholds must be finite and non-negative")
    return fixture, lock, reference


def verify_canonical_reference(lock: dict[str, Any]) -> None:
    """Regenerate the frozen fixture under the selected provider's runtime."""
    executable = Path(str(lock["reference_runtime"]["executable"]))
    if not executable.is_file():
        raise RuntimeError("pinned BGE reference-runtime executable is unavailable")
    environment = dict(os.environ)
    environment.update({
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
        "TOKENIZERS_PARALLELISM": "false",
    })
    completed = subprocess.run(
        [str(executable), str(REFERENCE_SCRIPT), "--verify"],
        cwd=REPOSITORY,
        env=environment,
        text=True,
        capture_output=True,
    )
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout).strip()[-1000:]
        raise RuntimeError(f"pinned BGE reference fixture verification failed: {detail}")


def _command_version(command: list[str]) -> str:
    try:
        return subprocess.check_output(command, text=True, stderr=subprocess.STDOUT).strip()
    except (OSError, subprocess.CalledProcessError) as exc:
        raise RuntimeError(f"cannot record required toolchain command: {command[0]}") from exc


def validate_toolchain(lock: dict[str, Any]) -> dict[str, Any]:
    """Fail closed rather than creating a non-reproducible package."""
    expected_python = lock["python"]
    observed_version = ".".join(str(value) for value in sys.version_info[:3])
    if platform.python_implementation() != expected_python["implementation"]:
        raise RuntimeError("conversion requires the pinned Python implementation")
    if observed_version != expected_python["version"]:
        raise RuntimeError(
            f"conversion requires Python {expected_python['version']}; observed {observed_version}"
        )
    if sys.platform != "darwin" or platform.machine() != "arm64":
        raise RuntimeError("conversion is pinned to arm64 macOS")
    requirements = REPOSITORY / str(lock["requirements"]["path"])
    if not requirements.is_file() or _sha256_file(requirements) != lock["requirements"]["sha256"]:
        raise RuntimeError("pinned Core ML requirements file is missing or has changed")
    wheel_manifest = REPOSITORY / str(lock["requirements"]["wheel_manifest_path"])
    if (
        not wheel_manifest.is_file()
        or _sha256_file(wheel_manifest) != lock["requirements"]["wheel_manifest_sha256"]
    ):
        raise RuntimeError("pinned Core ML wheel manifest is missing or has changed")
    wheelhouse = Path(str(lock["requirements"]["wheelhouse"])).expanduser()
    if not wheelhouse.is_dir():
        raise RuntimeError("pinned private Core ML wheelhouse is unavailable")
    wheel_hashes: dict[str, str] = {}
    for line in wheel_manifest.read_text(encoding="utf-8").splitlines():
        digest, separator, filename = line.partition("  ")
        if not separator or len(digest) != 64 or not filename.endswith(".whl") or filename in wheel_hashes:
            raise RuntimeError("Core ML wheel manifest is malformed")
        path = wheelhouse / filename
        if not path.is_file() or path.is_symlink() or _sha256_file(path) != digest:
            raise RuntimeError(f"pinned Core ML wheel is unavailable or changed: {filename}")
        wheel_hashes[filename] = digest
    try:
        import coremltools
        import torch
        import transformers
    except ImportError as exc:
        raise RuntimeError("pinned conversion dependencies are not installed") from exc
    pinned_packages: dict[str, str] = {}
    for line in requirements.read_text(encoding="utf-8").splitlines():
        value = line.strip()
        if not value or value.startswith("#"):
            continue
        name, separator, version = value.partition("==")
        if not separator or not name or not version:
            raise RuntimeError("conversion requirements must contain exact package pins")
        try:
            observed = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError as exc:
            raise RuntimeError(f"conversion requires missing package {name}=={version}") from exc
        if observed != version:
            raise RuntimeError(f"conversion requires {name}=={version}; observed {observed}")
        pinned_packages[name] = observed
    if len(wheel_hashes) != len(pinned_packages):
        raise RuntimeError("Core ML wheel manifest does not cover every pinned package exactly once")
    installed: dict[str, Any] = {
        "python": observed_version,
        "coremltools": str(coremltools.__version__),
        "torch": str(torch.__version__),
        "transformers": str(transformers.__version__),
        "packages": pinned_packages,
        "wheel_manifest_sha256": _sha256_file(wheel_manifest),
        "wheel_count": len(wheel_hashes),
        "macos": _command_version(["sw_vers", "-productVersion"]),
        "macos_build": _command_version(["sw_vers", "-buildVersion"]),
        "xcode": _command_version(["xcodebuild", "-version"]),
        "swift": _command_version(["swift", "--version"]),
        "macos_sdk": _command_version(["xcrun", "--sdk", "macosx", "--show-sdk-version"]),
        "machine": platform.machine(),
    }
    required_versions = {
        "coremltools": "8.3.0",
        "torch": "2.5.0",
        "transformers": "4.56.0",
    }
    for name, expected in required_versions.items():
        if installed[name] != expected:
            raise RuntimeError(f"conversion requires {name}=={expected}; observed {installed[name]}")
    return installed


def validate_output_path(output: Path) -> tuple[Path, Path]:
    resolved_repository = REPOSITORY.resolve()
    target = output.resolve(strict=False)
    if target.suffix != PACKAGE_SUFFIX:
        raise ValueError(f"output must end in {PACKAGE_SUFFIX}")
    if target == resolved_repository or resolved_repository in target.parents:
        raise ValueError("generated Core ML artifacts must be outside the repository")
    parent = target.parent.resolve(strict=True)
    if not parent.is_dir():
        raise ValueError("output parent must already exist and be a directory")
    if target.exists() or target.is_symlink():
        raise FileExistsError("refuse to overwrite an existing Core ML package")
    metadata = target.with_suffix(".metadata.json")
    if metadata.exists() or metadata.is_symlink():
        raise FileExistsError("refuse to overwrite existing Core ML metadata")
    return target, metadata


def _load_model(reference: Any, fixture: dict[str, Any]) -> tuple[Any, Any, Any, Path]:
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    os.environ["TOKENIZERS_PARALLELISM"] = "false"
    import torch
    from transformers import AutoModel

    snapshot = reference._snapshot()
    reference.verify_snapshot_assets(snapshot)
    model = AutoModel.from_pretrained(str(snapshot), local_files_only=True, trust_remote_code=False)
    model.eval()
    return torch, model, snapshot, snapshot


def _wrapper(torch: Any, model: Any) -> Any:
    class LastHiddenState(torch.nn.Module):
        def __init__(self, base: Any) -> None:
            super().__init__()
            self.base = base

        def forward(self, input_ids: Any, attention_mask: Any, token_type_ids: Any) -> Any:
            return self.base(
                input_ids=input_ids,
                attention_mask=attention_mask,
                token_type_ids=token_type_ids,
                return_dict=True,
            ).last_hidden_state.to(torch.float32)

    return LastHiddenState(model).eval()


def convert_model(fixture: dict[str, Any], lock: dict[str, Any], reference: Any, target: Path) -> dict[str, Any]:
    """Save a dynamic-shape ML Program atomically, returning immutable facts."""
    import coremltools as ct
    import numpy as np

    torch, model, snapshot, _ = _load_model(reference, fixture)
    wrapper = _wrapper(torch, model)
    example = (
        torch.ones((1, 8), dtype=torch.long),
        torch.ones((1, 8), dtype=torch.long),
        torch.zeros((1, 8), dtype=torch.long),
    )
    with torch.inference_mode():
        traced = torch.jit.trace(wrapper, example, strict=True)
    upper = int(lock["conversion"]["sequence_length"]["upper_bound"])
    sequence = ct.RangeDim(lower_bound=1, upper_bound=upper, default=8)
    inputs = [
        ct.TensorType(name=name, shape=(1, sequence), dtype=np.int32)
        for name in ("input_ids", "attention_mask", "token_type_ids")
    ]
    converted = ct.convert(
        traced,
        convert_to=str(lock["conversion"]["convert_to"]),
        minimum_deployment_target=ct.target.macOS13,
        inputs=inputs,
        outputs=[ct.TensorType(name="last_hidden_state", dtype=np.float32)],
        compute_precision=ct.precision.FLOAT32,
    )
    temporary = target.parent / f".{target.name}.{uuid.uuid4().hex}.tmp{PACKAGE_SUFFIX}"
    try:
        converted.save(str(temporary))
        if not temporary.is_dir():
            raise RuntimeError("coremltools did not produce an .mlpackage directory")
        os.replace(temporary, target)
        package_sha256 = _sha256_tree(target)
        package_bytes = sum(child.stat().st_size for child in target.rglob("*") if child.is_file())
    except BaseException:
        shutil.rmtree(temporary, ignore_errors=True)
        shutil.rmtree(target, ignore_errors=True)
        raise
    return {
        "snapshot": str(snapshot),
        "package_sha256": package_sha256,
        "package_bytes": package_bytes,
    }


def _vector_metrics(left: Iterable[float], right: Iterable[float]) -> dict[str, float]:
    values_left, values_right = list(left), list(right)
    if len(values_left) != len(values_right) or not values_left:
        raise ValueError("parity vectors must have matching nonzero dimensions")
    differences = [a - b for a, b in zip(values_left, values_right, strict=True)]
    dot = math.fsum(a * b for a, b in zip(values_left, values_right, strict=True))
    norm_left = math.sqrt(math.fsum(value * value for value in values_left))
    norm_right = math.sqrt(math.fsum(value * value for value in values_right))
    return {
        "max_abs_error": max(abs(value) for value in differences),
        "rmse": math.sqrt(math.fsum(value * value for value in differences) / len(differences)),
        "cosine_similarity": dot / (norm_left * norm_right),
        "reference_norm": norm_left,
        "coreml_norm": norm_right,
    }


def assert_metrics(metrics: dict[str, float], thresholds: dict[str, float]) -> None:
    if not all(math.isfinite(float(value)) for value in metrics.values()):
        raise RuntimeError("Core ML parity metrics must be finite")
    if metrics["max_abs_error"] > float(thresholds["max_abs_error"]):
        raise RuntimeError("Core ML parity max_abs_error exceeded frozen threshold")
    if metrics["rmse"] > float(thresholds["rmse"]):
        raise RuntimeError("Core ML parity RMSE exceeded frozen threshold")
    if metrics["cosine_similarity"] < float(thresholds["cosine_similarity"]):
        raise RuntimeError("Core ML parity cosine threshold was not met")
    for name in ("reference_norm", "coreml_norm"):
        if abs(metrics[name] - 1.0) > float(thresholds["normalized_cls_norm_tolerance"]):
            raise RuntimeError(f"normalized CLS {name} is outside frozen tolerance")


def _normalized_cls(array: Any) -> list[float]:
    import numpy as np

    values = np.asarray(array, dtype=np.float32)[0, 0].astype(np.float32, copy=False)
    norm = float(np.linalg.norm(values))
    if not math.isfinite(norm) or norm == 0.0:
        raise RuntimeError("last_hidden_state CLS output has invalid norm")
    return [float(value) for value in (values / norm)]


def _frozen_vector(case: dict[str, Any]) -> list[float]:
    try:
        encoded = base64.b64decode(case["vector_f32le_base64"], validate=True)
    except (KeyError, ValueError) as exc:
        raise RuntimeError("committed BGE reference vector encoding is invalid") from exc
    if len(encoded) != 384 * 4 or hashlib.sha256(encoded).hexdigest() != case["vector_sha256_f32le"]:
        raise RuntimeError("committed BGE reference vector fingerprint mismatch")
    return [float(value) for value in struct.unpack("<384f", encoded)]


def validate_model_spec(native: Any) -> None:
    """Prove the saved package retained the bounded dynamic tensor contract."""
    import numpy as np
    from coremltools.proto import FeatureTypes_pb2

    spec = native.get_spec()
    inputs = list(spec.description.input)
    if [value.name for value in inputs] != ["input_ids", "attention_mask", "token_type_ids"]:
        raise RuntimeError("saved Core ML package has unexpected inputs")
    for value in inputs:
        array = value.type.multiArrayType
        if array.dataType != FeatureTypes_pb2.ArrayFeatureType.INT32:
            raise RuntimeError("saved Core ML package input is not int32")
        ranges = [(int(item.lowerBound), int(item.upperBound)) for item in array.shapeRange.sizeRanges]
        if ranges != [(1, 1), (1, 512)]:
            raise RuntimeError("saved Core ML package lost its dynamic 1...512 sequence contract")
    outputs = list(spec.description.output)
    if len(outputs) != 1 or outputs[0].name != "last_hidden_state":
        raise RuntimeError("saved Core ML package has an unexpected output")
    if outputs[0].type.multiArrayType.dataType != FeatureTypes_pb2.ArrayFeatureType.FLOAT32:
        raise RuntimeError("saved Core ML package output is not float32")
    synthetic = {
        "input_ids": np.asarray([[101]], dtype=np.int32),
        "attention_mask": np.asarray([[1]], dtype=np.int32),
        "token_type_ids": np.asarray([[0]], dtype=np.int32),
    }
    predicted = np.asarray(native.predict(synthetic)["last_hidden_state"])
    if predicted.shape != (1, 1, 384) or not np.isfinite(predicted).all():
        raise RuntimeError("saved Core ML package does not execute the minimum dynamic shape")


def qualify_parity(
    fixture: dict[str, Any],
    lock: dict[str, Any],
    reference: Any,
    package: Path,
    *,
    requested_compute_unit: str,
) -> dict[str, Any]:
    """Compare Core ML directly with every frozen provider-runtime vector."""
    import coremltools as ct
    import numpy as np

    compute_units = {
        "cpuOnly": ct.ComputeUnit.CPU_ONLY,
        "cpuAndGPU": ct.ComputeUnit.CPU_AND_GPU,
        "all": ct.ComputeUnit.ALL,
    }
    try:
        native = ct.models.MLModel(str(package), compute_units=compute_units[requested_compute_unit])
    except Exception as exc:
        raise RuntimeError("Core ML runtime cannot load the generated package") from exc
    validate_model_spec(native)
    vectors: dict[str, tuple[list[float], list[float]]] = {}
    results: list[dict[str, Any]] = []
    for case in fixture["cases"]:
        if case.get("refused"):
            continue
        inputs = {
            name: np.asarray([case[name]], dtype=np.int32)
            for name in ("input_ids", "attention_mask", "token_type_ids")
        }
        reference_vector = _frozen_vector(case)
        prediction = native.predict(inputs)
        if "last_hidden_state" not in prediction:
            raise RuntimeError("Core ML output contract lacks last_hidden_state")
        predicted = np.asarray(prediction["last_hidden_state"])
        expected_shape = (1, int(case["input_token_count"]), 384)
        if predicted.shape != expected_shape:
            raise RuntimeError(f"Core ML output shape changed for {case['name']}")
        coreml_vector = _normalized_cls(predicted)
        metrics = _vector_metrics(reference_vector, coreml_vector)
        assert_metrics(metrics, lock["parity_thresholds"])
        vectors[case["name"]] = (reference_vector, coreml_vector)
        results.append({"case": case["name"], **metrics})
    query = vectors.get("unicode-query")
    if query is None:
        raise RuntimeError("public fixture lacks the query required for rank parity")
    document_names = [case["name"] for case in fixture["cases"] if not case.get("refused") and case["task"] == "search_document"]
    rank_checks = 0
    margin = float(lock["parity_thresholds"]["rank_margin"])
    reference_scores = {name: math.fsum(a * b for a, b in zip(query[0], vectors[name][0], strict=True)) for name in document_names}
    coreml_scores = {name: math.fsum(a * b for a, b in zip(query[1], vectors[name][1], strict=True)) for name in document_names}
    for index, left in enumerate(document_names):
        for right in document_names[index + 1:]:
            delta = reference_scores[left] - reference_scores[right]
            if abs(delta) <= margin:
                continue
            rank_checks += 1
            if delta * (coreml_scores[left] - coreml_scores[right]) <= 0:
                raise RuntimeError(f"Core ML rank inversion for {left} versus {right}")
    return {"cases": results, "rank_checks": rank_checks, "rank_margin": margin}


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="new external .mlpackage path")
    parser.add_argument("--compute-unit", choices=["cpuOnly", "cpuAndGPU", "all"], default="all")
    return parser.parse_args()


def main() -> None:
    args = _arguments()
    target, metadata_path = validate_output_path(args.output)
    fixture, lock, reference = load_contract(FIXTURE_PATH, LOCK_PATH)
    verify_canonical_reference(lock)
    installed = validate_toolchain(lock)
    started = time.time()
    conversion = convert_model(fixture, lock, reference, target)
    try:
        parity: dict[str, Any] = {
            "status": "passed",
            **qualify_parity(
                fixture,
                lock,
                reference,
                target,
                requested_compute_unit=args.compute_unit,
            ),
        }
    except BaseException:
        # A package that failed the formal parity gate must not remain beside
        # qualified artifacts where a later provider could select it by path.
        shutil.rmtree(target, ignore_errors=True)
        raise
    metadata = {
        "schema_version": 1,
        "created_at_epoch_seconds": started,
        "package": {"path": str(target), "sha256": conversion["package_sha256"], "bytes": conversion["package_bytes"]},
        "model": fixture["model"],
        "fixture_sha256": _sha256_file(FIXTURE_PATH),
        "toolchain_lock_sha256": _sha256_file(LOCK_PATH),
        "conversion_script_sha256": _sha256_file(Path(__file__).resolve()),
        "toolchain": installed,
        "conversion": lock["conversion"],
        "requested_compute_unit": args.compute_unit,
        "compute_unit_note": (
            "Requested Core ML runtime policy used for parity; it does not prove actual CPU, GPU, "
            "or Neural Engine placement."
        ),
        "parity": parity,
        "offline_only": True,
        "uploads_bytes": 0,
    }
    try:
        _atomic_json(metadata_path, metadata)
    except BaseException:
        shutil.rmtree(target, ignore_errors=True)
        raise
    print(json.dumps({"package": str(target), "metadata": str(metadata_path), "parity": parity["status"]}, sort_keys=True))


if __name__ == "__main__":
    main()
