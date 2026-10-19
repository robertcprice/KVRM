from __future__ import annotations

import math
from typing import Callable

from .support import evaluate_support_spec
from .types import DecisionCandidate, RegistrySpec, ValidationResult


class DeterministicValidator:
    """Validate candidates against registry schemas, support specs, and preconditions."""

    def __init__(self, registry: RegistrySpec, preconditions: dict[str, Callable[[dict], bool]] | None = None):
        self.registry = registry
        self.preconditions = preconditions or {}
        self._actions = {action.action_id: action for action in registry.actions}

    def validate(self, candidate: DecisionCandidate, features: dict | None = None) -> ValidationResult:
        """Check that the candidate's action, parameters, support spec, and preconditions are valid."""
        if candidate.action_id not in self._actions:
            return ValidationResult(valid=False, reason="unknown_action")
        action = self._actions[candidate.action_id]
        schema = action.parameters_schema or {}
        if schema.get("type", "object") != "object":
            return ValidationResult(valid=False, reason="invalid_parameter_schema")
        required = schema.get("required", [])
        properties = schema.get("properties", {})
        if not isinstance(required, list) or not isinstance(properties, dict):
            return ValidationResult(valid=False, reason="invalid_parameter_schema")
        if any(not isinstance(key, str) or key not in properties for key in required):
            return ValidationResult(valid=False, reason="invalid_parameter_schema")
        for key in required:
            if key not in candidate.parameters:
                return ValidationResult(valid=False, reason=f"missing_required_parameter:{key}")
        for key, value in candidate.parameters.items():
            if "properties" in schema and key not in properties:
                return ValidationResult(valid=False, reason=f"unexpected_parameter:{key}")
            property_schema = properties.get(key)
            if property_schema is not None and (
                not isinstance(property_schema, dict)
                or not _matches_parameter_schema(value, property_schema)
            ):
                return ValidationResult(valid=False, reason=f"invalid_parameter:{key}")
        binding_reason = self._validate_feature_bindings(schema, candidate.parameters, features)
        if binding_reason is not None:
            return ValidationResult(valid=False, reason=binding_reason)
        if features is None and action.support_spec:
            return ValidationResult(valid=False, reason="missing_features")
        if action.support_spec:
            supported, reason = evaluate_support_spec(action.support_spec, features)
            if not supported:
                return ValidationResult(valid=False, reason=f"unsupported_features:{reason}")
        if candidate.action_id in self.preconditions and not self.preconditions[candidate.action_id](candidate.parameters):
            return ValidationResult(valid=False, reason="precondition_failed")
        return ValidationResult(valid=True, reason=None)

    def _validate_feature_bindings(self, schema: dict, parameters: dict, features: dict | None) -> str | None:
        """Enforce explicit, digest-covered parameter -> scalar-context equality."""
        if "x-kvrm-feature-bindings" not in schema:
            return None  # Legacy registries do not implicitly bind matching names.
        bindings = schema["x-kvrm-feature-bindings"]
        if not isinstance(bindings, dict):
            return "invalid_feature_bindings"
        properties = schema.get("properties", {})
        context = self.registry.context_schema or {}
        scalar_types = {"string", "boolean", "integer", "number"}
        for parameter, feature in bindings.items():
            if (not isinstance(parameter, str) or not parameter
                    or parameter not in properties or not isinstance(properties[parameter], dict)
                    or not isinstance(feature, str) or not feature or feature not in context
                    or not isinstance(context[feature], dict)):
                return "invalid_feature_bindings"
            parameter_type = properties[parameter].get("type")
            feature_type = context[feature].get("type")
            if (parameter_type not in scalar_types or feature_type not in scalar_types
                    or (parameter_type != feature_type
                        and {parameter_type, feature_type} != {"number", "integer"})):
                return "invalid_feature_bindings"
            if parameter not in parameters:
                return f"missing_bound_parameter:{parameter}"
            if not isinstance(features, dict) or feature not in features:
                return f"missing_bound_feature:{feature}"
            # Typed validation prevents Python's True == 1 ambiguity; number
            # schemas deliberately accept equivalent int/float representations.
            if (not _matches_parameter_schema(parameters[parameter], properties[parameter])
                    or not _matches_parameter_schema(features[feature], context[feature])):
                return f"invalid_bound_value:{parameter}:{feature}"
            if parameters[parameter] != features[feature]:
                return f"parameter_feature_mismatch:{parameter}:{feature}"
        return None


def _matches_parameter_schema(value, schema: dict) -> bool:
    """Validate the small JSON-schema subset used by KVRM action parameters."""
    expected_type = schema.get("type")
    if expected_type not in {None, "string", "boolean", "integer", "number", "array", "object", "null"}:
        return False
    if expected_type == "string" and not isinstance(value, str):
        return False
    if expected_type == "boolean" and not isinstance(value, bool):
        return False
    if expected_type == "integer" and type(value) is not int:
        return False
    if expected_type == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return False
        if isinstance(value, float) and not math.isfinite(value):
            return False
    if expected_type == "array" and not isinstance(value, list):
        return False
    if expected_type == "object" and not isinstance(value, dict):
        return False
    if expected_type == "null" and value is not None:
        return False
    for bound, compare in (("minimum", lambda x, y: x >= y), ("maximum", lambda x, y: x <= y)):
        if bound not in schema:
            continue
        limit = schema[bound]
        if (expected_type not in {"integer", "number"}
                or isinstance(limit, bool) or not isinstance(limit, (int, float))
                or (isinstance(limit, float) and not math.isfinite(limit))
                or not compare(value, limit)):
            return False
    if "enum" in schema and value not in schema["enum"]:
        return False
    return True
