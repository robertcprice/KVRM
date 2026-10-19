"""Tests for kvrm_ai.gate — the platform's allow/block primitive."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from kvrm_ai.gate import GATE_ABSTAINED, GATE_ALLOWED, GATE_BLOCKED, GateError, gate_to_receipt, gate_tool_call
from kvrm_ai.receipt import verify_receipt, VERIFY_PASS
from kvrm_core.domain_dir import build_domain_runtime, load_domain_dir

FIXTURE = Path(__file__).parent / "fixtures" / "refund-router"

SUPPORTED_STATE = {"state": {"order_state": "delivered", "refundable": True}}
UNSUPPORTED_STATE = {"state": {"order_state": "shipped", "refundable": False}}
FEATURES = {"customer_id": "c1", "amount": 250, "account_verified": True}
GOOD_PARAMS = {"amount": 250}
BAD_PARAMS = {"amount": "not-a-number"}


@pytest.fixture(scope="module")
def runtime():
    domain = load_domain_dir(FIXTURE)
    return build_domain_runtime(domain, threshold=0.60)


def test_allows_valid_call(runtime):
    gated = gate_tool_call(
        runtime,
        case_id="g-1",
        features=FEATURES,
        action_id="issue_refund",
        parameters=GOOD_PARAMS,
        state_snapshot=SUPPORTED_STATE,
    )
    assert gated.status == GATE_ALLOWED, gated.reason
    assert gated.allowed
    assert gated.support_passed
    assert gated.confidence_met
    assert gated.validation_reason is None


def test_blocks_on_unsupported_state(runtime):
    gated = gate_tool_call(
        runtime,
        case_id="g-2",
        features=FEATURES,
        action_id="issue_refund",
        parameters=GOOD_PARAMS,
        state_snapshot=UNSUPPORTED_STATE,
    )
    assert gated.status == GATE_BLOCKED
    assert gated.reason.startswith("unsupported_features")
    assert gated.support_passed is False


def test_blocks_on_invalid_parameters(runtime):
    gated = gate_tool_call(
        runtime,
        case_id="g-3",
        features=FEATURES,
        action_id="issue_refund",
        parameters=BAD_PARAMS,
        state_snapshot=SUPPORTED_STATE,
    )
    assert gated.status == GATE_BLOCKED
    assert gated.reason.startswith("validation_failed")
    assert gated.validation_reason and "amount" in gated.validation_reason


def test_unknown_action_raises(runtime):
    with pytest.raises(GateError):
        gate_tool_call(
            runtime,
            case_id="g-4",
            features=FEATURES,
            action_id="no_such_action",
            parameters={},
            state_snapshot=SUPPORTED_STATE,
        )


def test_receipt_roundtrip_verify_pass(runtime):
    gated = gate_tool_call(
        runtime,
        case_id="g-5",
        features=FEATURES,
        action_id="issue_refund",
        parameters=GOOD_PARAMS,
        state_snapshot=SUPPORTED_STATE,
    )
    receipt = gate_to_receipt(gated, runtime.registry, produced_by="test")
    assert receipt["verdict"]["status"] == GATE_ALLOWED
    assert receipt["decision"]["proposed_action"] == "issue_refund"
    assert receipt["decision"]["proposed_parameters"] == GOOD_PARAMS

    report = verify_receipt(receipt, registry=runtime.registry, runtime=runtime)
    assert report.status == VERIFY_PASS, report.to_dict()


def test_receipt_tamper_detected(runtime):
    gated = gate_tool_call(
        runtime,
        case_id="g-6",
        features=FEATURES,
        action_id="issue_refund",
        parameters=GOOD_PARAMS,
        state_snapshot=SUPPORTED_STATE,
    )
    receipt = gate_to_receipt(gated, runtime.registry)
    tampered = json.loads(json.dumps(receipt))
    tampered["verdict"]["allowed"] = False
    report = verify_receipt(tampered, registry=runtime.registry, runtime=runtime)
    assert report.status != VERIFY_PASS


@pytest.mark.parametrize("amount", [1000000, -50, 251])
def test_blocks_parameter_substitution_and_receipt_replays(runtime, amount):
    gated = gate_tool_call(runtime, case_id="substitution", features=FEATURES,
                           action_id="issue_refund", parameters={"amount": amount},
                           state_snapshot=SUPPORTED_STATE)
    assert gated.status == GATE_BLOCKED
    assert gated.validation_reason
    if amount == 251:
        assert gated.validation_reason == "parameter_feature_mismatch:amount:amount"
    report = verify_receipt(gate_to_receipt(gated, runtime.registry), registry=runtime.registry, runtime=runtime)
    assert report.status == VERIFY_PASS, report.to_dict()


def test_equivalent_numeric_representations_allowed(runtime):
    gated = gate_tool_call(runtime, case_id="numeric-equality", features=FEATURES,
                           action_id="issue_refund", parameters={"amount": 250.0},
                           state_snapshot=SUPPORTED_STATE)
    assert gated.allowed


def _configured_runtime(precondition=None, validator_factory=None, **kwargs):
    from kvrm_core.runtime import KVRMRuntime
    from kvrm_core.validation import DeterministicValidator
    base = build_domain_runtime(load_domain_dir(FIXTURE), threshold=0.60)
    validator = (validator_factory(base.registry) if validator_factory else
                 DeterministicValidator(base.registry, {"issue_refund": precondition} if precondition else None))
    return KVRMRuntime(base.registry, base.selector, validator, base.executor, threshold=0.60, **kwargs)


def _refund(runtime):
    return gate_tool_call(runtime, case_id="configured-validator", features=FEATURES,
                          action_id="issue_refund", parameters=GOOD_PARAMS,
                          state_snapshot=SUPPORTED_STATE)


def test_preserves_stock_preconditions_configured_at_construction():
    runtime = _configured_runtime(lambda parameters: False)
    result = _refund(runtime)
    assert result.status == GATE_BLOCKED
    assert result.validation_reason == "precondition_failed"
    assert verify_receipt(gate_to_receipt(result, runtime.registry), registry=runtime.registry, runtime=runtime).status == VERIFY_PASS


def test_precondition_exception_fails_closed():
    def broken(parameters):
        raise RuntimeError("unavailable")
    assert _refund(_configured_runtime(broken)).validation_reason == "validator_exception:RuntimeError"


def test_precondition_parameter_mutation_fails_closed_without_mutating_caller():
    def mutate(parameters):
        parameters["amount"] = 1000000
        return True
    assert _refund(_configured_runtime(mutate)).validation_reason == "validator_mutated_candidate"
    assert GOOD_PARAMS == {"amount": 250}


def test_registry_mutation_after_runtime_construction_fails_closed():
    runtime = _configured_runtime()
    runtime.registry.actions[0].description = "changed"
    assert _refund(runtime).validation_reason == "registry_changed"


def test_disabling_contract_is_not_a_product_gate_escape_hatch():
    assert _refund(_configured_runtime(enforce_registry_contract=False)).validation_reason == "registry_contract_disabled"


@pytest.mark.parametrize("mode", ["missing_bridge", "missing_validator", "bad_result", "bad_signature"])
def test_missing_or_incompatible_validator_fails_closed(mode):
    runtime = _configured_runtime()
    if mode == "missing_bridge":
        runtime.validate_candidate = None
    elif mode == "missing_validator":
        runtime.validator = None
    elif mode == "bad_result":
        runtime.validate_candidate = lambda candidate, features: True
    else:
        runtime.validate_candidate = lambda: True
    assert _refund(runtime).status == GATE_BLOCKED


def test_public_validation_bridge_never_executes():
    from kvrm_core.types import DecisionCandidate
    runtime = _configured_runtime()
    class ExplodingExecutor:
        def execute(self, candidate):
            raise AssertionError("validation must not execute")
    runtime.executor = ExplodingExecutor()
    merged = {**FEATURES, "st_refundable": True, "st_order_state": "delivered"}
    result = runtime.validate_candidate(DecisionCandidate(action_id="issue_refund", confidence=1.0, parameters=GOOD_PARAMS), merged)
    assert result.valid


@pytest.mark.parametrize("state_snapshot", [None, SUPPORTED_STATE, UNSUPPORTED_STATE])
def test_request_cannot_spoof_reserved_state_features(runtime, state_snapshot):
    spoofed = {**FEATURES, "st_refundable": True, "st_order_state": "delivered"}
    with pytest.raises(GateError, match="reserved state feature in request"):
        gate_tool_call(runtime, case_id="state-spoof", features=spoofed,
                       action_id="issue_refund", parameters=GOOD_PARAMS,
                       state_snapshot=state_snapshot)


def test_separate_state_snapshot_remains_allowed_and_replayable(runtime):
    gated = gate_tool_call(runtime, case_id="separate-state", features=FEATURES,
                           action_id="issue_refund", parameters=GOOD_PARAMS,
                           state_snapshot=SUPPORTED_STATE)
    assert gated.allowed
    receipt = gate_to_receipt(gated, runtime.registry)
    assert receipt["decision"]["input_features"] == FEATURES
    assert receipt["state_snapshot"] == SUPPORTED_STATE
    assert verify_receipt(receipt, registry=runtime.registry, runtime=runtime).status == VERIFY_PASS
