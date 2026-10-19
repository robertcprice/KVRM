"""Decision receipts: portable, self-certifying evidence for a single decision.

A receipt is not a log line. A log says what happened; a receipt lets someone who
was not there, and who does not trust the issuer, **re-derive** it. Anyone holding
the receipt and the registry it names can recompute the gate over the recorded
features and confirm that those inputs, under that registry, could only have
produced that verdict.

See `docs/specs/DECISION_RECEIPT_SPEC.md`. Two properties do the work:

- The gate is a pure function of (registry, features) over booleans and
  comparisons -- no float arithmetic -- so it replays exactly on any machine.
- Every score is stored as a q6 fixed-point integer, never a raw float, so the
  digest covers values that survive a round trip through JSON.

What a receipt proves is *consistency*, not authenticity: it shows the recorded
inputs entail the recorded verdict. It does not show the inputs were true. That
requires signatures (reserved) and a trusted state provider.
"""

from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime, timezone
from typing import Any

from .context_schema import evaluate_registry_gate, split_state_features
from .registry import compute_registry_digest
from .types import DecisionResult, RegistrySpec


RECEIPT_VERSION = "0.1"
RECEIPT_ID_PREFIX = "kvrx-"
Q6 = 1_000_000

#: Exactly the fields covered by `receipt_id`. Order is irrelevant (the canonical
#: form sorts keys) but membership is normative.
IN_DIGEST = (
    "receipt_version",
    "decision",
    "state_snapshot",
    "registry",
    "runtime_config",
    "candidates",
    "gate_trace",
    "verdict",
    "execution",
)

EXCLUDED_FROM_DIGEST = ("produced_by", "signatures", "anchors")

#: Verification outcomes, in the order a verifier should prefer to report them.
PASS = "PASS"
FAIL_INTEGRITY = "FAIL_INTEGRITY"
FAIL_REPLAY = "FAIL_REPLAY"
VERIFY_PARTIAL = "VERIFY_PARTIAL"


class ReceiptError(ValueError):
    """Raised when a receipt cannot be built from the given decision."""


def quantize_q6(value: float | int | None) -> int | None:
    """Convert a score to fixed-point q6, rejecting values a digest cannot pin."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ReceiptError(f"cannot quantize non-numeric score: {value!r}")
    if not math.isfinite(value):
        raise ReceiptError("cannot quantize NaN or Infinity into a receipt")
    return round(value * Q6)


def canonical_json(value: Any) -> str:
    """Serialize to the one byte-for-byte form every verifier must agree on."""
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"))


def canonical_sha256(value: Any) -> str:
    """Lowercase hex SHA-256 of a value's canonical serialization."""
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def compute_receipt_id(core: dict) -> str:
    """Derive the self-certifying receipt id from its digest-covered core."""
    return RECEIPT_ID_PREFIX + canonical_sha256(core)


def build_receipt(
    result: DecisionResult,
    *,
    registry: RegistrySpec,
    runtime_config: dict,
    produced_by: str | None = None,
    state_provider: dict | None = None,
    requested_at: str | None = None,
) -> dict:
    """Build a decision receipt from a completed decision.

    `state_provider` carries provenance for the live state (name, version,
    fetched_at); the state values themselves are recovered from the decision's own
    merged feature view, so they are always exactly what the gate evaluated.
    """
    audit = result.audit_record
    request_features, state_features = split_state_features(audit.input_features)

    core: dict[str, Any] = {
        "receipt_version": RECEIPT_VERSION,
        "decision": {
            "case_id": result.case_id,
            "requested_at": requested_at or _utc_now(),
            "input_features": request_features,
        },
        "registry": {
            "registry_name": registry.registry_name,
            "version": registry.version,
            "digest": f"sha256:{registry.digest or compute_registry_digest(registry)}",
        },
        "runtime_config": dict(runtime_config),
        "candidates": [_candidate_entry(entry) for entry in audit.candidate_scores],
        "gate_trace": _gate_trace_block(audit.gate_trace),
        "verdict": {
            "final_status": _status_value(result.final_status),
            "selected_action_id": result.selected_action_id,
            "abstained": bool(result.abstained),
            "fallback_used": bool(result.fallback_used),
            "confidence_q6": quantize_q6(result.confidence),
            "validation_reason": result.validation_reason,
        },
        "execution": _execution_block(result),
    }
    core["runtime_config"]["config_digest"] = f"sha256:{canonical_sha256(runtime_config)}"

    if state_features:
        qualified = {f"state.{name}": value for name, value in state_features.items()}
        snapshot: dict[str, Any] = dict(state_provider or {})
        snapshot["state"] = qualified
        snapshot["state_digest"] = f"sha256:{canonical_sha256(qualified)}"
        core["state_snapshot"] = snapshot

    receipt = dict(core)
    receipt["receipt_id"] = compute_receipt_id(core)
    receipt["produced_by"] = produced_by or "kvrm-core/0.1.0"
    receipt["signatures"] = []
    receipt["anchors"] = []
    receipt["canonical"] = {
        "serializer": "kvrm-receipt-0.1",
        "float_quantization": "q6",
        "in_digest": list(IN_DIGEST),
        "excluded_from_digest": list(EXCLUDED_FROM_DIGEST),
    }
    return receipt


def verify_receipt(receipt: dict, registry: RegistrySpec) -> dict:
    """Verify a receipt against the registry it names.

    Three checks run without any runtime: the receipt is internally consistent
    (`receipt_id` re-derives), it names the registry supplied, and the gate replays
    to the same per-action verdicts. Passing all three is reported as
    `VERIFY_PARTIAL` -- deliberately, because the selector's float-valued scoring
    has not been re-run, and claiming `PASS` for a check that was never performed
    is exactly the overclaim this format exists to prevent.
    """
    checks: list[dict[str, Any]] = []

    if not isinstance(receipt, dict):
        return _report(FAIL_INTEGRITY, checks, "receipt is not an object")
    if receipt.get("receipt_version") != RECEIPT_VERSION:
        return _report(
            FAIL_INTEGRITY, checks, f"unsupported receipt_version: {receipt.get('receipt_version')!r}"
        )

    core = {field: receipt[field] for field in IN_DIGEST if field in receipt}
    expected_id = compute_receipt_id(core)
    recorded_id = receipt.get("receipt_id")
    checks.append({"check": "receipt_id", "passed": recorded_id == expected_id})
    if recorded_id != expected_id:
        return _report(FAIL_INTEGRITY, checks, "receipt_id does not match its digest-covered core")

    recorded_registry = receipt.get("registry") or {}
    actual_digest = f"sha256:{registry.digest or compute_registry_digest(registry)}"
    registry_matches = recorded_registry.get("digest") == actual_digest
    checks.append({"check": "registry_digest", "passed": registry_matches})
    if not registry_matches:
        return _report(FAIL_INTEGRITY, checks, "receipt was issued against a different registry")

    features = dict(receipt.get("decision", {}).get("input_features") or {})
    state_block = (receipt.get("state_snapshot") or {}).get("state") or {}
    features.update(state_block)

    replayed = _gate_trace_block(evaluate_registry_gate(registry, features))
    recorded_gate = receipt.get("gate_trace") or {"status": "empty", "evaluated": []}
    gate_matches = replayed == recorded_gate
    checks.append({"check": "gate_replay", "passed": gate_matches})
    if not gate_matches:
        return _report(
            FAIL_REPLAY,
            checks,
            "gate re-evaluation disagrees with the recorded trace",
            mismatches=_gate_mismatches(recorded_gate, replayed),
        )

    return _report(
        VERIFY_PARTIAL,
        checks,
        "integrity, registry binding, and gate replay verified; "
        "selector scores were not re-derived",
    )


def _report(verdict: str, checks: list, detail: str, mismatches: list | None = None) -> dict:
    return {
        "verdict": verdict,
        "checks": checks,
        "detail": detail,
        "mismatches": mismatches or [],
    }


def _gate_mismatches(recorded: dict, replayed: dict) -> list[dict]:
    recorded_by_action = {entry.get("action_id"): entry for entry in recorded.get("evaluated", [])}
    replayed_by_action = {entry.get("action_id"): entry for entry in replayed.get("evaluated", [])}
    mismatches = []
    for action_id in sorted(set(recorded_by_action) | set(replayed_by_action), key=lambda a: (a is None, a)):
        if recorded_by_action.get(action_id) != replayed_by_action.get(action_id):
            mismatches.append(
                {
                    "action_id": action_id,
                    "recorded": recorded_by_action.get(action_id),
                    "replayed": replayed_by_action.get(action_id),
                }
            )
    return mismatches


def _gate_trace_block(entries: list[dict]) -> dict:
    evaluated = [
        {
            "action_id": entry.get("action_id"),
            "passed": bool(entry.get("supported")),
            **({"reason": entry["reason"]} if entry.get("reason") is not None else {}),
        }
        for entry in entries
    ]
    blocked = sum(1 for entry in evaluated if not entry["passed"])
    return {
        "status": "empty" if not evaluated else ("passed" if blocked < len(evaluated) else "all_blocked"),
        "filtered_count": blocked,
        "evaluated": evaluated,
    }


def _candidate_entry(entry: dict) -> dict:
    quantized: dict[str, Any] = {
        "action_id": entry.get("action_id"),
        "source": entry.get("source"),
    }
    for field in ("confidence", "effective_confidence", "action_confidence", "support_confidence", "distance", "agreement", "margin"):
        if entry.get(field) is not None:
            quantized[f"{field}_q6"] = quantize_q6(entry[field])
    return quantized


def _execution_block(result: DecisionResult) -> dict:
    execution = result.execution_result
    if execution is None:
        return {"status": None, "output_hash": None, "reason": None}
    return {
        "status": _status_value(execution.status),
        # The output is hashed, never embedded: a receipt must be shareable with an
        # auditor who is not cleared to see the payload the action produced.
        "output_hash": f"sha256:{canonical_sha256(execution.output)}" if execution.output else None,
        "reason": execution.reason,
    }


def _status_value(status: Any) -> Any:
    return status.value if hasattr(status, "value") else status


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
