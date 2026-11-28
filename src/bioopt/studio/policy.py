"""Versioned, bounded policies for Inter DS proposal decisions."""
from __future__ import annotations

import json
import math
from typing import Any


POLICY_VERSIONS = {"G0", "G1"}
_MAX_PROFILE_ITEMS = 10


def normalize_profile_summary(value: Any) -> list[dict[str, Any]] | None:
    """Validate a trusted, compact profiler summary supplied by the experiment."""
    if value is None:
        return None
    if not isinstance(value, list) or len(value) > _MAX_PROFILE_ITEMS:
        raise ValueError(f"profile_summary must contain at most {_MAX_PROFILE_ITEMS} entries")

    normalized = []
    required = {"file", "function", "total_seconds", "self_seconds"}
    for index, item in enumerate(value):
        if not isinstance(item, dict) or set(item) != required:
            raise ValueError(
                f"profile_summary[{index}] must contain exactly {', '.join(sorted(required))}"
            )
        for field in ("file", "function"):
            text = item[field]
            if not isinstance(text, str) or not text.strip() or "\0" in text or len(text) > 240:
                raise ValueError(f"profile_summary[{index}].{field} must be a short nonempty string")
        times = {}
        for field in ("total_seconds", "self_seconds"):
            number = item[field]
            if type(number) not in (int, float) or not math.isfinite(number) or number < 0:
                raise ValueError(f"profile_summary[{index}].{field} must be finite and nonnegative")
            times[field] = float(number)
        if times["self_seconds"] > times["total_seconds"]:
            raise ValueError(f"profile_summary[{index}].self_seconds cannot exceed total_seconds")
        normalized.append({
            "file": item["file"].strip(),
            "function": item["function"].strip(),
            **times,
        })
    return normalized


def policy_guidance(
    version: str,
    history: list[dict[str, Any]],
) -> tuple[str | None, dict[str, Any]]:
    """Return G1's decision guidance only after a measured, verified no-gain run."""
    if version not in POLICY_VERSIONS:
        raise ValueError(f"policy_version must be one of {', '.join(sorted(POLICY_VERSIONS))}")
    if version == "G0":
        return None, {"policy_version": "G0", "policy_triggered": False}

    comparison = next((
        item for item in reversed(history)
        if isinstance(item, dict) and item.get("kind") == "last_comparison"
    ), None)
    summary = (comparison or {}).get("summary") or {}
    speedup = summary.get("median_paired_speedup") if isinstance(summary, dict) else None
    # A paired receipt reaches either final status only after every verifier passes.
    receipt_status = (comparison or {}).get("receipt_status")
    if (receipt_status not in {"pass", "performance_failed"}
            or type(speedup) not in (int, float)
            or not math.isfinite(speedup)
            or speedup > 1.0):
        return None, {
            "policy_version": "G1",
            "policy_triggered": False,
        }

    evidence = {
        "previous_round": comparison.get("round"),
        "measured_paired_speedup": float(speedup),
        "receipt_status": receipt_status,
        "verification_status": "pass",
    }
    guidance = """

Inter DS policy G1 (profile-guided response to a verified no-gain result):
The preceding candidate passed the scientific-output verifier but its measured median paired end-to-end speedup was at most 1.0. Use the supplied profiler summary as trusted measurement evidence. Inspect the corresponding code paths and choose at most one defensible source-level change that addresses a measured remaining cost. Do not infer a profile result from source code or invent measurements. If no supplied profile entry supports a useful target, or the target is already addressed, return `changed: false` and explain the evidence gap in `hypothesis`. Preserve the declared scientific behavior and benchmark contract.

G1 trigger evidence (data):
""" + json.dumps(evidence, ensure_ascii=False, sort_keys=True)
    return guidance, {
        "policy_version": "G1",
        "policy_triggered": True,
        "policy_trigger_evidence": evidence,
    }
