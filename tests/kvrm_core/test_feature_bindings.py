"""Explicit parameter/context bindings are part of the registry contract."""
import pytest

from kvrm_core.registry import compute_registry_digest
from kvrm_core.types import ActionSpec, DecisionCandidate, RegistrySpec
from kvrm_core.validation import DeterministicValidator


def registry(binding=None):
    schema = {"type": "object", "properties": {"amount": {"type": "number"}},
              "x-kvrm-feature-bindings": {"amount": "requested"} if binding is None else binding}
    return RegistrySpec(registry_name="bindings", version="1", context_schema={"requested": {"type": "number"}},
                        actions=[ActionSpec(action_id="refund", name="Refund", description="Refund", parameters_schema=schema)])


def check(reg, parameters, features):
    return DeterministicValidator(reg).validate(DecisionCandidate(action_id="refund", confidence=1.0, parameters=parameters), features)


@pytest.mark.parametrize("amount,feature,valid", [(250,250,True),(250.0,250,True),(250,250.0,True),(251,250,False),(True,1,False),(1,True,False),(float('nan'),250,False)])
def test_explicit_typed_equality(amount, feature, valid):
    assert check(registry(), {"amount": amount}, {"requested": feature}).valid is valid


@pytest.mark.parametrize("binding", [[], "amount", {"unknown": "requested"}, {"amount": "unknown"}, {"amount": []}, {"amount": ""}])
def test_malformed_bindings_fail_closed(binding):
    result = check(registry(binding), {"amount": 250}, {"requested": 250})
    assert not result.valid
    assert result.reason == "invalid_feature_bindings"


@pytest.mark.parametrize("parameters,features,reason", [({}, {"requested":250}, "missing_bound_parameter:amount"), ({"amount":250}, {}, "missing_bound_feature:requested"), ({"amount":250}, None, "missing_bound_feature:requested")])
def test_bound_values_must_be_present(parameters, features, reason):
    assert check(registry(), parameters, features).reason == reason


def test_binding_requires_compatible_scalar_types():
    reg = registry()
    reg.context_schema["requested"] = {"type": "boolean"}
    assert check(reg, {"amount": 1}, {"requested": True}).reason == "invalid_feature_bindings"


def test_legacy_policy_has_no_inferred_binding_and_digest_covers_extension():
    reg = registry()
    bound_digest = compute_registry_digest(reg)
    del reg.actions[0].parameters_schema["x-kvrm-feature-bindings"]
    assert compute_registry_digest(reg) != bound_digest
    assert check(reg, {"amount": 1000000}, {"requested": 250}).valid


@pytest.mark.parametrize("amount,valid", [(-1,False),(0,True),(250,True),(500,True),(501,False)])
def test_numeric_parameter_bounds(amount, valid):
    reg = registry()
    reg.actions[0].parameters_schema["properties"]["amount"].update(minimum=0, maximum=500)
    assert check(reg, {"amount":amount}, {"requested":amount}).valid is valid
