# Explicit action-parameter bindings

A support rule constrains context, not arbitrary proposed parameters. To tie an
execution parameter to a governed scalar context feature, declare the mapping in
the action's `parameters_schema`:

```json
{
  "type": "object",
  "properties": {"amount": {"type": "number", "minimum": 0, "maximum": 500}},
  "required": ["amount"],
  "x-kvrm-feature-bindings": {"amount": "requested_amount"}
}
```

`requested_amount` must be declared in the registry's `context_schema`. The
mapping is parameter name → feature name (including an explicitly declared state
feature if desired). Bound parameters and features must both be present, have
compatible scalar types, and be equal. Numeric `250` and `250.0` are deliberately
equivalent for number schemas; booleans are never numbers. Integer schemas still
require integers. Strings and booleans bind only to their own type. Object/array
bindings, unknown names, malformed mappings, and incompatible types fail closed.
`minimum` and `maximum` are enforced for numeric parameter schemas.

The extension is already included in the registry digest. **Deployed policies
must receive a new immutable version when bindings or bounds change.** The local
refund-router test fixture retains version 1.0.0 because it is not a deployed
policy. Registries without the extension retain legacy behavior: there is no
implicit binding just because parameter and feature names match. Policy authors
must explicitly bind every safety-relevant execution argument.

The product gate now calls `KVRMRuntime.validate_candidate`, a non-executing API
that preserves the runtime-owned registry snapshot, configured preconditions,
context validation, and mutation/exception checks. Runtimes with disabled contract
enforcement or unavailable/incompatible validation fail closed. This API consumes
already-resolved features and does not acquire trusted state or authorize a later
execution after state has changed.

Raw caller `features` must not contain keys beginning with the reserved `st_`
prefix. The product gate rejects such invocations with `GateError` before merging
state (HTTP callers receive the existing invalid-input response). State must be
supplied separately as `state_snapshot`; this prevents namespace spoofing and
receipt replay omissions. This is a request-shape boundary, **not** a claim that
a caller-supplied snapshot is independently trusted or fresh.

## Remaining limitations

This is not an end-to-end execution gateway or a claim of production safety.
Confidence can still come from a selected candidate other than the proposed
action. `require_confidence=False` is not yet represented/replayed in the product
receipt configuration. Arbitrary Python preconditions require the same configured
runtime to reproduce; the registry digest alone does not serialize their logic or
external dependencies. These gaps need separate scoped fixes before broad claims.
