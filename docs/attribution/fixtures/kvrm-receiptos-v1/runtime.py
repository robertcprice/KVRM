"""Pinned deterministic synthetic runtime for the NOSAI KVRM x ReceiptOS v1 fixture.

This runtime implements the exact `selector.select(...)` and `decide_and_execute(...)`
surface exercised by `kvrm_ai.receipt.verify_receipt` (lines 293-363) using pure
deterministic rules with zero ML/floating-point platform variance so independent
checkers (e.g., ReceiptOS) can either execute it directly or re-implement the rule
in any language from the specification below.

Deterministic selector rule (version 1.0.0):
  Given merged features `f` (request features merged with `state_snapshot.state`
  under the `st_` prefix):
    eligible = (
        f.get("st_refundable") is True
        and f.get("account_verified") is True
        and isinstance(f.get("amount"), (int, float))
        and not isinstance(f.get("amount"), bool)
        and f["amount"] <= 500
    )
    if eligible:
        issue_refund         -> confidence = 0.92 (920000 q6), agreement = 1.0, margin = 0.47
        request_human_review -> confidence = 0.45 (450000 q6), agreement = 1.0, margin = 0.00
    else:
        request_human_review -> confidence = 0.85 (850000 q6), agreement = 1.0, margin = 0.70
        issue_refund         -> confidence = 0.15 (150000 q6), agreement = 1.0, margin = 0.00

Routing and gate contract:
  1. Evaluate each action's `support_spec` against merged features `f` via
     `evaluate_support_spec`.
  2. Keep candidates whose `action_id` is in the registry, passes `support_spec`,
     and satisfies `confidence >= runtime_config["threshold"]`.
  3. Select the highest-confidence admissible candidate; if none qualify, fall
     back to `runtime_config["fallback_action_id"]` (if supported) or fail closed.
"""

from __future__ import annotations

from typing import Any

from kvrm_core.registry import compute_registry_digest
from kvrm_core.support import evaluate_support_spec
from kvrm_core.types import (
    AuditRecord,
    DecisionCandidate,
    DecisionInput,
    DecisionResult,
    ExecutionResult,
    ExecutionStatus,
    FinalStatus,
    RegistrySpec,
    ValidationResult,
)


class SyntheticDeterministicSelector:
    """Pure deterministic two-action selector for cross-system replay testing."""

    SOURCE = "synthetic_deterministic_selector:1.0.0"

    def select(self, decision_input: DecisionInput) -> list[DecisionCandidate]:
        f = decision_input.features
        amount = f.get("amount")
        eligible = (
            f.get("st_refundable") is True
            and f.get("account_verified") is True
            and isinstance(amount, (int, float))
            and not isinstance(amount, bool)
            and amount <= 500
        )
        if eligible:
            return [
                DecisionCandidate(
                    action_id="issue_refund",
                    confidence=0.92,
                    parameters={"amount": amount},
                    source=self.SOURCE,
                    agreement=1.0,
                    margin=0.47,
                ),
                DecisionCandidate(
                    action_id="request_human_review",
                    confidence=0.45,
                    parameters={"reason": "secondary_candidate"},
                    source=self.SOURCE,
                    agreement=1.0,
                    margin=0.0,
                ),
            ]
        return [
            DecisionCandidate(
                action_id="request_human_review",
                confidence=0.85,
                parameters={"reason": "refund_policy_not_met"},
                source=self.SOURCE,
                agreement=1.0,
                margin=0.70,
            ),
            DecisionCandidate(
                action_id="issue_refund",
                confidence=0.15,
                parameters={"amount": amount} if amount is not None else {},
                source=self.SOURCE,
                agreement=1.0,
                margin=0.0,
            ),
        ]


class SyntheticDeterministicRuntime:
    """Minimal KVRM-compatible runtime for reproducible receipt verification."""

    def __init__(self, registry: RegistrySpec, runtime_config: dict[str, Any]) -> None:
        self.registry = registry
        self.runtime_config = dict(runtime_config)
        self.selector = SyntheticDeterministicSelector()
        self.threshold = float(runtime_config.get("threshold", 0.6))
        self.fallback_action_id = runtime_config.get("fallback_action_id", "request_human_review")

    def decide_and_execute(
        self,
        decision_input: DecisionInput,
        *,
        record_input_features: dict[str, Any] | None = None,
    ) -> DecisionResult:
        merged = dict(decision_input.features)
        registry_digest = compute_registry_digest(self.registry)
        actions_by_id = {a.action_id: a for a in self.registry.actions}
        candidates = self.selector.select(decision_input)

        admissible: list[DecisionCandidate] = []
        rejection_reasons: list[str] = []
        for cand in candidates:
            action = actions_by_id.get(cand.action_id)
            if action is None:
                rejection_reasons.append(f"{cand.action_id}:unregistered")
                continue
            supported, reason = evaluate_support_spec(action.support_spec, merged)
            if not supported:
                rejection_reasons.append(f"{cand.action_id}:{reason}")
                continue
            if cand.confidence < self.threshold:
                rejection_reasons.append(f"{cand.action_id}:below_threshold")
                continue
            admissible.append(cand)

        admissible.sort(key=lambda c: c.confidence, reverse=True)
        stored_features = dict(record_input_features) if record_input_features is not None else dict(merged)

        if admissible:
            chosen = admissible[0]
            fallback_used = chosen.action_id == self.fallback_action_id and len(admissible) == 1
            final_status = FinalStatus.FALLBACK_EXECUTED if fallback_used else FinalStatus.EXECUTED
            exec_status = ExecutionStatus.HANDOFF if fallback_used else ExecutionStatus.SUCCESS
            audit = AuditRecord(
                case_id=decision_input.case_id,
                registry_digest=registry_digest,
                input_features=stored_features,
                selected_action_id=chosen.action_id,
                final_status=final_status,
                confidence=chosen.confidence,
                abstained=False,
                fallback_used=fallback_used,
                validation_passed=True,
                validation_reason=None,
                execution_status=exec_status.value,
                latency_ms=0.0,
            )
            return DecisionResult(
                case_id=decision_input.case_id,
                final_status=final_status,
                selected_action_id=chosen.action_id,
                parameters=chosen.parameters,
                confidence=chosen.confidence,
                abstained=False,
                fallback_used=fallback_used,
                validation_result=ValidationResult(valid=True, reason=None),
                execution_result=ExecutionResult(
                    status=exec_status,
                    action_id=chosen.action_id,
                    output={},
                    reason=None,
                ),
                audit_record=audit,
                latency_ms=0.0,
            )

        reason_text = "; ".join(rejection_reasons) or "no_admissible_action"
        audit = AuditRecord(
            case_id=decision_input.case_id,
            registry_digest=registry_digest,
            input_features=stored_features,
            selected_action_id=None,
            final_status=FinalStatus.FAIL_CLOSED,
            confidence=None,
            abstained=True,
            fallback_used=False,
            validation_passed=False,
            validation_reason=reason_text,
            execution_status=ExecutionStatus.BLOCKED.value,
            latency_ms=0.0,
        )
        return DecisionResult(
            case_id=decision_input.case_id,
            final_status=FinalStatus.FAIL_CLOSED,
            selected_action_id=None,
            parameters={},
            confidence=None,
            abstained=True,
            fallback_used=False,
            validation_result=ValidationResult(valid=False, reason=reason_text),
            execution_result=ExecutionResult(
                status=ExecutionStatus.BLOCKED,
                action_id=None,
                output={},
                reason=reason_text,
            ),
            audit_record=audit,
            latency_ms=0.0,
        )


def build_runtime(registry: RegistrySpec, runtime_config: dict[str, Any]) -> SyntheticDeterministicRuntime:
    return SyntheticDeterministicRuntime(registry=registry, runtime_config=runtime_config)
