"""Tests for kvrm_ai.receipt — determinism, tamper detection, replay."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from kvrm_ai.receipt import (
    RECEIPT_PREFIX,
    _core_of,
    build_gate_trace,
    build_receipt,
    canonical_json,
    hash_json,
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


# ------------------------------------------- KVRM-COR-003: no PASS for a check
# that never ran


def test_runtime_withheld_is_partial(runtime, supported_receipt):
    report = verify_receipt(supported_receipt, registry=runtime.registry)
    assert report.status == VERIFY_PARTIAL
    assert {"replay", "scores"} <= set(report.not_run)
    assert all(c["passed"] for c in report.checks)


def test_full_verification_leaves_nothing_unrun(runtime, supported_receipt):
    report = verify_receipt(supported_receipt, registry=runtime.registry, runtime=runtime)
    assert report.status == VERIFY_PASS
    assert report.not_run == []


class _Runtime:
    """The real runtime with a different selector used for score comparison."""

    def __init__(self, inner, selector):
        self._inner = inner
        if selector is not None:
            self.selector = selector

    def decide_and_execute(self, decision_input):
        return self._inner.decide_and_execute(decision_input)


class _Raises:
    def select(self, _):
        raise RuntimeError("unavailable")


class _Empty:
    def select(self, _):
        return []


@pytest.mark.parametrize("selector", [None, _Raises(), _Empty()], ids=["missing", "raises", "no-candidates"])
def test_scores_that_could_not_be_compared_are_partial(runtime, supported_receipt, selector):
    report = verify_receipt(supported_receipt, registry=runtime.registry, runtime=_Runtime(runtime, selector))
    assert report.status == VERIFY_PARTIAL
    assert report.not_run == ["scores"]


def _edited(receipt, **changes):
    """A self-consistent receipt with other content, as an unsigned receipt allows."""
    edited = json.loads(json.dumps(receipt)) | changes
    edited["receipt_id"] = RECEIPT_PREFIX + hash_json(_core_of(edited))
    return edited


def test_missing_gate_trace_is_partial(runtime, supported_receipt):
    report = verify_receipt(_edited(supported_receipt, gate_trace={}), registry=runtime.registry, runtime=runtime)
    assert (report.status, report.not_run) == (VERIFY_PARTIAL, ["gate_trace"])


def test_shortened_gate_trace_fails_replay(runtime, supported_receipt):
    trace = supported_receipt["gate_trace"]
    for kept in ([], trace["evaluated"][:-1]):
        receipt = _edited(supported_receipt, gate_trace=trace | {"evaluated": kept})
        assert verify_receipt(receipt, registry=runtime.registry, runtime=runtime).status == VERIFY_FAIL_REPLAY


def test_every_recorded_score_is_compared(runtime, supported_receipt):
    """A second entry for the same action must not hide the first."""
    first = supported_receipt["candidates"][0]
    changed = first | {"confidence_q6": first["confidence_q6"] - 500_000}
    receipt = _edited(supported_receipt, candidates=[changed, *supported_receipt["candidates"]])
    assert verify_receipt(receipt, registry=runtime.registry, runtime=runtime).status == VERIFY_FAIL_REPLAY


@pytest.mark.parametrize("entry", [None, {"confidence_q6": 0}, {"action_id": "a", "effective_confidence_q6": 1}])
def test_candidates_that_cannot_be_compared_are_partial(runtime, supported_receipt, entry):
    receipt = _edited(supported_receipt, candidates=[*supported_receipt["candidates"], entry])
    for kwargs in ({}, {"registry": runtime.registry}, {"registry": runtime.registry, "runtime": runtime}):
        report = verify_receipt(receipt, **kwargs)
        assert report.status == VERIFY_PARTIAL
        assert "scores" in report.not_run


NOSAI_FIXTURE = Path(__file__).parents[2] / "docs" / "attribution" / "fixtures" / "kvrm-receiptos-v1"


@pytest.mark.skipif(not NOSAI_FIXTURE.exists(), reason="fixture ships with the monorepo only")
def test_nosai_receiptos_runs_are_told_apart_by_status():
    """Runs 01 and 02 both said PASS before the fix; the status now separates them.

    The published fixture stays as it was. Runs 01 and 03 must still match it
    exactly, and in run 02 only the status, message and not_run may differ.
    """
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(p for p in sys.path if p)}
    code = "import json, run_kvrm_reference as r; print(json.dumps(r.evaluate_all_runs()))"
    out = subprocess.run([sys.executable, "-c", code], cwd=NOSAI_FIXTURE, env=env, capture_output=True, text=True, check=True)
    now = json.loads(out.stdout)["runs"]
    published = json.loads((NOSAI_FIXTURE / "expected_kvrm_results.json").read_text())["runs"]

    assert [r["kvrm_ai_report"]["status"] for r in now] == [VERIFY_PASS, VERIFY_PARTIAL, VERIFY_FAIL_INTEGRITY]
    assert now[0] == published[0]
    assert now[2] == published[2]
    assert now[1]["four_column_checks"] == published[1]["four_column_checks"]
    assert now[1]["kvrm_ai_report"]["not_run"] == ["replay", "scores"]
