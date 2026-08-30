from __future__ import annotations

import pytest

from pfi.resources import HostState, ResourceAdmissionError, admit


DECLARATION = {
    "resource_class": "local_model",
    "max_batch_input_bytes": 1_000,
    "estimated_model_bytes": 100,
    "estimated_peak_item_bytes": 20,
}

LIMITS = {
    "max_declared_peak_bytes": 1_000,
    "memory_reserve_bytes": 100,
}


def test_cold_model_admission_still_charges_model_item_and_reserve() -> None:
    with pytest.raises(ResourceAdmissionError, match="below required safety budget"):
        admit(
            DECLARATION,
            input_bytes=1,
            profile="interactive",
            limits=LIMITS,
            host=HostState(available_memory_bytes=150),
        )


def test_resident_worker_admission_charges_only_item_and_reserve() -> None:
    admission = admit(
        DECLARATION,
        input_bytes=1,
        profile="interactive",
        limits=LIMITS,
        host=HostState(available_memory_bytes=150),
        resident_model=True,
    )
    assert admission["declared_peak_bytes"] == 120
    assert admission["admission_peak_bytes"] == 20
    assert admission["model_bytes_charged"] == 0
    assert admission["resident_worker_reuse"] is True


def test_resident_worker_still_requires_item_peak_and_reserve() -> None:
    with pytest.raises(ResourceAdmissionError, match="below required safety budget"):
        admit(
            DECLARATION,
            input_bytes=1,
            profile="interactive",
            limits=LIMITS,
            host=HostState(available_memory_bytes=119),
            resident_model=True,
        )
