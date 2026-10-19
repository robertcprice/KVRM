from __future__ import annotations

import copy
import json

import pytest

from kvrm_core.receipt import (
    FAIL_INTEGRITY,
    FAIL_REPLAY,
    IN_DIGEST,
    VERIFY_PARTIAL,
    ReceiptError,
    build_receipt,
    canonical_json,
    compute_receipt_id,
    quantize_q6,
    verify_receipt,
)
from kvrm_core.registry import compute_registry_digest
from kvrm_core.runtime import KVRMRuntime
from kvrm_core.selectors import BaseSelector
from kvrm_core.types import (
    ActionSpec,
    DecisionCandidate,
    DecisionInput,
    ExecutionResult,
    ExecutionStatus,
    RegistrySpec,
)
from kvrm_core.validation import DeterministicValidator


class StaticSelector(BaseSelector):
    def __init__(self, candidate):
        self._candidate = candidate

    def select(self, decision_input):
        return [self._candidate]


class OutputExecutor:
    def execute(self, candidate):
        return ExecutionResult(
            status=ExecutionStatus.SUCCESS,
            action_id=candidate.action_id,
            output={"ticket": "SECRET-1234", "customer_email": "a@example.com"},
        )


def refund_registry() -> RegistrySpec:
    registry = RegistrySpec(
        registry_name="refund-router",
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
                description="Refund a pending order.",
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
                tags=["fallback"],
            ),
        ],
    )
    registry.digest = compute_registry_digest(registry)
    return registry


def build_runtime(registry, state_provider=None, executor=None):
    return KVRMRuntime(
        registry,
        StaticSelector(DecisionCandidate(action_id="refund_order", confidence=0.91, agreement=0.5)),
        DeterministicValidator(registry),
        executor or OutputExecutor(),
        state_provider=state_provider,
    )


def issue_receipt(state="pending", executor=None):
    registry = refund_registry()
    runtime = build_runtime(registry, state_provider=lambda _: {"order_state": state}, executor=executor)
    result = runtime.decide_and_execute(DecisionInput(case_id="call-7f3a9", features={"amount": 250.75}))
    receipt = build_receipt(
        result,
        registry=registry,
        runtime_config=runtime.runtime_config(),
        state_provider={"provider": "order-service", "provider_version": "1.2.0"},
    )
    return registry, result, receipt


def test_receipt_verifies_against_the_registry_it_names():
    registry, _, receipt = issue_receipt()

    report = verify_receipt(receipt, registry)

    assert report["verdict"] == VERIFY_PARTIAL
    assert [check["passed"] for check in report["checks"]] == [True, True, True]
    assert receipt["receipt_id"].startswith("kvrx-")


def test_receipt_records_the_state_the_gate_evaluated():
    _, _, receipt = issue_receipt(state="shipped")

    snapshot = receipt["state_snapshot"]
    assert snapshot["state"] == {"state.order_state": "shipped"}
    assert snapshot["provider"] == "order-service"
    assert snapshot["state_digest"].startswith("sha256:")
    # State never leaks into the request-side features the caller supplied.
    assert receipt["decision"]["input_features"] == {"amount": 250.75}


def test_gate_trace_records_why_each_action_was_admitted_or_blocked():
    _, _, supported = issue_receipt(state="pending")
    _, _, blocked = issue_receipt(state="shipped")

    def refund(receipt):
        return next(e for e in receipt["gate_trace"]["evaluated"] if e["action_id"] == "refund_order")

    assert refund(supported)["passed"] is True
    assert refund(blocked)["passed"] is False
    assert refund(blocked)["reason"].startswith("support_spec")
    assert blocked["gate_trace"]["filtered_count"] == 1


@pytest.mark.parametrize("field", [f for f in IN_DIGEST if f != "state_snapshot"])
def test_tampering_with_any_digest_covered_field_breaks_integrity(field):
    registry, _, receipt = issue_receipt()
    tampered = copy.deepcopy(receipt)
    tampered[field] = {"tampered": True} if isinstance(tampered.get(field), dict) else "tampered"

    report = verify_receipt(tampered, registry)

    assert report["verdict"] == FAIL_INTEGRITY


def test_tampering_with_the_state_snapshot_breaks_integrity():
    registry, _, receipt = issue_receipt()
    tampered = copy.deepcopy(receipt)
    tampered["state_snapshot"]["state"]["state.order_state"] = "shipped"

    assert verify_receipt(tampered, registry)["verdict"] == FAIL_INTEGRITY


@pytest.mark.parametrize("field", ["produced_by", "signatures", "anchors"])
def test_fields_outside_the_digest_do_not_affect_verification(field):
    registry, _, receipt = issue_receipt()
    edited = copy.deepcopy(receipt)
    edited[field] = "rewritten" if field == "produced_by" else ["rewritten"]

    assert verify_receipt(edited, registry)["verdict"] == VERIFY_PARTIAL


def test_a_forged_receipt_that_re_derives_its_own_id_still_fails_gate_replay():
    """The case attestation alone cannot catch: an issuer that re-signs its lie."""
    registry, _, receipt = issue_receipt(state="shipped")
    forged = copy.deepcopy(receipt)
    for entry in forged["gate_trace"]["evaluated"]:
        entry["passed"] = True
        entry.pop("reason", None)
    forged["gate_trace"]["filtered_count"] = 0
    forged["receipt_id"] = compute_receipt_id({f: forged[f] for f in IN_DIGEST if f in forged})

    report = verify_receipt(forged, registry)

    assert report["verdict"] == FAIL_REPLAY
    assert report["checks"][0]["passed"] is True  # integrity is intact
    assert any(m["action_id"] == "refund_order" for m in report["mismatches"])


def test_receipt_issued_against_a_different_registry_is_rejected():
    _, _, receipt = issue_receipt()
    other = refund_registry()
    other.version = "2.0.0"
    other.digest = compute_registry_digest(other)

    report = verify_receipt(receipt, other)

    assert report["verdict"] == FAIL_INTEGRITY
    assert report["checks"][-1] == {"check": "registry_digest", "passed": False}


def test_unsupported_receipt_version_is_refused_rather_than_guessed():
    registry, _, receipt = issue_receipt()
    receipt = copy.deepcopy(receipt)
    receipt["receipt_version"] = "9.9"

    report = verify_receipt(receipt, registry)

    assert report["verdict"] == FAIL_INTEGRITY
    assert "receipt_version" in report["detail"]


def test_execution_output_is_hashed_never_embedded():
    _, result, receipt = issue_receipt()

    assert result.execution_result.output["ticket"] == "SECRET-1234"
    assert receipt["execution"]["output_hash"].startswith("sha256:")
    assert "SECRET-1234" not in canonical_json(receipt)
    assert "customer_email" not in canonical_json(receipt)


def test_scores_are_stored_as_q6_integers_only():
    _, _, receipt = issue_receipt()

    candidate = receipt["candidates"][0]
    assert candidate["confidence_q6"] == 910000
    assert all(isinstance(v, int) for k, v in candidate.items() if k.endswith("_q6"))
    assert not any(isinstance(v, float) for v in candidate.values())
    assert receipt["runtime_config"]["threshold_q6"] == 500000


def test_runtime_config_digest_pins_contract_enforcement():
    registry = refund_registry()
    strict = build_runtime(registry, state_provider=lambda _: {"order_state": "pending"})
    ablation = KVRMRuntime(
        registry,
        StaticSelector(DecisionCandidate(action_id="refund_order", confidence=0.91)),
        DeterministicValidator(registry),
        OutputExecutor(),
        state_provider=lambda _: {"order_state": "pending"},
        enforce_registry_contract=False,
    )

    assert strict.runtime_config() != ablation.runtime_config()

    decision = strict.decide_and_execute(DecisionInput(case_id="c", features={"amount": 250.75}))
    strict_receipt = build_receipt(decision, registry=registry, runtime_config=strict.runtime_config())
    ablation_receipt = build_receipt(decision, registry=registry, runtime_config=ablation.runtime_config())

    assert (
        strict_receipt["runtime_config"]["config_digest"]
        != ablation_receipt["runtime_config"]["config_digest"]
    )


def test_canonical_form_is_byte_stable_under_key_reordering():
    _, _, receipt = issue_receipt()
    reordered = json.loads(json.dumps(receipt))
    reordered["decision"] = dict(reversed(list(reordered["decision"].items())))

    core = {f: receipt[f] for f in IN_DIGEST if f in receipt}
    reordered_core = {f: reordered[f] for f in IN_DIGEST if f in reordered}

    assert compute_receipt_id(core) == compute_receipt_id(reordered_core)


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf"), True, "0.5"])
def test_unquantizable_scores_are_refused_at_receipt_creation(value):
    with pytest.raises(ReceiptError):
        quantize_q6(value)


def test_quantize_q6_passes_through_absent_scores():
    assert quantize_q6(None) is None
    assert quantize_q6(0.910000) == 910000
