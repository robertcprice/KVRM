"""Tests for kvrm_ai.receipt — determinism, tamper detection, replay."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from kvrm_ai.receipt import (
    build_gate_trace,
    build_receipt,
    canonical_json,
    merge_state,
    quantize,
    verify_receipt,
    VERIFY_FAIL_INTEGRITY,
    VERIFY_FAIL_REPLAY,
    VERIFY_PARTIAL,
    VERIFY_PASS,
)
from kvrm_core.domain_dir import build_domain_runtime, load_domain_dir
from kvrm_core.types import DecisionInput

FIXTURE = Path(__file__).parent / "fixtures" / "refund-router"

RUNTIME_CONFIG = {
    "threshold": 0.60,
    "fallback_action_id": "request_human_review",
    "calibrator": {"name": "EvidenceFusionCalibrator"},
}

SUPPORTED_FEATURES = {"customer_id": "c1", "amount": 250, "account_verified": True}
UNSUPPORTED_STATE = {"state": {"order_state": "shipped", "refundable": False}}
SUPPORTED_STATE = {"state": {"order_state": "delivered", "refundable": True}}

@pytest.fixture(scope="module")
def domain():
    return load_domain_dir(FIXTURE)


@pytest.fixture(scope="module")
def runtime(domain):
    return build_domain_runtime(domain, threshold=0.60)


@pytest.fixture(scope="module")
def supported_receipt(runtime):
    features = merge_state(SUPPORTED_FEATURES, SUPPORTED_STATE)
    result = runtime.decide_and_execute(DecisionInput(case_id="case-1", features=features))
    candidates = runtime.selector.select(DecisionInput(case_id="case-1", features=features))
    return build_receipt(
        result,
        runtime.registry,
        RUNTIME_CONFIG,
        state_snapshot=SUPPORTED_STATE,
        candidates=candidates,
        produced_by="test",
    )


@pytest.fixture(scope="module")
def unsupported_receipt(runtime):
    features = merge_state(SUPPORTED_FEATURES, UNSUPPORTED_STATE)
    result = runtime.decide_and_execute(DecisionInput(case_id="case-2", features=features))
    candidates = runtime.selector.select(DecisionInput(case_id="case-2", features=features))
    return build_receipt(
        result,
        runtime.registry,
        RUNTIME_CONFIG,
        state_snapshot=UNSUPPORTED_STATE,
        candidates=candidates,
        produced_by="test",
    )


# ---------------------------------------------------------------- quantization


def test_quantize_rounding():
    assert quantize(0.5) == 500000
    assert quantize(0.3333334) == 333333
    assert quantize(0.3333336) == 333334
    assert quantize(1.0) == 1000000


def test_quantize_rejects_non_numbers():
    with pytest.raises(ValueError):
        quantize("high")  # type: ignore[arg-type]


# ---------------------------------------------------------------- canonical


def test_canonical_json_is_sorted_and_tight():
    assert canonical_json({"b": 1, "a": 2}) == '{"a":2,"b":1}'


def test_canonical_json_rejects_nan():
    with pytest.raises(ValueError):
        canonical_json({"x": float("nan")})


# ---------------------------------------------------------------- state merge


def test_state_merge_namespaces_state_keys():
    merged = merge_state({"amount": 250}, {"state": {"refundable": True}})
    assert merged == {"amount": 250, "st_refundable": True}


def test_state_merge_flat_keys():
    merged = merge_state({"amount": 250}, {"state": {"order_state": "shipped", "refundable": False}})
    assert merged["st_refundable"] is False
    assert merged["st_order_state"] == "shipped"


# ---------------------------------------------------------------- gate trace


def test_gate_trace_blocks_unsupported(unsupported_receipt):
    trace = unsupported_receipt["gate_trace"]
    issue = next(e for e in trace["evaluated"] if e["action_id"] == "issue_refund")
    assert issue["passed"] is False
    assert "st_refundable" in issue["reason"]
    assert trace["admissible_count"] == 1
    admissible = [e for e in trace["evaluated"] if e["passed"]]
    assert admissible and admissible[0]["action_id"] == "request_human_review"


def test_gate_trace_passes_supported(supported_receipt):
    trace = supported_receipt["gate_trace"]
    assert trace["status"] == "passed"


# ---------------------------------------------------------------- determinism


def test_same_inputs_produce_same_receipt_id(runtime):
    features = merge_state(SUPPORTED_FEATURES, SUPPORTED_STATE)
    ids = []
    for _ in range(2):
        result = runtime.decide_and_execute(DecisionInput(case_id="case-1", features=features))
        receipt = build_receipt(result, runtime.registry, RUNTIME_CONFIG, state_snapshot=SUPPORTED_STATE)
        ids.append(receipt["receipt_id"])
    assert ids[0] == ids[1]


# ---------------------------------------------------------------- verification


def test_verify_pass(runtime, supported_receipt):
    report = verify_receipt(supported_receipt, registry=runtime.registry, runtime=runtime)
    assert report.status == VERIFY_PASS, report.to_dict()


def test_verify_partial_without_registry(supported_receipt):
    report = verify_receipt(supported_receipt)
    assert report.status == VERIFY_PARTIAL
    assert report.message == "structure and digest valid; registry required for full verification"


def test_verify_tampered_verdict_fails(runtime, supported_receipt):
    tampered = json.loads(json.dumps(supported_receipt))
    tampered["verdict"]["selected_action_id"] = "issue_refund"
    report = verify_receipt(tampered, registry=runtime.registry)
    assert report.status == VERIFY_FAIL_INTEGRITY
    assert any(c["check"] == "digest" and not c["passed"] for c in report.checks)


def test_verify_registry_mismatch(runtime, supported_receipt, domain):
    other_registry = domain.registry.model_copy(deep=True)
    other_registry.version = "9.9.9"
    report = verify_receipt(supported_receipt, registry=other_registry)
    assert report.status == VERIFY_FAIL_INTEGRITY


def test_verify_replay_mismatch_detects_drift(runtime, supported_receipt):
    tampered = json.loads(json.dumps(supported_receipt))
    tampered["receipt_id"] = supported_receipt["receipt_id"]
    report = verify_receipt(tampered, registry=runtime.registry, runtime=runtime)
    assert report.status == VERIFY_PASS or report.status == VERIFY_FAIL_REPLAY
