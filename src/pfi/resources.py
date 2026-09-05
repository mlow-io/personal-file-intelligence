from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from typing import Any


RESOURCE_CLASSES = {
    "catalog", "disk_stream", "image_decode", "local_model",
    "native_ane", "db_writer", "external_review", "cloud_api",
}

PROFILES: dict[str, dict[str, int]] = {
    "interactive": {
        "max_queue_items": 8,
        "max_queue_bytes": 64 * 1024 * 1024,
        "max_item_input_bytes": 256 * 1024 * 1024,
        "max_declared_peak_bytes": 4 * 1024 * 1024 * 1024,
        "memory_reserve_bytes": 2 * 1024 * 1024 * 1024,
    },
    "balanced": {
        "max_queue_items": 32,
        "max_queue_bytes": 256 * 1024 * 1024,
        "max_item_input_bytes": 512 * 1024 * 1024,
        "max_declared_peak_bytes": 8 * 1024 * 1024 * 1024,
        "memory_reserve_bytes": 1536 * 1024 * 1024,
    },
    "overnight": {
        "max_queue_items": 64,
        "max_queue_bytes": 512 * 1024 * 1024,
        "max_item_input_bytes": 1024 * 1024 * 1024,
        "max_declared_peak_bytes": 12 * 1024 * 1024 * 1024,
        "memory_reserve_bytes": 1024 * 1024 * 1024,
    },
}


class ResourceAdmissionError(ValueError):
    def __init__(self, message: str, *, retryable: bool) -> None:
        super().__init__(message)
        self.retryable = retryable


@dataclass(frozen=True)
class HostState:
    available_memory_bytes: int
    thermal_state: str = "nominal"
    low_power: bool = False


def default_resources(adapter: str) -> dict[str, Any]:
    resource_class = {
        "builtin-text": "disk_stream",
        "builtin-media": "image_decode",
        "builtin-sensitive-consensus": "local_model",
        "external-agent": "external_review",
        "cloud-json": "cloud_api",
        "persistent-jsonl": "local_model",
    }.get(adapter, "local_model")
    return {
        "resource_class": resource_class,
        "supports_batch": adapter == "persistent-jsonl",
        "max_batch_items": 1 if adapter != "persistent-jsonl" else 16,
        "max_batch_input_bytes": 64 * 1024 * 1024,
        "estimated_model_bytes": 0,
        "estimated_peak_item_bytes": 64 * 1024 * 1024 if resource_class in {"local_model", "image_decode"} else 8 * 1024 * 1024,
        "checkpoint_granularity": "item",
        "exclusive_resources": ["gpu-heavy"] if resource_class in {"local_model", "native_ane"} else [],
        "privacy": "external" if resource_class == "external_review" else "local",
    }


def normalize_resources(adapter: str, supplied: dict[str, Any] | None) -> dict[str, Any]:
    declaration = {**default_resources(adapter), **(supplied or {})}
    if declaration["resource_class"] not in RESOURCE_CLASSES:
        raise ValueError(f"unknown resource class: {declaration['resource_class']}")
    for field in (
        "max_batch_items", "max_batch_input_bytes", "estimated_model_bytes",
        "estimated_peak_item_bytes",
    ):
        value = int(declaration[field])
        if value < (1 if field.startswith("max_") else 0):
            raise ValueError(f"provider resource {field} is outside its valid range")
        declaration[field] = value
    if declaration["max_batch_items"] > 1024:
        raise ValueError("provider max_batch_items cannot exceed 1024")
    if declaration["max_batch_input_bytes"] > 4 * 1024 * 1024 * 1024:
        raise ValueError("provider max_batch_input_bytes cannot exceed 4 GiB")
    exclusive = declaration.get("exclusive_resources", [])
    if not isinstance(exclusive, list) or not all(isinstance(value, str) for value in exclusive):
        raise ValueError("exclusive_resources must be a string list")
    declaration["supports_batch"] = bool(declaration.get("supports_batch", False))
    return declaration


def _available_memory() -> int:
    override = os.environ.get("PFI_TEST_AVAILABLE_MEMORY_BYTES")
    if override is not None:
        return max(0, int(override))
    try:
        completed = subprocess.run(
            ["/usr/bin/vm_stat"], capture_output=True, text=True, timeout=2, check=True
        )
        page_size = 4096
        available_pages = 0
        for line in completed.stdout.splitlines():
            if "page size of" in line:
                page_size = int(line.split("page size of", 1)[1].split("bytes", 1)[0].strip())
            if line.startswith(("Pages free:", "Pages inactive:", "Pages speculative:")):
                available_pages += int(line.rsplit(":", 1)[1].strip().rstrip("."))
        if available_pages:
            return available_pages * page_size
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    total = int(os.sysconf("SC_PAGE_SIZE")) * int(os.sysconf("SC_PHYS_PAGES"))
    return total // 4


def probe_host() -> HostState:
    return HostState(
        available_memory_bytes=_available_memory(),
        thermal_state=os.environ.get("PFI_TEST_THERMAL_STATE", "nominal"),
        low_power=os.environ.get("PFI_TEST_LOW_POWER", "0") == "1",
    )


def admit(
    declaration: dict[str, Any],
    *,
    input_bytes: int,
    profile: str,
    limits: dict[str, int] | None = None,
    host: HostState | None = None,
    resident_model: bool = False,
) -> dict[str, Any]:
    if profile not in PROFILES:
        raise ValueError(f"unknown resource profile: {profile}")
    budget = {**PROFILES[profile], **(limits or {})}
    if input_bytes > min(budget["max_item_input_bytes"], declaration["max_batch_input_bytes"]):
        raise ResourceAdmissionError(
            f"input bytes {input_bytes} exceed the active item/provider byte ceiling", retryable=False
        )
    declared_peak = declaration["estimated_model_bytes"] + declaration["estimated_peak_item_bytes"]
    if declared_peak > budget["max_declared_peak_bytes"]:
        raise ResourceAdmissionError(
            f"declared peak {declared_peak} exceeds profile ceiling {budget['max_declared_peak_bytes']}",
            retryable=False,
        )
    current = host or probe_host()
    if current.thermal_state not in {"nominal", "fair"}:
        raise ResourceAdmissionError(
            f"host thermal state is {current.thermal_state}; admission paused", retryable=True
        )
    if current.low_power and profile == "interactive" and declaration["resource_class"] in {"local_model", "native_ane"}:
        raise ResourceAdmissionError("heavy local work paused by low-power policy", retryable=True)
    model_bytes_charged = 0 if resident_model else declaration["estimated_model_bytes"]
    admission_peak = model_bytes_charged + declaration["estimated_peak_item_bytes"]
    required = admission_peak + budget["memory_reserve_bytes"]
    if required > current.available_memory_bytes:
        raise ResourceAdmissionError(
            f"available memory {current.available_memory_bytes} is below required safety budget {required}",
            retryable=True,
        )
    return {
        "profile": profile,
        "resource_class": declaration["resource_class"],
        "input_bytes": input_bytes,
        "declared_peak_bytes": declared_peak,
        "admission_peak_bytes": admission_peak,
        "model_bytes_charged": model_bytes_charged,
        "resident_worker_reuse": resident_model,
        "available_memory_bytes": current.available_memory_bytes,
        "memory_reserve_bytes": budget["memory_reserve_bytes"],
    }
