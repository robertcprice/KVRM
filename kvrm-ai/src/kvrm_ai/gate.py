"""The platform gate: agent proposes a tool call, the engine decides.

The gate is the product primitive. An agent (or caller) proposes an action
from the registry with parameters; the gate runs the full fail-closed
pipeline using public kvrm-core APIs and returns an allow/block verdict
with replayable evidence:

1. support gate — the proposed action's envelope against merged features
   (request + `st_` state snapshot)
2. confidence gate — selector ensemble + calibrator; no confident candidate
   means abstain (fail closed)
3. validation gate — `DeterministicValidator` against the action's
   parameters schema, support spec, and preconditions

Execution happens outside the decision model (the MCP gateway / caller
executes on `allowed`). The receipt records the decision; `verify` replays it.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any

from kvrm_core.registry import compute_registry_digest
from kvrm_core.support import evaluate_support_spec
from kvrm_core.types import DecisionCandidate, DecisionInput, ValidationResult

from .receipt import (
    IN_DIGEST,
    RECEIPT_PREFIX,
    RECEIPT_VERSION,
    STATE_PREFIX,
    build_gate_trace,
    canonical_json,
    hash_json,
    merge_state,
    quantize,
)

GATE_ALLOWED = "allowed"
GATE_BLOCKED = "blocked"
GATE_ABSTAINED = "abstained"

FINAL_STATUS_ALLOWED = "allowed"
FINAL_STATUS_BLOCKED = "blocked"
FINAL_STATUS_ABSTAINED = "abstained"


class GateError(ValueError):
    """Invalid gate invocation (unknown action, bad parameters)."""


@dataclass
class GatedDecision:
    """Verdict of a single gated tool call, plus the evidence to build a receipt."""

    case_id: str
    action_id: str
    status: str
    reason: str | None = None
    support_passed: bool = False
    support_reason: str | None = None
    confidence_met: bool = False
    confidence_q6: int | None = None
    validation_reason: str | None = None
    parameters: dict[str, Any] | None = None
    merged_features: dict[str, Any] = field(default_factory=dict)
    candidate_scores: list[dict[str, Any]] = field(default_factory=list)
    gate_trace: dict[str, Any] = field(default_factory=dict)
    state_snapshot: dict[str, Any] | None = None
    runtime_config: dict[str, Any] = field(default_factory=dict)

    @property
    def allowed(self) -> bool:
        return self.status == GATE_ALLOWED


def _candidate_scores(candidates: list[DecisionCandidate]) -> list[dict[str, Any]]:
    scores = []
    for candidate in candidates:
        entry: dict[str, Any] = {"action_id": candidate.action_id, "source": candidate.source}
        if candidate.confidence is not None:
            entry["confidence_q6"] = quantize(candidate.confidence)
        eff = candidate.effective_confidence()
        if eff is not None:
            entry["effective_confidence_q6"] = quantize(eff)
        for key in ("agreement", "margin"):
            value = getattr(candidate, key)
            if value is not None:
                entry[f"{key}_q6"] = quantize(value)
        scores.append(entry)
    return scores


def _runtime_config_of(runtime: Any) -> dict[str, Any]:
    return {
        "threshold": getattr(runtime, "threshold", 0.60),
        "fallback_action_id": getattr(runtime, "fallback_action_id", None),
        "calibrator": {"name": type(runtime.calibrator).__name__},
    }


def gate_tool_call(
    runtime: Any,
    *,
    case_id: str,
    features: dict[str, Any],
    action_id: str,
    parameters: dict[str, Any] | None = None,
    state_snapshot: dict[str, Any] | None = None,
    require_confidence: bool = True,
) -> GatedDecision:
    """Gate one proposed tool call through the fail-closed pipeline.

    Returns a `GatedDecision`; never raises for a rejected call. Raises
    `GateError` only for invalid invocations (unknown action or request features
    using the reserved state namespace).
    """
    for feature in features:
        if isinstance(feature, str) and feature.startswith(STATE_PREFIX):
            raise GateError(f"reserved state feature in request: {feature!r}; use state_snapshot")
    merged = merge_state(features, state_snapshot)
    gate_trace = build_gate_trace(runtime.registry, merged)
    runtime_config = _runtime_config_of(runtime)
    threshold = runtime_config["threshold"]

    actions = {action.action_id: action for action in runtime.registry.actions}
    if action_id not in actions:
        raise GateError(f"action {action_id!r} not in registry {runtime.registry.registry_name!r}")
    action = actions[action_id]

    decision = GatedDecision(
        case_id=case_id,
        action_id=action_id,
        status=GATE_BLOCKED,
        parameters=deepcopy(parameters or {}),
        merged_features=merged,
        gate_trace=gate_trace,
        state_snapshot=deepcopy(state_snapshot),
        runtime_config=runtime_config,
    )

    # Never silently substitute a fresh validator: that drops configured
    # preconditions and the runtime's registry-snapshot integrity checks.
    validate_candidate = getattr(runtime, "validate_candidate", None)
    if getattr(runtime, "enforce_registry_contract", None) is not True:
        decision.validation_reason = "registry_contract_disabled"
    elif not callable(validate_candidate):
        decision.validation_reason = "runtime_validation_unavailable"
    if decision.validation_reason:
        decision.reason = f"validation_failed:{decision.validation_reason}"
        return decision

    # 1. support gate
    passed, reason = evaluate_support_spec(action.support_spec, merged)
    decision.support_passed = bool(passed)
    decision.support_reason = reason
    if not passed:
        decision.reason = f"unsupported_features:{reason}"
        return decision

    # 2. confidence gate
    candidates = runtime.selector.select(DecisionInput(case_id=case_id, features=merged))
    decision.candidate_scores = _candidate_scores(candidates)
    chosen, abstain = runtime.calibrator.choose(candidates)
    confidence = chosen.effective_confidence() if chosen else None
    decision.confidence_q6 = quantize(confidence) if confidence is not None else None
    decision.confidence_met = (
        not abstain and chosen is not None and confidence is not None and confidence >= threshold
    )
    if require_confidence and not decision.confidence_met:
        decision.status = GATE_ABSTAINED
        decision.reason = "low_confidence"
        return decision

    # 3. validation gate
    candidate = DecisionCandidate(
        action_id=action_id,
        confidence=confidence or threshold,
        parameters=decision.parameters,
        source="proposed",
    )
    try:
        validation = validate_candidate(candidate, merged)
    except Exception as exc:
        validation = ValidationResult(valid=False, reason=f"validator_exception:{type(exc).__name__}")
    if not isinstance(validation, ValidationResult):
        validation = ValidationResult(valid=False, reason="validator_invalid_result")
    if not validation.valid:
        decision.status = GATE_BLOCKED
        decision.reason = f"validation_failed:{validation.reason}"
        decision.validation_reason = validation.reason
        return decision

    decision.status = GATE_ALLOWED
    return decision


def gate_to_receipt(
    gated: GatedDecision,
    registry: Any,
    *,
    produced_by: str | None = None,
) -> dict[str, Any]:
    """Build a receipt (spec §3) from a GatedDecision."""
    registry_digest = compute_registry_digest(registry)

    config = dict(gated.runtime_config)
    config["config_digest"] = hash_json({k: v for k, v in config.items() if k != "config_digest"})

    receipt = {
        "receipt_version": RECEIPT_VERSION,
        "decision": {
            "case_id": gated.case_id,
            "requested_at": None,
            "input_features": {
                k: v for k, v in gated.merged_features.items() if not k.startswith("st_")
            },
            "proposed_action": gated.action_id,
            "proposed_parameters": gated.parameters,
        },
        "state_snapshot": gated.state_snapshot,
        "registry": {
            "registry_name": registry.registry_name,
            "version": registry.version,
            "digest": registry_digest,
        },
        "runtime_config": config,
        "candidates": gated.candidate_scores,
        "gate_trace": gated.gate_trace,
        "verdict": {
            "status": gated.status,
            "action_id": gated.action_id,
            "allowed": gated.allowed,
            "support_passed": gated.support_passed,
            "confidence_met": gated.confidence_met,
            "confidence_q6": gated.confidence_q6,
            "validation_reason": gated.validation_reason,
            "reason": gated.reason,
        },
        "execution": {
            "status": "pending" if gated.allowed else "not_executed",
            "output_hash": None,
            "reason": None if gated.allowed else gated.reason,
        },
        "signatures": [],
        "anchors": [],
    }

    receipt["receipt_id"] = RECEIPT_PREFIX + hash_json(
        {k: receipt[k] for k in IN_DIGEST if receipt.get(k) is not None}
    )
    if produced_by:
        receipt["produced_by"] = produced_by
    receipt["canonical"] = {
        "serializer": f"kvrm-ai-receipt-{RECEIPT_VERSION}",
        "float_quantization": "q6",
        "in_digest": IN_DIGEST,
        "excluded_from_digest": ["produced_by", "signatures", "anchors", "canonical"],
    }
    return receipt
