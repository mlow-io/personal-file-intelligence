from __future__ import annotations

from typing import Any


def consensus_result(request: dict[str, Any]) -> dict[str, Any]:
    inputs = request.get("evidence_inputs", [])
    decisions = [
        {
            "kind": item.get("kind"), "artifact_id": item.get("artifact_id"),
            "decision": item.get("payload", {}).get("decision"),
            "unsafe_score": item.get("payload", {}).get("unsafe_score"),
        }
        for item in inputs
    ]
    usable = [item["decision"] for item in decisions if item["decision"] in {"safe", "unsafe"}]
    agreed = len(usable) == len(decisions) and len(set(usable)) == 1 and len(usable) >= 2
    decision = usable[0] if agreed else "ambiguous"
    confidence_values = []
    for item in inputs:
        value = item.get("payload", {}).get("confidence")
        if value is not None:
            confidence_values.append(float(value))
    confidence = min(confidence_values) if agreed and confidence_values else (1.0 if agreed else None)
    return {
        "schema_version": 1,
        "status": "completed" if agreed else "ambiguous", "confidence": confidence,
        "model": "independent-local-agreement", "version": "1",
        "payload": {
            "decision": decision, "agreement_required": True, "inputs": decisions,
            "confidence": confidence,
        },
        "privacy": {"scope": "local", "bytes_uploaded": 0},
    }
