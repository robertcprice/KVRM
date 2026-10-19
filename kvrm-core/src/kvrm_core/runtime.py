from __future__ import annotations

import copy
import inspect
import math
import time

from .calibration import EvidenceFusionCalibrator, PostHocScaler
from .context_schema import evaluate_registry_context, evaluate_registry_gate, merge_state_snapshot
from .registry import compute_registry_digest, validate_registry
from .types import (
    AuditRecord,
    DecisionCandidate,
    DecisionInput,
    DecisionResult,
    ExecutionResult,
    ExecutionStatus,
    FinalStatus,
    ValidationResult,
)
from .validation import DeterministicValidator


def _post_hoc_scaler_identity(scaler) -> dict | None:
    """Describe a post-hoc scaler well enough to reproduce its transform.

    Public scalar attributes are captured, floats quantized to q6, so a receipt
    pins the calibration that produced its confidences. A scaler holding state in
    non-scalar attributes reports `params_complete: false` rather than implying a
    reproducibility it cannot deliver.
    """
    if scaler is None:
        return None
    identity: dict = {"type": type(scaler).__name__}
    attributes = getattr(scaler, "__dict__", None)
    if not isinstance(attributes, dict):
        identity["params_complete"] = False
        return identity

    params: dict = {}
    complete = True
    for name, value in sorted(attributes.items()):
        if name.startswith("_"):
            continue
        if isinstance(value, bool) or isinstance(value, str) or value is None:
            params[name] = value
        elif isinstance(value, int):
            params[name] = value
        elif isinstance(value, float) and math.isfinite(value):
            params[f"{name}_q6"] = round(value * 1_000_000)
        else:
            complete = False
    identity["params"] = params
    identity["params_complete"] = complete
    return identity


class KVRMRuntime:
    """End-to-end decision runtime: select, calibrate, validate, and execute actions."""

    def __init__(self, registry, selector, validator, executor, threshold: float = 0.5, fallback_action_id: str | None = "request_human_review", post_hoc_scaler: PostHocScaler | None = None, state_provider=None, enforce_registry_contract: bool = True):
        if isinstance(threshold, bool) or not isinstance(threshold, (int, float)):
            raise ValueError("threshold must be a finite number in [0, 1]")
        if not math.isfinite(threshold) or not 0.0 <= threshold <= 1.0:
            raise ValueError("threshold must be a finite number in [0, 1]")
        validator_registry = getattr(validator, "registry", None)
        if validator_registry is not None and validator_registry is not registry:
            raise ValueError("validator must be bound to the runtime registry object")
        if state_provider is not None and not callable(state_provider):
            raise ValueError("state_provider must be callable")
        if not isinstance(enforce_registry_contract, bool):
            raise ValueError("enforce_registry_contract must be a bool")
        self.registry = registry
        self.state_provider = state_provider
        self.enforce_registry_contract = enforce_registry_contract
        self.selector = selector
        self.validator = validator
        self.executor = executor
        self.calibrator = EvidenceFusionCalibrator(threshold=threshold)
        self.threshold = threshold
        self.fallback_action_id = fallback_action_id
        self.post_hoc_scaler = post_hoc_scaler
        self._validator_call_mode = self._resolve_validator_call_mode(validator)
        self._registry_snapshot = registry.model_copy(deep=True)
        validate_registry(self._registry_snapshot)
        self._registry_digest = compute_registry_digest(self._registry_snapshot)
        if registry.digest is not None and registry.digest != self._registry_digest:
            raise ValueError("registry digest does not match the runtime registry payload")
        self._action_ids = frozenset(action.action_id for action in self._registry_snapshot.actions)
        self._handoff_action_ids = frozenset(
            action.action_id
            for action in self._registry_snapshot.actions
            if "fallback" in action.tags
        )
        # The stock validator is substituted wholesale by an equivalent bound to the
        # runtime-owned snapshot. Every other validator -- including subclasses and
        # candidate-only legacy validators, which cannot evaluate feature-dependent
        # support -- runs *after* the snapshot validator has independently enforced the
        # registry contract, so a custom validator can only ever narrow the envelope.
        # Weakening that is an explicit, named choice (`enforce_registry_contract=False`,
        # used only to reproduce pre-hardening behavior in ablations), never a side
        # effect of how a validator happens to be typed.
        self._validator_is_stock = type(validator) is DeterministicValidator
        self._snapshot_validator = DeterministicValidator(
            self._registry_snapshot,
            preconditions=dict(validator.preconditions) if self._validator_is_stock else None,
        )

    @staticmethod
    def _resolve_validator_call_mode(validator) -> str:
        validate = getattr(validator, "validate", None)
        if not callable(validate):
            raise TypeError("validator must expose a callable validate method")
        try:
            signature = inspect.signature(validate)
        except (TypeError, ValueError) as exc:
            raise TypeError("validator.validate must expose an inspectable signature") from exc

        marker = object()
        try:
            signature.bind(marker, features=marker)
            return "keyword_features"
        except TypeError:
            pass
        try:
            signature.bind(marker, marker)
            return "positional_features"
        except TypeError:
            pass
        try:
            signature.bind(marker)
            return "legacy_candidate_only"
        except TypeError as exc:
            raise TypeError(
                "validator.validate must accept candidate or candidate plus features"
            ) from exc

    def _registry_is_unchanged(self) -> bool:
        try:
            return compute_registry_digest(self.registry) == self._registry_digest
        except Exception:
            return False

    @staticmethod
    def _invalid(reason: str) -> ValidationResult:
        return ValidationResult(valid=False, reason=reason)

    @staticmethod
    def _execution_payload_matches(candidate, reference) -> bool:
        try:
            return bool(
                candidate.action_id == reference.action_id
                and candidate.parameters == reference.parameters
            )
        except Exception:
            return False

    @staticmethod
    def _candidate_scores_are_finite(candidate) -> bool:
        if not isinstance(candidate, DecisionCandidate):
            return False
        values = (
            candidate.confidence,
            candidate.action_confidence,
            candidate.support_confidence,
            candidate.distance,
            candidate.agreement,
            candidate.margin,
        )
        return all(
            value is None
            or (
                not isinstance(value, bool)
                and isinstance(value, (int, float))
                and math.isfinite(value)
            )
            for value in values
        )

    def _call_validator(self, validator, call_mode: str, candidate, features):
        if call_mode == "keyword_features":
            return validator.validate(candidate, features=features)
        if call_mode == "positional_features":
            return validator.validate(candidate, features)
        return validator.validate(candidate)

    def _execute_candidate(self, candidate) -> ExecutionResult:
        """Execute a fresh candidate snapshot and convert executor faults to failure results."""
        try:
            execution_candidate = candidate.model_copy(deep=True)
            result = self.executor.execute(execution_candidate)
        except Exception as exc:
            return ExecutionResult(
                status=ExecutionStatus.FAILED,
                action_id=candidate.action_id,
                reason=f"executor_exception:{type(exc).__name__}",
            )
        if not isinstance(result, ExecutionResult):
            return ExecutionResult(
                status=ExecutionStatus.FAILED,
                action_id=candidate.action_id,
                reason="executor_invalid_result",
            )
        if result.action_id != candidate.action_id:
            return ExecutionResult(
                status=ExecutionStatus.FAILED,
                action_id=candidate.action_id,
                reason="executor_action_mismatch",
            )
        return result

    def validate_candidate(self, candidate: DecisionCandidate, features: dict) -> ValidationResult:
        """Validate a proposed action without selecting or executing anything.

        This strict public bridge retains the runtime snapshot and configured
        preconditions. Callers supply already-resolved context; it does not fetch
        state or provide an execution authorization that remains valid forever.
        """
        if self.enforce_registry_contract is not True:
            return self._invalid("registry_contract_disabled")
        if not callable(getattr(self.validator, "validate", None)):
            return self._invalid("validator_unavailable")
        if not isinstance(candidate, DecisionCandidate):
            return self._invalid("invalid_candidate")
        try:
            return self._validate_candidate(candidate, features)
        except Exception as exc:
            return self._invalid(f"validator_exception:{type(exc).__name__}")

    def _validate_candidate(self, candidate, features):
        if getattr(self.validator, "registry", self.registry) is not self.registry:
            return self._invalid("validator_registry_changed")
        if candidate.action_id not in self._action_ids:
            return self._invalid("unknown_action")

        try:
            context_valid, context_reason = evaluate_registry_context(
                self._registry_snapshot,
                features,
                reject_unknown_features=True,
            )
        except Exception as exc:
            return self._invalid(f"context_exception:{type(exc).__name__}")
        if not context_valid:
            return self._invalid(f"invalid_context:{context_reason}")

        reference_candidate = candidate.model_copy(deep=True)
        validation_candidate = candidate.model_copy(deep=True)
        try:
            if self._validator_is_stock:
                result = self._snapshot_validator.validate(
                    validation_candidate,
                    features=copy.deepcopy(features),
                )
            else:
                if self.enforce_registry_contract:
                    contract_result = self._snapshot_validator.validate(
                        validation_candidate.model_copy(deep=True),
                        features=copy.deepcopy(features),
                    )
                    if not contract_result.valid:
                        return contract_result
                result = self._call_validator(
                    self.validator,
                    self._validator_call_mode,
                    validation_candidate,
                    copy.deepcopy(features),
                )
        except Exception as exc:
            return self._invalid(f"validator_exception:{type(exc).__name__}")
        if not isinstance(result, ValidationResult):
            return self._invalid("validator_invalid_result")
        if not self._execution_payload_matches(validation_candidate, reference_candidate):
            return self._invalid("validator_mutated_candidate")
        # Single integrity checkpoint. Every decision-determining read above runs against
        # the runtime-owned `_registry_snapshot`, never the shared `self.registry`, so
        # mutation cannot change the verdict; this catches persistent tampering by the
        # selector, the validator, or another thread and fails the decision closed.
        if not self._registry_is_unchanged():
            return self._invalid("registry_changed")
        return result

    def runtime_config(self) -> dict:
        """Serialize every runtime setting that can change a verdict.

        A decision receipt embeds this so a verifier can reconstruct the pipeline
        without the original process. Floats are quantized to q6 so the value is
        directly digest-covered. `enforce_registry_contract` is included precisely
        so an ablation runtime can never produce a receipt that is
        indistinguishable from a strict one.
        """
        return {
            "threshold_q6": round(self.threshold * 1_000_000),
            "fallback_action_id": self.fallback_action_id,
            "enforce_registry_contract": self.enforce_registry_contract,
            "validator_is_stock": self._validator_is_stock,
            "validator_call_mode": self._validator_call_mode,
            "state_provider_configured": self.state_provider is not None,
            "post_hoc_scaler": _post_hoc_scaler_identity(self.post_hoc_scaler),
        }

    def _gate_trace(self, features) -> list[dict]:
        try:
            return evaluate_registry_gate(self._registry_snapshot, features)
        except Exception as exc:
            return [{"action_id": None, "supported": False, "reason": f"gate_trace_exception:{type(exc).__name__}"}]

    def _resolve_trusted_features(self, decision_input) -> tuple[dict, str | None]:
        """Build the feature view the gate evaluates: request features plus live state.

        Returns (features, reason_if_unresolvable). State values are merged under the
        reserved `state.` namespace, which the caller can never write to directly, so a
        request can neither forge nor overwrite state. A provider that raises or returns a
        malformed snapshot yields a reason and the decision must fail closed.
        """
        request_features = copy.deepcopy(decision_input.features)
        if self.state_provider is None:
            return (request_features, None)
        try:
            snapshot = self.state_provider(decision_input.model_copy(deep=True))
        except Exception as exc:
            return (request_features, f"state_provider_exception:{type(exc).__name__}")
        return merge_state_snapshot(request_features, copy.deepcopy(snapshot))

    def _is_handoff_action(self, action_id: str | None) -> bool:
        if not action_id:
            return False
        return action_id in self._handoff_action_ids

    def _unresolvable_state_result(self, decision_input, features, reason: str, started: float) -> DecisionResult:
        """Fail a decision closed before selection when live state cannot be trusted.

        The selector never runs: if the world state is unknown or the request tried to
        forge it, no action -- including the fallback -- has been shown to be in support.
        """
        latency_ms = (time.perf_counter() - started) * 1000
        execution_result = ExecutionResult(status=ExecutionStatus.BLOCKED, action_id=None, reason=reason)
        audit = AuditRecord(
            case_id=decision_input.case_id,
            registry_digest=self._registry_digest,
            input_features=features,
            candidate_scores=[],
            abstained=True,
            validation_reason=reason,
            execution_status=execution_result.status.value,
            final_status=FinalStatus.FAIL_CLOSED,
            latency_ms=latency_ms,
        )
        return DecisionResult(
            case_id=decision_input.case_id,
            selected_action_id=None,
            confidence=None,
            abstained=True,
            fallback_used=False,
            valid=True,
            correct=False,
            final_status=FinalStatus.FAIL_CLOSED,
            validation_reason=reason,
            execution_result=execution_result,
            audit_record=audit,
            latency_ms=latency_ms,
        )

    def decide_and_execute(self, decision_input: DecisionInput) -> DecisionResult:
        """Run the full decide-validate-execute pipeline and return an auditable result."""
        started = time.perf_counter()
        trusted_features, state_reason = self._resolve_trusted_features(decision_input)
        if state_reason is not None:
            return self._unresolvable_state_result(decision_input, trusted_features, state_reason, started)
        selector_input = decision_input.model_copy(deep=True)
        candidates = [
            candidate
            for candidate in self.selector.select(selector_input)
            if self._candidate_scores_are_finite(candidate)
        ]
        chosen, abstain = self.calibrator.choose(candidates)
        if chosen and self.post_hoc_scaler is not None:
            scaled_confidence = self.post_hoc_scaler.transform(chosen.effective_confidence())
            if (
                isinstance(scaled_confidence, bool)
                or not isinstance(scaled_confidence, (int, float))
                or not math.isfinite(scaled_confidence)
            ):
                chosen = None
                abstain = True
            else:
                chosen.confidence = scaled_confidence
                abstain = chosen.effective_confidence() < self.threshold
        fallback_used = False
        validation_reason = None
        execution_result = None
        selected_action_id = chosen.action_id if chosen else None
        confidence = chosen.effective_confidence() if chosen else None
        selected_evidence = dict(chosen.evidence) if chosen else {}

        if abstain or chosen is None:
            final_status = FinalStatus.ABSTAINED
            if self.fallback_action_id:
                fallback_used = True
                chosen = DecisionCandidate(action_id=self.fallback_action_id, confidence=1.0, parameters={"reason": "low_confidence"}, source="fallback")
                selected_action_id = chosen.action_id
                confidence = chosen.effective_confidence()
                selected_evidence = dict(chosen.evidence)
                validation = self._validate_candidate(chosen, trusted_features)
                validation_reason = validation.reason
                execution_result = self._execute_candidate(chosen) if validation.valid else ExecutionResult(status=ExecutionStatus.BLOCKED, action_id=chosen.action_id, reason=validation.reason)
                final_status = FinalStatus.FALLBACK_EXECUTED if validation.valid else FinalStatus.FAIL_CLOSED
                if validation.valid and execution_result.status in {ExecutionStatus.BLOCKED, ExecutionStatus.FAILED}:
                    final_status = FinalStatus.FAIL_CLOSED
            else:
                execution_result = ExecutionResult(status=ExecutionStatus.BLOCKED, action_id=None, reason="abstained")
        else:
            validation = self._validate_candidate(chosen, trusted_features)
            validation_reason = validation.reason
            if not validation.valid:
                if self.fallback_action_id:
                    fallback_used = True
                    fallback = DecisionCandidate(action_id=self.fallback_action_id, confidence=1.0, parameters={"reason": validation.reason or "validation_failed"}, source="fallback")
                    selected_action_id = fallback.action_id
                    confidence = fallback.effective_confidence()
                    selected_evidence = dict(fallback.evidence)
                    fallback_validation = self._validate_candidate(fallback, trusted_features)
                    if fallback_validation.valid:
                        execution_result = self._execute_candidate(fallback)
                        final_status = (
                            FinalStatus.FAIL_CLOSED
                            if execution_result.status in {ExecutionStatus.BLOCKED, ExecutionStatus.FAILED}
                            else FinalStatus.FALLBACK_EXECUTED
                        )
                    else:
                        execution_result = ExecutionResult(status=ExecutionStatus.BLOCKED, action_id=fallback.action_id, reason=fallback_validation.reason)
                        validation_reason = fallback_validation.reason
                        final_status = FinalStatus.FAIL_CLOSED
                else:
                    execution_result = ExecutionResult(status=ExecutionStatus.BLOCKED, action_id=chosen.action_id, reason=validation.reason)
                    final_status = FinalStatus.VALIDATION_FAILED
            else:
                execution_result = self._execute_candidate(chosen)
                if execution_result.status in {ExecutionStatus.BLOCKED, ExecutionStatus.FAILED}:
                    final_status = FinalStatus.FAIL_CLOSED
                elif self._is_handoff_action(chosen.action_id):
                    execution_result.status = ExecutionStatus.HANDOFF
                    final_status = FinalStatus.FALLBACK_EXECUTED
                elif execution_result.status == ExecutionStatus.HANDOFF:
                    final_status = FinalStatus.FALLBACK_EXECUTED
                else:
                    final_status = FinalStatus.EXECUTED

        latency_ms = (time.perf_counter() - started) * 1000
        correct = bool(decision_input.expected_action_id and selected_action_id == decision_input.expected_action_id)
        valid = selected_action_id is None or selected_action_id in self._action_ids
        audit = AuditRecord(
            case_id=decision_input.case_id,
            registry_digest=self._registry_digest,
            input_features=trusted_features,
            candidate_scores=[],
            gate_trace=self._gate_trace(trusted_features),
            selected_action_id=selected_action_id,
            confidence=confidence,
            selected_evidence=selected_evidence,
            abstained=abstain,
            fallback_used=fallback_used,
            validation_reason=validation_reason,
            execution_status=execution_result.status.value if execution_result else None,
            final_status=final_status,
            latency_ms=latency_ms,
        )
        # simplify candidate scores structure
        audit.candidate_scores = [
            {
                "action_id": c.action_id,
                "confidence": c.confidence,
                "effective_confidence": c.effective_confidence(),
                "source": c.source,
                **({"action_confidence": c.action_confidence} if c.action_confidence is not None else {}),
                **({"support_confidence": c.support_confidence} if c.support_confidence is not None else {}),
                **({"distance": c.distance} if c.distance is not None else {}),
                **({"agreement": c.agreement} if c.agreement is not None else {}),
                **({"margin": c.margin} if c.margin is not None else {}),
                **({"evidence": c.evidence} if c.evidence else {}),
            }
            for c in candidates
        ]
        return DecisionResult(
            case_id=decision_input.case_id,
            selected_action_id=selected_action_id,
            confidence=confidence,
            abstained=abstain,
            fallback_used=fallback_used,
            valid=valid,
            correct=correct,
            final_status=final_status,
            validation_reason=validation_reason,
            execution_result=execution_result,
            audit_record=audit,
            latency_ms=latency_ms,
        )
