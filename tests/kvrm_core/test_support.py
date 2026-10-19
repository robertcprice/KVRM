from __future__ import annotations

from kvrm_core.support import evaluate_support_spec


def test_literal_dotted_key_wins_over_nested_traversal():
    spec = {"feature": "state.order_state", "op": "eq", "value": "pending"}
    assert evaluate_support_spec(spec, {"state.order_state": "pending"}) == (True, None)
    supported, reason = evaluate_support_spec(spec, {"state.order_state": "shipped"})
    assert supported is False
    assert reason == "support_spec:state.order_state:eq"


def test_nested_traversal_still_resolves_when_no_literal_key_exists():
    spec = {"feature": "payload.amount", "op": "gt", "value": 5}
    assert evaluate_support_spec(spec, {"payload": {"amount": 10}}) == (True, None)


def test_literal_key_takes_precedence_over_a_conflicting_nested_path():
    spec = {"feature": "state.order_state", "op": "eq", "value": "pending"}
    features = {"state.order_state": "pending", "state": {"order_state": "shipped"}}
    assert evaluate_support_spec(spec, features) == (True, None)
