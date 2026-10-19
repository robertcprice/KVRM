from __future__ import annotations

import pytest

from kvrm_core.context_schema import (
    build_registry_unsupported_predicate,
    evaluate_registry_context,
    evaluate_registry_gate,
    is_state_feature,
    merge_state_snapshot,
    split_state_features,
    validate_context_features,
    validate_context_schema,
)
from kvrm_core.types import RegistrySpec


def _demo_registry() -> RegistrySpec:
    return RegistrySpec(
        registry_name="demo",
        version="1.0.0",
        required_features=["risk_level", "score", "requires_handoff"],
        context_schema={
            "risk_level": {"type": "string", "enum": ["low", "medium", "high"]},
            "score": {"type": "number", "minimum": 0.0, "maximum": 1.0},
            "requires_handoff": {"type": "boolean"},
        },
        actions=[{"action_id": "noop", "name": "Noop", "description": "Noop"}],
    )


def test_evaluate_registry_context_accepts_valid_features():
    supported, reason = evaluate_registry_context(
        _demo_registry(),
        {"risk_level": "medium", "score": 0.7, "requires_handoff": False},
    )
    assert supported is True
    assert reason is None


def test_evaluate_registry_context_rejects_missing_required_feature():
    supported, reason = evaluate_registry_context(
        _demo_registry(),
        {"risk_level": "medium", "score": 0.7},
    )
    assert supported is False
    assert reason == "context:missing:requires_handoff"


def test_evaluate_registry_context_rejects_invalid_enum_and_unknown_feature():
    supported, reason = evaluate_registry_context(
        _demo_registry(),
        {"risk_level": "urgent", "score": 0.7, "requires_handoff": False, "extra": "nope"},
    )
    assert supported is False
    assert reason in {"context:unknown:extra", "context:enum:risk_level"}


@pytest.mark.parametrize("score", [True, float("nan"), float("inf"), float("-inf")])
def test_evaluate_registry_context_rejects_bool_and_non_finite_numbers(score):
    supported, reason = evaluate_registry_context(
        _demo_registry(),
        {"risk_level": "medium", "score": score, "requires_handoff": False},
    )
    assert supported is False
    assert reason == "context:type:score:number"


def test_registry_unsupported_predicate_composes_extra_rule():
    predicate = build_registry_unsupported_predicate(
        _demo_registry(),
        extra_predicate=lambda features: features["risk_level"] == "high" and features["score"] < 0.2,
    )
    assert predicate({"risk_level": "medium", "score": 0.7, "requires_handoff": False}) is False
    assert predicate({"risk_level": "high", "score": 0.1, "requires_handoff": False}) is True


def test_state_feature_prefix_detection():
    assert is_state_feature("state.order_state") is True
    assert is_state_feature("order_state") is False
    assert is_state_feature("stateful") is False


def test_split_state_features_strips_the_reserved_prefix():
    request, state = split_state_features(
        {"amount": 10.0, "state.order_state": "pending", "state.refundable": False}
    )
    assert request == {"amount": 10.0}
    assert state == {"order_state": "pending", "refundable": False}


def test_merge_state_snapshot_qualifies_provider_keys():
    merged, reason = merge_state_snapshot({"amount": 10.0}, {"order_state": "pending"})
    assert reason is None
    assert merged == {"amount": 10.0, "state.order_state": "pending"}


def test_merge_state_snapshot_accepts_already_qualified_keys():
    merged, reason = merge_state_snapshot({"amount": 10.0}, {"state.order_state": "pending"})
    assert reason is None
    assert merged == {"amount": 10.0, "state.order_state": "pending"}


def test_merge_state_snapshot_without_a_snapshot_is_a_passthrough():
    merged, reason = merge_state_snapshot({"amount": 10.0}, None)
    assert reason is None
    assert merged == {"amount": 10.0}


@pytest.mark.parametrize(
    ("request_features", "snapshot", "expected_reason"),
    [
        pytest.param(
            {"state.order_state": "pending"},
            {"order_state": "shipped"},
            "state_namespace:reserved_request_feature:state.order_state",
            id="request-forges-state",
        ),
        pytest.param({"amount": 1}, ["nope"], "state_namespace:snapshot_not_an_object", id="snapshot-not-object"),
        pytest.param({"amount": 1}, {3: "x"}, "state_namespace:snapshot_key_not_a_string", id="snapshot-key-type"),
        pytest.param({"amount": 1}, {"state.": "x"}, "state_namespace:snapshot_key_empty", id="snapshot-key-empty"),
        pytest.param({"amount": 1}, {"": "x"}, "state_namespace:snapshot_key_not_a_string", id="snapshot-key-blank"),
        pytest.param("not-a-dict", None, "state_namespace:request_not_an_object", id="request-not-object"),
    ],
)
def test_merge_state_snapshot_rejects_malformed_input(request_features, snapshot, expected_reason):
    merged, reason = merge_state_snapshot(request_features, snapshot)
    assert reason == expected_reason
    assert "state.order_state" not in merged or merged["state.order_state"] == "pending"


def test_validate_context_schema_rejects_a_bare_state_prefix_key():
    with pytest.raises(ValueError, match="must name a state feature"):
        validate_context_schema({"state.": {"type": "string"}})


def test_declared_state_features_survive_unknown_feature_rejection():
    schema = {
        "amount": {"type": "number"},
        "state.order_state": {"type": "string", "enum": ["pending", "shipped"]},
    }
    valid, reason = validate_context_features(
        schema, ["amount"], {"amount": 10.0, "state.order_state": "pending"}
    )
    assert (valid, reason) == (True, None)


def test_undeclared_state_features_are_still_rejected():
    valid, reason = validate_context_features(
        {"amount": {"type": "number"}}, ["amount"], {"amount": 10.0, "state.order_state": "pending"}
    )
    assert valid is False
    assert reason == "context:unknown:state.order_state"


def test_evaluate_registry_gate_covers_every_action():
    registry = _demo_registry()
    trace = evaluate_registry_gate(registry, {"risk_level": "low", "score": 0.2, "requires_handoff": False})
    assert [entry["action_id"] for entry in trace] == ["noop"]
    assert trace[0]["supported"] is True


def test_evaluate_registry_gate_reports_the_failing_leaf():
    registry = RegistrySpec(
        registry_name="gated",
        version="1.0.0",
        required_features=["risk_level"],
        context_schema={"risk_level": {"type": "string", "enum": ["low", "high"]}},
        actions=[
            {
                "action_id": "auto_approve",
                "name": "Auto Approve",
                "description": "Only for low risk.",
                "support_spec": {"feature": "risk_level", "op": "eq", "value": "low"},
            }
        ],
    )

    supported = evaluate_registry_gate(registry, {"risk_level": "low"})
    blocked = evaluate_registry_gate(registry, {"risk_level": "high"})

    assert supported[0] == {"action_id": "auto_approve", "supported": True}
    assert blocked[0]["supported"] is False
    assert blocked[0]["reason"] == "support_spec:risk_level:eq"
