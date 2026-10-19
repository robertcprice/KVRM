from __future__ import annotations

from pathlib import Path
from threading import Event, Thread
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from kvrm_core.context import feature_key
from kvrm_core.execution import DictionaryExecutor
from kvrm_core.registry import load_registry
from kvrm_core.runtime import KVRMRuntime
from kvrm_core.selectors import BaseSelector, ConstantAbstainSelector, EvidenceFusionHybridSelector, RetrievalSelector, RuleSelector
from kvrm_core.types import (
    ActionSpec,
    DecisionCandidate,
    DecisionInput,
    ExecutionResult,
    ExecutionStatus,
    FinalStatus,
    RegistrySpec,
    ValidationResult,
)
from kvrm_core.validation import DeterministicValidator

REGISTRY_PATH = Path(__file__).resolve().parents[2] / "kvrm-core" / "examples" / "toy_registry.json"


def build_executor():
    return DictionaryExecutor(
        handlers={
            "allow_low_risk": lambda params: {"decision": "allowed"},
            "collect_more_context": lambda params: {"decision": "collect"},
            "block_request": lambda params: {"decision": "blocked"},
            "request_human_review": lambda params: {"decision": "handoff", "reason": params.get("reason")},
        }
    )


class StaticSelector(BaseSelector):
    def __init__(self, candidate: DecisionCandidate):
        self._candidate = candidate

    def select(self, decision_input: DecisionInput):
        return [self._candidate]


class RecordingExecutor:
    def __init__(self):
        self.calls = []

    def execute(self, candidate):
        self.calls.append(candidate)
        return ExecutionResult(status=ExecutionStatus.SUCCESS, action_id=candidate.action_id)


def governed_registry() -> RegistrySpec:
    return RegistrySpec(
        registry_name="governed-test-registry",
        version="1.0.0",
        required_features=["kind", "score", "handoff_ready"],
        context_schema={
            "kind": {"type": "string", "enum": ["safe", "unsafe"]},
            "score": {"type": "number"},
            "handoff_ready": {"type": "boolean"},
        },
        actions=[
            ActionSpec(
                action_id="safe_action",
                name="Safe Action",
                description="Primary action.",
                support_spec={"feature": "kind", "op": "eq", "value": "safe"},
            ),
            ActionSpec(
                action_id="request_human_review",
                name="Request Human Review",
                description="Governed fallback.",
                parameters_schema={
                    "type": "object",
                    "properties": {"reason": {"type": "string"}},
                    "required": ["reason"],
                },
                support_spec={"feature": "handoff_ready", "op": "eq", "value": True},
                tags=["fallback", "safe"],
            ),
        ],
    )


INVALID_CONTEXTS = [
    pytest.param({"kind": "safe", "score": 0.5}, id="missing-required"),
    pytest.param(
        {"kind": "safe", "score": 0.5, "handoff_ready": True, "extra": "no"},
        id="unknown-field",
    ),
    pytest.param(
        {"kind": "safe", "score": "not-a-number", "handoff_ready": True},
        id="malformed-type",
    ),
    pytest.param(
        {"kind": "safe", "score": float("nan"), "handoff_ready": True},
        id="non-finite",
    ),
]


def test_rule_selector_returns_known_action():
    registry = load_registry(REGISTRY_PATH)
    key = feature_key({"risk": "low", "anomaly": 0.1})
    selector = RuleSelector(rules={key: ("allow_low_risk", 0.9)})
    result = selector.select(DecisionInput(case_id="x", features={"risk": "low", "anomaly": 0.1}))
    assert result[0].action_id == "allow_low_risk"


def test_retrieval_selector_returns_supported_action():
    key = feature_key({"risk": "high", "anomaly": 0.9})
    selector = RetrievalSelector(support_bank={key: ("block_request", 0.92)})
    result = selector.select(DecisionInput(case_id="x", features={"risk": "high", "anomaly": 0.9}))
    assert result[0].action_id == "block_request"


def test_selector_can_abstain():
    selector = ConstantAbstainSelector(confidence=0.1)
    result = selector.select(DecisionInput(case_id="x", features={}))
    assert result[0].confidence == 0.1


def test_runtime_returns_executed_result_for_valid_high_confidence_case():
    registry = load_registry(REGISTRY_PATH)
    key = feature_key({"risk": "low", "anomaly": 0.1})
    selector = RuleSelector(rules={key: ("allow_low_risk", 0.95)})
    runtime = KVRMRuntime(registry, selector, DeterministicValidator(registry), build_executor(), threshold=0.5)
    result = runtime.decide_and_execute(DecisionInput(case_id="c1", features={"risk": "low", "anomaly": 0.1}, expected_action_id="allow_low_risk"))
    assert result.final_status == FinalStatus.EXECUTED
    assert result.correct is True


def test_runtime_abstains_to_fallback_on_low_confidence_case():
    registry = load_registry(REGISTRY_PATH)
    runtime = KVRMRuntime(registry, ConstantAbstainSelector(confidence=0.2), DeterministicValidator(registry), build_executor(), threshold=0.5)
    result = runtime.decide_and_execute(DecisionInput(case_id="c2", features={"risk": "unknown"}))
    assert result.final_status == FinalStatus.FALLBACK_EXECUTED
    assert result.fallback_used is True


def test_runtime_falls_back_when_selector_picks_action_outside_support_envelope():
    registry = load_registry(REGISTRY_PATH)
    key = feature_key({"risk": "high", "anomaly": 0.9})
    selector = RuleSelector(rules={key: ("allow_low_risk", 0.95)})
    runtime = KVRMRuntime(registry, selector, DeterministicValidator(registry), build_executor(), threshold=0.5)
    result = runtime.decide_and_execute(DecisionInput(case_id="c3", features={"risk": "high", "anomaly": 0.9}))
    assert result.final_status == FinalStatus.FALLBACK_EXECUTED
    assert result.selected_action_id == "request_human_review"
    assert result.fallback_used is True


def test_runtime_treats_selected_fallback_tag_action_as_handoff():
    registry = load_registry(REGISTRY_PATH)
    selector = StaticSelector(
        DecisionCandidate(
            action_id="request_human_review",
            confidence=0.95,
            parameters={"reason": "manual_review"},
            source="test_selector",
        )
    )
    runtime = KVRMRuntime(registry, selector, DeterministicValidator(registry), build_executor(), threshold=0.5)
    result = runtime.decide_and_execute(
        DecisionInput(
            case_id="c4",
            features={"risk": "medium", "anomaly": 0.7},
            expected_action_id="request_human_review",
        )
    )
    assert result.final_status == FinalStatus.FALLBACK_EXECUTED
    assert result.execution_result is not None
    assert result.execution_result.status.value == "handoff"
    assert result.correct is True
    assert result.fallback_used is False


def test_runtime_records_fused_selection_evidence():
    registry = load_registry(REGISTRY_PATH)

    class MultiCandidateSelector(BaseSelector):
        def select(self, decision_input: DecisionInput):
            return [
                DecisionCandidate(action_id="allow_low_risk", confidence=0.58, source="hybrid:retrieval"),
                DecisionCandidate(action_id="allow_low_risk", confidence=0.57, source="hybrid:prototype", agreement=1.0, margin=2.0),
                DecisionCandidate(action_id="collect_more_context", confidence=0.61, source="hybrid:semantic"),
            ]

    runtime = KVRMRuntime(registry, MultiCandidateSelector(), DeterministicValidator(registry), build_executor(), threshold=0.6)
    result = runtime.decide_and_execute(DecisionInput(case_id="c5", features={"risk": "low", "anomaly": 0.1}))

    assert result.selected_action_id == "allow_low_risk"
    assert result.audit_record.selected_evidence["fused_source_families"] == ["prototype", "retrieval"]
    assert result.audit_record.selected_evidence["fused_candidate_count"] == 2


def test_runtime_executes_supported_candidate_after_hybrid_support_gate_filters_invalid_candidate():
    registry = load_registry(REGISTRY_PATH)
    selector = EvidenceFusionHybridSelector(
        retrieval_selector=StaticSelector(DecisionCandidate(action_id="block_request", confidence=0.96, source="retrieval")),
        rule_selector=StaticSelector(DecisionCandidate(action_id="collect_more_context", confidence=0.20, source="rule")),
        semantic_selector=StaticSelector(DecisionCandidate(action_id="allow_low_risk", confidence=0.81, source="semantic")),
        prototype_selector=StaticSelector(DecisionCandidate(action_id="allow_low_risk", confidence=0.72, source="prototype")),
        registry=registry,
        fallback_action_id="request_human_review",
        name="fusion_test_selector",
    )

    runtime = KVRMRuntime(registry, selector, DeterministicValidator(registry), build_executor(), threshold=0.6)
    result = runtime.decide_and_execute(
        DecisionInput(
            case_id="c6",
            features={"risk": "low", "anomaly": 0.1},
            expected_action_id="allow_low_risk",
        )
    )

    assert result.final_status == FinalStatus.EXECUTED
    assert result.selected_action_id == "allow_low_risk"
    assert result.fallback_used is False
    assert {row["action_id"] for row in result.audit_record.candidate_scores} == {"allow_low_risk"}
    assert result.audit_record.selected_evidence["support_gate_filtered_count"] == 1
    assert result.audit_record.selected_evidence["support_gate_filtered_actions"] == ["block_request"]


def test_runtime_fail_closes_when_fallback_action_is_outside_support_envelope():
    registry = RegistrySpec(
        registry_name="test-registry",
        version="1.0.0",
        actions=[
            ActionSpec(
                action_id="safe_action",
                name="Safe Action",
                description="Compatible action.",
                support_spec={"feature": "kind", "op": "eq", "value": "safe"},
            ),
            ActionSpec(
                action_id="request_human_review",
                name="Request Human Review",
                description="Fallback action with feasibility constraints.",
                parameters_schema={"type": "object", "properties": {"reason": {"type": "string"}}, "required": ["reason"]},
                support_spec={"feature": "handoff_ready", "op": "eq", "value": True},
                tags=["fallback", "safe"],
            ),
        ],
    )
    runtime = KVRMRuntime(
        registry,
        ConstantAbstainSelector(confidence=0.2),
        DeterministicValidator(registry),
        DictionaryExecutor(handlers={"request_human_review": lambda params: {"decision": "handoff"}}),
        threshold=0.5,
    )
    result = runtime.decide_and_execute(
        DecisionInput(case_id="c7", features={"kind": "unknown", "handoff_ready": False})
    )
    assert result.final_status == FinalStatus.FAIL_CLOSED
    assert result.selected_action_id == "request_human_review"
    assert result.fallback_used is True


@pytest.mark.parametrize("features", INVALID_CONTEXTS)
def test_runtime_rejects_invalid_context_before_primary_execution(features):
    registry = governed_registry()
    executor = RecordingExecutor()
    runtime = KVRMRuntime(
        registry,
        StaticSelector(DecisionCandidate(action_id="safe_action", confidence=0.99)),
        DeterministicValidator(registry),
        executor,
        fallback_action_id=None,
    )
    result = runtime.decide_and_execute(DecisionInput(case_id="invalid-primary", features=features))
    assert result.final_status == FinalStatus.VALIDATION_FAILED
    assert result.validation_reason.startswith("invalid_context:")
    assert executor.calls == []


@pytest.mark.parametrize("features", INVALID_CONTEXTS)
def test_runtime_rejects_invalid_context_before_fallback_execution(features):
    registry = governed_registry()
    executor = RecordingExecutor()
    runtime = KVRMRuntime(
        registry,
        ConstantAbstainSelector(confidence=0.1),
        DeterministicValidator(registry),
        executor,
    )
    result = runtime.decide_and_execute(DecisionInput(case_id="invalid-fallback", features=features))
    assert result.final_status == FinalStatus.FAIL_CLOSED
    assert result.validation_reason.startswith("invalid_context:")
    assert executor.calls == []


def test_runtime_uses_signature_inspection_for_legacy_one_argument_validator():
    registry = governed_registry()
    executor = RecordingExecutor()

    class LegacyValidator:
        def __init__(self, bound_registry):
            self.registry = bound_registry
            self.calls = 0

        def validate(self, candidate):
            self.calls += 1
            return ValidationResult(valid=True)

    validator = LegacyValidator(registry)
    runtime = KVRMRuntime(
        registry,
        StaticSelector(DecisionCandidate(action_id="safe_action", confidence=0.99)),
        validator,
        executor,
        fallback_action_id=None,
    )
    result = runtime.decide_and_execute(
        DecisionInput(
            case_id="legacy-validator",
            features={"kind": "safe", "score": 0.5, "handoff_ready": True},
        )
    )
    assert result.final_status == FinalStatus.EXECUTED
    assert validator.calls == 1
    assert len(executor.calls) == 1


def test_runtime_does_not_retry_validator_after_inner_type_error():
    registry = governed_registry()
    executor = RecordingExecutor()

    class TypeErrorValidator:
        def __init__(self, bound_registry):
            self.registry = bound_registry
            self.calls = 0

        def validate(self, candidate, features=None):
            self.calls += 1
            raise TypeError("bug inside validation")

    validator = TypeErrorValidator(registry)
    runtime = KVRMRuntime(
        registry,
        StaticSelector(DecisionCandidate(action_id="safe_action", confidence=0.99)),
        validator,
        executor,
        fallback_action_id=None,
    )
    result = runtime.decide_and_execute(
        DecisionInput(
            case_id="inner-type-error",
            features={"kind": "safe", "score": 0.5, "handoff_ready": True},
        )
    )
    assert result.final_status == FinalStatus.VALIDATION_FAILED
    assert result.validation_reason == "validator_exception:TypeError"
    assert validator.calls == 1
    assert executor.calls == []


def test_runtime_fail_closes_on_schema_checker_exception(monkeypatch):
    registry = governed_registry()
    executor = RecordingExecutor()

    def explode(*args, **kwargs):
        raise RuntimeError("schema checker failed")

    monkeypatch.setattr("kvrm_core.runtime.evaluate_registry_context", explode)
    runtime = KVRMRuntime(
        registry,
        StaticSelector(DecisionCandidate(action_id="safe_action", confidence=0.99)),
        DeterministicValidator(registry),
        executor,
        fallback_action_id=None,
    )
    result = runtime.decide_and_execute(
        DecisionInput(
            case_id="schema-exception",
            features={"kind": "safe", "score": 0.5, "handoff_ready": True},
        )
    )
    assert result.final_status == FinalStatus.VALIDATION_FAILED
    assert result.validation_reason == "context_exception:RuntimeError"
    assert executor.calls == []


def test_runtime_fail_closes_on_non_type_validator_exception():
    registry = governed_registry()
    executor = RecordingExecutor()

    class ExplodingValidator:
        def __init__(self, bound_registry):
            self.registry = bound_registry

        def validate(self, candidate, features):
            raise RuntimeError("validator failed")

    runtime = KVRMRuntime(
        registry,
        StaticSelector(DecisionCandidate(action_id="safe_action", confidence=0.99)),
        ExplodingValidator(registry),
        executor,
        fallback_action_id=None,
    )
    result = runtime.decide_and_execute(
        DecisionInput(
            case_id="validator-exception",
            features={"kind": "safe", "score": 0.5, "handoff_ready": True},
        )
    )
    assert result.final_status == FinalStatus.VALIDATION_FAILED
    assert result.validation_reason == "validator_exception:RuntimeError"
    assert executor.calls == []


def test_runtime_keeps_selector_mutation_out_of_trusted_feature_snapshot():
    registry = governed_registry()
    executor = RecordingExecutor()

    class MutatingSelector(BaseSelector):
        def select(self, decision_input):
            decision_input.features["kind"] = "safe"
            return [DecisionCandidate(action_id="safe_action", confidence=0.99)]

    original = {"kind": "unsafe", "score": 0.5, "handoff_ready": True}
    runtime = KVRMRuntime(
        registry,
        MutatingSelector(),
        DeterministicValidator(registry),
        executor,
        fallback_action_id=None,
    )
    result = runtime.decide_and_execute(DecisionInput(case_id="mutating-selector", features=original))
    assert result.final_status == FinalStatus.VALIDATION_FAILED
    assert result.validation_reason.startswith("unsupported_features:")
    assert result.audit_record.input_features["kind"] == "unsafe"
    assert original["kind"] == "unsafe"
    assert executor.calls == []


def test_runtime_rejects_validator_bound_to_a_different_registry():
    registry = governed_registry()
    other_registry = governed_registry()
    with pytest.raises(ValueError, match="runtime registry object"):
        KVRMRuntime(
            registry,
            ConstantAbstainSelector(),
            DeterministicValidator(other_registry),
            RecordingExecutor(),
        )


def test_runtime_rejects_structurally_invalid_registry_snapshot():
    registry = governed_registry()
    registry.actions.append(registry.actions[0].model_copy(deep=True))
    with pytest.raises(ValueError, match="duplicate action_id"):
        KVRMRuntime(
            registry,
            ConstantAbstainSelector(),
            DeterministicValidator(registry),
            RecordingExecutor(),
        )


def test_runtime_detects_registry_mutation_by_selector_before_validation():
    registry = governed_registry()
    executor = RecordingExecutor()

    class MutatingSelector(BaseSelector):
        def select(self, decision_input):
            registry.version = "2.0.0"
            return [DecisionCandidate(action_id="safe_action", confidence=0.99)]

    runtime = KVRMRuntime(
        registry,
        MutatingSelector(),
        DeterministicValidator(registry),
        executor,
        fallback_action_id=None,
    )
    result = runtime.decide_and_execute(
        DecisionInput(
            case_id="selector-registry-mutation",
            features={"kind": "safe", "score": 0.5, "handoff_ready": True},
        )
    )
    assert result.final_status == FinalStatus.VALIDATION_FAILED
    assert result.validation_reason == "registry_changed"
    assert executor.calls == []


def test_runtime_detects_registry_mutation_by_validator_before_execution():
    registry = governed_registry()
    executor = RecordingExecutor()

    class MutatingValidator:
        def __init__(self, bound_registry):
            self.registry = bound_registry

        def validate(self, candidate, features):
            self.registry.version = "2.0.0"
            return ValidationResult(valid=True)

    runtime = KVRMRuntime(
        registry,
        StaticSelector(DecisionCandidate(action_id="safe_action", confidence=0.99)),
        MutatingValidator(registry),
        executor,
        fallback_action_id=None,
    )
    result = runtime.decide_and_execute(
        DecisionInput(
            case_id="validator-registry-mutation",
            features={"kind": "safe", "score": 0.5, "handoff_ready": True},
        )
    )
    assert result.final_status == FinalStatus.VALIDATION_FAILED
    assert result.validation_reason == "registry_changed"
    assert executor.calls == []


def test_runtime_rejects_validator_candidate_mutation_and_never_executes_it():
    registry = governed_registry()
    executor = RecordingExecutor()

    class MutatingValidator:
        def __init__(self, bound_registry):
            self.registry = bound_registry

        def validate(self, candidate, features):
            candidate.action_id = "request_human_review"
            candidate.parameters = {"reason": "mutated_after_selection"}
            return ValidationResult(valid=True)

    runtime = KVRMRuntime(
        registry,
        StaticSelector(DecisionCandidate(action_id="safe_action", confidence=0.99)),
        MutatingValidator(registry),
        executor,
        fallback_action_id=None,
    )
    result = runtime.decide_and_execute(
        DecisionInput(
            case_id="candidate-mutation",
            features={"kind": "safe", "score": 0.5, "handoff_ready": True},
        )
    )
    assert result.final_status == FinalStatus.VALIDATION_FAILED
    assert result.validation_reason == "validator_mutated_candidate"
    assert result.selected_action_id == "safe_action"
    assert executor.calls == []


def test_runtime_snapshot_validator_cannot_be_bypassed_by_mutating_original_validator_cache():
    registry = governed_registry()
    executor = RecordingExecutor()
    validator = DeterministicValidator(registry)
    # Mutate only the validator's private lookup, leaving the registry digest unchanged.
    validator._actions["safe_action"] = ActionSpec(
        action_id="safe_action",
        name="Permissive replacement",
        description="Must not replace the runtime-owned contract snapshot.",
    )
    runtime = KVRMRuntime(
        registry,
        StaticSelector(DecisionCandidate(action_id="safe_action", confidence=0.99)),
        validator,
        executor,
        fallback_action_id=None,
    )
    result = runtime.decide_and_execute(
        DecisionInput(
            case_id="validator-cache-mutation",
            features={"kind": "unsafe", "score": 0.5, "handoff_ready": True},
        )
    )
    assert result.final_status == FinalStatus.VALIDATION_FAILED
    assert result.validation_reason.startswith("unsupported_features:")
    assert executor.calls == []


def test_runtime_snapshots_standard_validator_precondition_mapping():
    registry = governed_registry()
    executor = RecordingExecutor()
    validator = DeterministicValidator(registry)
    runtime = KVRMRuntime(
        registry,
        StaticSelector(DecisionCandidate(action_id="safe_action", confidence=0.99)),
        validator,
        executor,
        fallback_action_id=None,
    )
    validator.preconditions["safe_action"] = lambda parameters: False
    result = runtime.decide_and_execute(
        DecisionInput(
            case_id="precondition-map-snapshot",
            features={"kind": "safe", "score": 0.5, "handoff_ready": True},
        )
    )
    assert result.final_status == FinalStatus.EXECUTED
    assert len(executor.calls) == 1


def test_runtime_reports_fallback_as_selected_when_primary_and_fallback_both_fail():
    registry = governed_registry()
    executor = RecordingExecutor()
    runtime = KVRMRuntime(
        registry,
        StaticSelector(DecisionCandidate(action_id="safe_action", confidence=0.99)),
        DeterministicValidator(registry),
        executor,
    )
    result = runtime.decide_and_execute(
        DecisionInput(
            case_id="double-validation-failure",
            features={"kind": "unsafe", "score": 0.5, "handoff_ready": False},
        )
    )
    assert result.final_status == FinalStatus.FAIL_CLOSED
    assert result.selected_action_id == "request_human_review"
    assert result.audit_record.selected_action_id == "request_human_review"
    assert result.execution_result.action_id == "request_human_review"
    assert result.validation_reason.startswith("unsupported_features:")
    assert executor.calls == []


@pytest.mark.parametrize("status", [ExecutionStatus.BLOCKED, ExecutionStatus.FAILED])
def test_runtime_maps_nonexecuting_primary_executor_results_to_fail_closed(status):
    registry = governed_registry()

    class StatusExecutor:
        def execute(self, candidate):
            return ExecutionResult(status=status, action_id=candidate.action_id, reason="no_effect")

    runtime = KVRMRuntime(
        registry,
        StaticSelector(DecisionCandidate(action_id="safe_action", confidence=0.99)),
        DeterministicValidator(registry),
        StatusExecutor(),
        fallback_action_id=None,
    )
    result = runtime.decide_and_execute(
        DecisionInput(
            case_id=f"executor-{status.value}",
            features={"kind": "safe", "score": 0.5, "handoff_ready": True},
        )
    )
    assert result.final_status == FinalStatus.FAIL_CLOSED
    assert result.execution_result.status == status


def test_runtime_converts_executor_exception_to_failed_result():
    registry = governed_registry()

    class ExplodingExecutor:
        def execute(self, candidate):
            raise RuntimeError("executor crashed")

    runtime = KVRMRuntime(
        registry,
        StaticSelector(DecisionCandidate(action_id="safe_action", confidence=0.99)),
        DeterministicValidator(registry),
        ExplodingExecutor(),
        fallback_action_id=None,
    )
    result = runtime.decide_and_execute(
        DecisionInput(
            case_id="executor-exception",
            features={"kind": "safe", "score": 0.5, "handoff_ready": True},
        )
    )
    assert result.final_status == FinalStatus.FAIL_CLOSED
    assert result.execution_result.status == ExecutionStatus.FAILED
    assert result.execution_result.reason == "executor_exception:RuntimeError"


@pytest.mark.parametrize(
    ("executor_result", "reason"),
    [
        (object(), "executor_invalid_result"),
        (
            ExecutionResult(status=ExecutionStatus.SUCCESS, action_id="request_human_review"),
            "executor_action_mismatch",
        ),
    ],
)
def test_runtime_rejects_invalid_or_mismatched_executor_results(executor_result, reason):
    registry = governed_registry()

    class InvalidExecutor:
        def execute(self, candidate):
            return executor_result

    runtime = KVRMRuntime(
        registry,
        StaticSelector(DecisionCandidate(action_id="safe_action", confidence=0.99)),
        DeterministicValidator(registry),
        InvalidExecutor(),
        fallback_action_id=None,
    )
    result = runtime.decide_and_execute(
        DecisionInput(
            case_id="invalid-executor-result",
            features={"kind": "safe", "score": 0.5, "handoff_ready": True},
        )
    )
    assert result.final_status == FinalStatus.FAIL_CLOSED
    assert result.execution_result.status == ExecutionStatus.FAILED
    assert result.execution_result.reason == reason


def test_runtime_maps_failed_fallback_executor_result_to_fail_closed():
    registry = governed_registry()

    class FailedExecutor:
        def execute(self, candidate):
            return ExecutionResult(
                status=ExecutionStatus.FAILED,
                action_id=candidate.action_id,
                reason="handoff_unavailable",
            )

    runtime = KVRMRuntime(
        registry,
        ConstantAbstainSelector(confidence=0.1),
        DeterministicValidator(registry),
        FailedExecutor(),
    )
    result = runtime.decide_and_execute(
        DecisionInput(
            case_id="failed-fallback-executor",
            features={"kind": "safe", "score": 0.5, "handoff_ready": True},
        )
    )
    assert result.final_status == FinalStatus.FAIL_CLOSED
    assert result.selected_action_id == "request_human_review"
    assert result.execution_result.status == ExecutionStatus.FAILED


def test_runtime_detects_persistent_concurrent_registry_mutation_before_execution():
    registry = governed_registry()
    executor = RecordingExecutor()
    validator_entered = Event()
    allow_validator_return = Event()

    class BlockingValidator:
        def __init__(self, bound_registry):
            self.registry = bound_registry

        def validate(self, candidate, features):
            validator_entered.set()
            assert allow_validator_return.wait(timeout=2.0)
            return ValidationResult(valid=True)

    runtime = KVRMRuntime(
        registry,
        StaticSelector(DecisionCandidate(action_id="safe_action", confidence=0.99)),
        BlockingValidator(registry),
        executor,
        fallback_action_id=None,
    )
    results = []

    def run_decision():
        results.append(
            runtime.decide_and_execute(
                DecisionInput(
                    case_id="concurrent-registry-mutation",
                    features={"kind": "safe", "score": 0.5, "handoff_ready": True},
                )
            )
        )

    worker = Thread(target=run_decision)
    worker.start()
    assert validator_entered.wait(timeout=2.0)
    registry.version = "2.0.0"
    allow_validator_return.set()
    worker.join(timeout=2.0)
    assert not worker.is_alive()
    assert len(results) == 1
    assert results[0].final_status == FinalStatus.VALIDATION_FAILED
    assert results[0].validation_reason == "registry_changed"
    assert executor.calls == []


@pytest.mark.parametrize(
    ("validator_factory", "expected_mode"),
    [
        (
            lambda registry: type(
                "KeywordOnlyValidator",
                (),
                {
                    "registry": registry,
                    "validate": lambda self, candidate, *, features: ValidationResult(valid=True),
                },
            )(),
            "keyword_features",
        ),
        (
            lambda registry: type(
                "VarArgsValidator",
                (),
                {
                    "registry": registry,
                    "validate": lambda self, *args: ValidationResult(valid=True),
                },
            )(),
            "positional_features",
        ),
        (
            lambda registry: type(
                "KwArgsValidator",
                (),
                {
                    "registry": registry,
                    "validate": lambda self, candidate, **kwargs: ValidationResult(valid=True),
                },
            )(),
            "keyword_features",
        ),
    ],
)
def test_runtime_signature_inspection_handles_keyword_only_and_variadic_validators(
    validator_factory,
    expected_mode,
):
    registry = governed_registry()
    executor = RecordingExecutor()
    runtime = KVRMRuntime(
        registry,
        StaticSelector(DecisionCandidate(action_id="safe_action", confidence=0.99)),
        validator_factory(registry),
        executor,
        fallback_action_id=None,
    )
    result = runtime.decide_and_execute(
        DecisionInput(
            case_id="signature-matrix",
            features={"kind": "safe", "score": 0.5, "handoff_ready": True},
        )
    )
    assert runtime._validator_call_mode == expected_mode
    assert result.final_status == FinalStatus.EXECUTED
    assert len(executor.calls) == 1


def test_runtime_signature_inspection_handles_positional_only_bound_method():
    registry = governed_registry()
    executor = RecordingExecutor()

    class PositionalOnlyValidator:
        def __init__(self, bound_registry):
            self.registry = bound_registry

        def validate(self, candidate, features, /):
            return ValidationResult(valid=True)

    runtime = KVRMRuntime(
        registry,
        StaticSelector(DecisionCandidate(action_id="safe_action", confidence=0.99)),
        PositionalOnlyValidator(registry),
        executor,
        fallback_action_id=None,
    )
    result = runtime.decide_and_execute(
        DecisionInput(
            case_id="positional-only-signature",
            features={"kind": "safe", "score": 0.5, "handoff_ready": True},
        )
    )
    assert runtime._validator_call_mode == "positional_features"
    assert result.final_status == FinalStatus.EXECUTED
    assert len(executor.calls) == 1


def test_runtime_signature_inspection_handles_mock_and_builtin_callables():
    registry = governed_registry()
    mock_validator = MagicMock()
    mock_validator.registry = registry
    mock_validator.validate.return_value = ValidationResult(valid=True)
    executor = RecordingExecutor()
    runtime = KVRMRuntime(
        registry,
        StaticSelector(DecisionCandidate(action_id="safe_action", confidence=0.99)),
        mock_validator,
        executor,
        fallback_action_id=None,
    )
    result = runtime.decide_and_execute(
        DecisionInput(
            case_id="mock-signature",
            features={"kind": "safe", "score": 0.5, "handoff_ready": True},
        )
    )
    assert result.final_status == FinalStatus.EXECUTED
    mock_validator.validate.assert_called_once()

    builtin_executor = RecordingExecutor()
    builtin_runtime = KVRMRuntime(
        registry,
        StaticSelector(DecisionCandidate(action_id="safe_action", confidence=0.99)),
        SimpleNamespace(registry=registry, validate={}.get),
        builtin_executor,
        fallback_action_id=None,
    )
    builtin_result = builtin_runtime.decide_and_execute(
        DecisionInput(
            case_id="builtin-signature",
            features={"kind": "safe", "score": 0.5, "handoff_ready": True},
        )
    )
    assert builtin_result.final_status == FinalStatus.VALIDATION_FAILED
    assert builtin_result.validation_reason.startswith("validator_exception:")
    assert builtin_executor.calls == []


@pytest.mark.parametrize("threshold", [True, float("nan"), float("inf"), -0.01, 1.01])
def test_runtime_rejects_invalid_thresholds_at_construction(threshold):
    registry = governed_registry()
    with pytest.raises(ValueError, match="finite number"):
        KVRMRuntime(
            registry,
            ConstantAbstainSelector(),
            DeterministicValidator(registry),
            RecordingExecutor(),
            threshold=threshold,
        )


@pytest.mark.parametrize(
    "candidate",
    [
        DecisionCandidate(action_id="safe_action", confidence=float("nan")),
        DecisionCandidate(
            action_id="safe_action",
            confidence=0.99,
            action_confidence=float("inf"),
        ),
        DecisionCandidate(
            action_id="safe_action",
            confidence=0.99,
            agreement=float("nan"),
        ),
    ],
)
def test_runtime_abstains_instead_of_executing_non_finite_candidate_scores(candidate):
    registry = governed_registry()
    executor = RecordingExecutor()
    runtime = KVRMRuntime(
        registry,
        StaticSelector(candidate),
        DeterministicValidator(registry),
        executor,
        fallback_action_id=None,
    )
    result = runtime.decide_and_execute(
        DecisionInput(
            case_id="non-finite-candidate",
            features={"kind": "safe", "score": 0.5, "handoff_ready": True},
        )
    )
    assert result.final_status == FinalStatus.ABSTAINED
    assert result.selected_action_id is None
    assert executor.calls == []


def test_runtime_abstains_on_non_finite_post_hoc_confidence():
    registry = governed_registry()
    executor = RecordingExecutor()

    class NonFiniteScaler:
        def transform(self, confidence):
            return float("nan")

    runtime = KVRMRuntime(
        registry,
        StaticSelector(DecisionCandidate(action_id="safe_action", confidence=0.99)),
        DeterministicValidator(registry),
        executor,
        fallback_action_id=None,
        post_hoc_scaler=NonFiniteScaler(),
    )
    result = runtime.decide_and_execute(
        DecisionInput(
            case_id="non-finite-scaled-confidence",
            features={"kind": "safe", "score": 0.5, "handoff_ready": True},
        )
    )
    assert result.final_status == FinalStatus.ABSTAINED
    assert result.selected_action_id is None
    assert executor.calls == []


class CountingSelector(BaseSelector):
    def __init__(self, candidate: DecisionCandidate):
        self._candidate = candidate
        self.calls = 0

    def select(self, decision_input: DecisionInput):
        self.calls += 1
        return [self._candidate]


def state_gated_registry() -> RegistrySpec:
    return RegistrySpec(
        registry_name="state-gated-test-registry",
        version="1.0.0",
        required_features=["amount"],
        context_schema={
            "amount": {"type": "number"},
            "state.order_state": {"type": "string", "enum": ["pending", "shipped"]},
        },
        actions=[
            ActionSpec(
                action_id="refund_order",
                name="Refund Order",
                description="Refund while the order is still pending.",
                support_spec={"feature": "state.order_state", "op": "eq", "value": "pending"},
            ),
            ActionSpec(
                action_id="request_human_review",
                name="Request Human Review",
                description="Governed fallback.",
                parameters_schema={
                    "type": "object",
                    "properties": {"reason": {"type": "string"}},
                    "required": ["reason"],
                },
                tags=["fallback", "safe"],
            ),
        ],
    )


def build_state_runtime(state_provider, executor=None, selector=None):
    registry = state_gated_registry()
    return KVRMRuntime(
        registry,
        selector or StaticSelector(DecisionCandidate(action_id="refund_order", confidence=0.99)),
        DeterministicValidator(registry),
        executor or RecordingExecutor(),
        state_provider=state_provider,
    )


def test_runtime_merges_state_snapshot_into_the_gate_view():
    executor = RecordingExecutor()
    runtime = build_state_runtime(lambda _: {"order_state": "pending"}, executor=executor)

    result = runtime.decide_and_execute(DecisionInput(case_id="state-supported", features={"amount": 10.0}))

    assert result.final_status == FinalStatus.EXECUTED
    assert result.selected_action_id == "refund_order"
    assert result.audit_record.input_features["state.order_state"] == "pending"
    assert [call.action_id for call in executor.calls] == ["refund_order"]


def test_runtime_gates_on_state_the_request_never_supplied():
    executor = RecordingExecutor()
    runtime = build_state_runtime(lambda _: {"order_state": "shipped"}, executor=executor)

    result = runtime.decide_and_execute(DecisionInput(case_id="state-unsupported", features={"amount": 10.0}))

    assert result.final_status == FinalStatus.FALLBACK_EXECUTED
    assert result.validation_reason.startswith("unsupported_features:")
    assert [call.action_id for call in executor.calls] == ["request_human_review"]


def test_runtime_rejects_requests_that_forge_the_state_namespace():
    executor = RecordingExecutor()
    selector = CountingSelector(DecisionCandidate(action_id="refund_order", confidence=0.99))
    runtime = build_state_runtime(lambda _: {"order_state": "shipped"}, executor=executor, selector=selector)

    result = runtime.decide_and_execute(
        DecisionInput(case_id="forged-state", features={"amount": 10.0, "state.order_state": "pending"})
    )

    assert result.final_status == FinalStatus.FAIL_CLOSED
    assert result.validation_reason == "state_namespace:reserved_request_feature:state.order_state"
    assert result.selected_action_id is None
    assert selector.calls == 0
    assert executor.calls == []


@pytest.mark.parametrize(
    ("state_provider", "expected_reason"),
    [
        pytest.param(
            lambda _: (_ for _ in ()).throw(RuntimeError("state store down")),
            "state_provider_exception:RuntimeError",
            id="provider-raises",
        ),
        pytest.param(lambda _: ["order_state", "pending"], "state_namespace:snapshot_not_an_object", id="not-an-object"),
        pytest.param(lambda _: {7: "pending"}, "state_namespace:snapshot_key_not_a_string", id="non-string-key"),
        pytest.param(lambda _: {"state.": "pending"}, "state_namespace:snapshot_key_empty", id="empty-state-key"),
    ],
)
def test_runtime_fails_closed_when_state_cannot_be_resolved(state_provider, expected_reason):
    executor = RecordingExecutor()
    selector = CountingSelector(DecisionCandidate(action_id="refund_order", confidence=0.99))
    runtime = build_state_runtime(state_provider, executor=executor, selector=selector)

    result = runtime.decide_and_execute(DecisionInput(case_id="unresolvable-state", features={"amount": 10.0}))

    assert result.final_status == FinalStatus.FAIL_CLOSED
    assert result.validation_reason == expected_reason
    assert result.abstained is True
    assert result.fallback_used is False
    assert selector.calls == 0
    assert executor.calls == []


def test_runtime_state_provider_cannot_mutate_the_caller_snapshot():
    captured = {}

    def provider(decision_input):
        decision_input.features["amount"] = 999.0
        captured["seen"] = dict(decision_input.features)
        return {"order_state": "pending"}

    runtime = build_state_runtime(provider)
    features = {"amount": 10.0}
    result = runtime.decide_and_execute(DecisionInput(case_id="provider-mutation", features=features))

    assert captured["seen"]["amount"] == 999.0
    assert features == {"amount": 10.0}
    assert result.audit_record.input_features["amount"] == 10.0


def test_runtime_rejects_non_callable_state_provider():
    registry = governed_registry()
    with pytest.raises(ValueError, match="state_provider must be callable"):
        KVRMRuntime(
            registry,
            StaticSelector(DecisionCandidate(action_id="safe_action", confidence=0.99)),
            DeterministicValidator(registry),
            RecordingExecutor(),
            state_provider="not-callable",
        )


class PermissiveValidatorSubclass(DeterministicValidator):
    """A DeterministicValidator subclass that rubber-stamps every candidate."""

    def validate(self, candidate, features=None):
        return ValidationResult(valid=True)


def test_runtime_enforces_the_registry_contract_against_a_permissive_validator_subclass():
    registry = governed_registry()
    executor = RecordingExecutor()
    runtime = KVRMRuntime(
        registry,
        StaticSelector(DecisionCandidate(action_id="safe_action", confidence=0.99)),
        PermissiveValidatorSubclass(registry),
        executor,
        fallback_action_id=None,
    )

    result = runtime.decide_and_execute(
        DecisionInput(
            case_id="permissive-subclass",
            features={"kind": "unsafe", "score": 0.5, "handoff_ready": True},
        )
    )

    assert result.final_status == FinalStatus.VALIDATION_FAILED
    assert result.validation_reason.startswith("unsupported_features:")
    assert executor.calls == []


def test_runtime_registry_contract_enforcement_is_explicitly_disableable_for_ablations():
    registry = governed_registry()
    executor = RecordingExecutor()
    runtime = KVRMRuntime(
        registry,
        StaticSelector(DecisionCandidate(action_id="safe_action", confidence=0.99)),
        PermissiveValidatorSubclass(registry),
        executor,
        fallback_action_id=None,
        enforce_registry_contract=False,
    )

    result = runtime.decide_and_execute(
        DecisionInput(
            case_id="ablation-bypass",
            features={"kind": "unsafe", "score": 0.5, "handoff_ready": True},
        )
    )

    assert result.final_status == FinalStatus.EXECUTED
    assert [call.action_id for call in executor.calls] == ["safe_action"]


def test_runtime_rejects_non_bool_registry_contract_flag():
    registry = governed_registry()
    with pytest.raises(ValueError, match="enforce_registry_contract must be a bool"):
        KVRMRuntime(
            registry,
            StaticSelector(DecisionCandidate(action_id="safe_action", confidence=0.99)),
            DeterministicValidator(registry),
            RecordingExecutor(),
            enforce_registry_contract="yes",
        )


def test_gate_trace_records_every_action_in_registry_order():
    registry = governed_registry()
    runtime = KVRMRuntime(
        registry,
        StaticSelector(DecisionCandidate(action_id="safe_action", confidence=0.99)),
        DeterministicValidator(registry),
        RecordingExecutor(),
    )

    result = runtime.decide_and_execute(
        DecisionInput(case_id="trace", features={"kind": "unsafe", "score": 0.5, "handoff_ready": True})
    )

    trace = result.audit_record.gate_trace
    assert [entry["action_id"] for entry in trace] == [a.action_id for a in registry.actions]
    by_action = {entry["action_id"]: entry for entry in trace}
    assert by_action["safe_action"]["supported"] is False
    assert by_action["safe_action"]["reason"].startswith("support_spec")
    assert by_action["request_human_review"]["supported"] is True
    assert "reason" not in by_action["request_human_review"]


def test_gate_trace_reflects_live_state_the_request_never_supplied():
    supported = build_state_runtime(lambda _: {"order_state": "pending"}).decide_and_execute(
        DecisionInput(case_id="trace-pending", features={"amount": 10.0})
    )
    unsupported = build_state_runtime(lambda _: {"order_state": "shipped"}).decide_and_execute(
        DecisionInput(case_id="trace-shipped", features={"amount": 10.0})
    )

    def refund_entry(result):
        return next(e for e in result.audit_record.gate_trace if e["action_id"] == "refund_order")

    assert refund_entry(supported)["supported"] is True
    assert refund_entry(unsupported)["supported"] is False


def test_gate_trace_is_deterministic_across_repeated_decisions():
    registry = governed_registry()
    runtime = KVRMRuntime(
        registry,
        StaticSelector(DecisionCandidate(action_id="safe_action", confidence=0.99)),
        DeterministicValidator(registry),
        RecordingExecutor(),
    )
    features = {"kind": "safe", "score": 0.5, "handoff_ready": True}

    first = runtime.decide_and_execute(DecisionInput(case_id="a", features=features))
    second = runtime.decide_and_execute(DecisionInput(case_id="b", features=features))

    assert first.audit_record.gate_trace == second.audit_record.gate_trace


def test_gate_trace_is_evaluated_against_the_pinned_registry_snapshot():
    registry = governed_registry()
    runtime = KVRMRuntime(
        registry,
        StaticSelector(DecisionCandidate(action_id="safe_action", confidence=0.99)),
        DeterministicValidator(registry),
        RecordingExecutor(),
        fallback_action_id=None,
    )
    registry.actions[0].support_spec = {"feature": "kind", "op": "eq", "value": "unsafe"}

    result = runtime.decide_and_execute(
        DecisionInput(case_id="tampered", features={"kind": "safe", "score": 0.5, "handoff_ready": True})
    )

    assert result.validation_reason == "registry_changed"
    safe_entry = next(e for e in result.audit_record.gate_trace if e["action_id"] == "safe_action")
    assert safe_entry["supported"] is True


def test_unresolvable_state_produces_no_gate_trace():
    runtime = build_state_runtime(lambda _: "not-a-mapping")

    result = runtime.decide_and_execute(DecisionInput(case_id="no-trace", features={"amount": 10.0}))

    assert result.final_status == FinalStatus.FAIL_CLOSED
    assert result.audit_record.gate_trace == []


def test_runtime_config_quantizes_threshold_and_pins_contract_enforcement():
    registry = governed_registry()
    strict = KVRMRuntime(
        registry,
        StaticSelector(DecisionCandidate(action_id="safe_action", confidence=0.99)),
        DeterministicValidator(registry),
        RecordingExecutor(),
        threshold=0.72,
    )

    config = strict.runtime_config()
    assert config["threshold_q6"] == 720000
    assert config["enforce_registry_contract"] is True
    assert config["post_hoc_scaler"] is None
    assert config["state_provider_configured"] is False


def test_runtime_config_distinguishes_an_ablation_runtime_from_a_strict_one():
    registry = governed_registry()
    common = (
        StaticSelector(DecisionCandidate(action_id="safe_action", confidence=0.99)),
        RecordingExecutor(),
    )
    strict = KVRMRuntime(registry, common[0], PermissiveValidatorSubclass(registry), common[1])
    ablation = KVRMRuntime(
        registry, common[0], PermissiveValidatorSubclass(registry), common[1], enforce_registry_contract=False
    )

    assert strict.runtime_config() != ablation.runtime_config()
    assert ablation.runtime_config()["enforce_registry_contract"] is False


def test_post_hoc_scaler_identity_captures_reproducible_parameters():
    from kvrm_core.calibration import TemperatureScaler
    from kvrm_core.runtime import _post_hoc_scaler_identity

    identity = _post_hoc_scaler_identity(TemperatureScaler(temperature=1.25))

    assert identity["type"] == "TemperatureScaler"
    assert identity["params"]["temperature_q6"] == 1250000
    assert identity["params_complete"] is True


def test_post_hoc_scaler_identity_admits_when_parameters_are_not_capturable():
    from kvrm_core.runtime import _post_hoc_scaler_identity

    class OpaqueScaler:
        def __init__(self):
            self.knots = [0.1, 0.2]

        def transform(self, confidence):
            return confidence

    identity = _post_hoc_scaler_identity(OpaqueScaler())

    assert identity["type"] == "OpaqueScaler"
    assert identity["params_complete"] is False
