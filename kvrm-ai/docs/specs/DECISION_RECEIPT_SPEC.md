# KVRM Decision Receipt Specification

**Version:** 0.1 (draft)
**Status:** proposal — keystone for the Layer-1 product (engine + evidence)
**Owner:** KVRM core
**Related:** `KVRM_REGISTRY_SCHEMA.md`, `KVRM_CORE_SPEC.md`, `kvrm-core/src/kvrm_core/types.py`, `kvrm-core/src/kvrm_core/receipt.py`, `kvrm-ai/src/kvrm_ai/receipt.py`, `kvrm-ai/src/kvrm_ai/gate.py`
**License:** MIT (code), CC-BY-4.0 (specification) — see `LICENSE`

---

## 1. Purpose

A Decision Receipt is the machine-verifiable record of a single KVRM decision:
what was asked, what state was observed, which actions were considered, which
verdict was produced, and why. A receipt must be **replayable**: given the
receipt plus the registry it references, an independent verifier re-derives the
same verdict without trusting the issuer.

The audit log (`AuditRecord`) records what happened. The receipt additionally
provides the *evidence contract*: a canonical, digest-bound artifact that can
be stored, exported, anchored to a ledger (Layer 3), and shown to a regulator.
The difference is the promise — receipts are **self-consistent and
replay-checkable**.

Non-goals for v0.1: cryptographic authenticity (signing), on-chain anchoring,
and PII redaction. Each is reserved below.

## 2. Design principles

1. **Self-contained.** A receipt must not depend on the issuer's database or
   runtime state; only on the registry it references and (optionally) the
   embedded runtime config.
2. **Digest-bound.** `receipt_id` is derived from the decision-determining
   content. Any tampering with content breaks the id.
3. **Deterministic replay.** The verdict (selection + gate + validation)
   reproduces byte-exact against the recorded inputs. Scores are quantized so
   float variance cannot break verification.
4. **State-aware.** The receipt records the state snapshot the gate evaluated
   against, not just request features — otherwise "why was this blocked?" has
   no evidence.
5. **Cheap and small.** A receipt is a few KB of JSON. Executed outputs are
   referenced by hash, not embedded (opt-in embedding allowed).
6. **Extensible.** Reserved blocks for signatures and ledger anchors allow
   Layer 3 without a format break.
7. **Verifiable by CLI and by code.** `kvrm verify` is the reference
   verifier; the verification algorithm is fully specified below so others can
   implement it.

## 3. Envelope structure

```json
{
  "receipt_version": "0.1",
  "receipt_id": "kvrx-<sha256 hex of canonical core>",
  "produced_by": "kvrm-core/0.4.0",
  "decision": {
    "case_id": "call-7f3a9",
    "requested_at": "2026-08-12T10:00:00.000Z",
    "input_features": {
      "risk_level": "high",
      "amount": 250,
      "account_verified": true
    },
    "proposed_action": "issue_refund",
    "proposed_parameters": {"amount": 250}
  },
  "state_snapshot": {
    "provider": "order-service",
    "provider_version": "1.2.0",
    "fetched_at": "2026-08-12T10:00:00.010Z",
    "state": {
      "order_state": "shipped",
      "refundable": false
    }
  },
  "registry": {
    "registry_name": "finance-risk-router",
    "version": "1.0.0",
    "digest": "sha256:<hex>"
  },
  "runtime_config": {
    "config_digest": "sha256:<hex>",
    "threshold": 0.5,
    "fallback_action_id": "request_human_review",
    "calibrator": {
      "name": "evidence_fusion",
      "bonus_agreement": 0.02,
      "bonus_margin": 0.01,
      "bonus_specificity": 0.005,
      "penalty_ambiguity": 0.03
    },
    "post_hoc_scaler": null
  },
  "candidates": [
    {
      "action_id": "approve_refund",
      "source": "hybrid",
      "confidence_q6": 910000,
      "effective_confidence_q6": 910000,
      "agreement_q6": 833333,
      "margin_q6": 416666
    }
  ],
  "gate_trace": {
    "status": "passed",
    "filtered_count": 3,
    "evaluated": [
      {"action_id": "approve_refund", "passed": true, "path": "/all[0]"},
      {"action_id": "escalate", "passed": true, "path": "/all[1]"}
    ]
  },
  "verdict": {
    "status": "blocked",
    "action_id": "issue_refund",
    "allowed": false,
    "support_passed": false,
    "confidence_met": true,
    "confidence_q6": 910000,
    "validation_reason": null,
    "reason": "unsupported_features:support_spec.all[0]:st_refundable:eq"
  },
  "execution": {
    "status": "not_executed",
    "output_hash": null,
    "reason": "unsupported_features:support_spec.all[0]:st_refundable:eq"
  },
  "signatures": [],
  "anchors": [],
  "canonical": {
    "serializer": "kvrm-receipt-0.1",
    "float_quantization": "q6",
    "in_digest": [
      "receipt_version", "decision", "state_snapshot", "registry",
      "runtime_config", "candidates", "gate_trace", "verdict", "execution"
    ],
    "excluded_from_digest": ["produced_by", "signatures", "anchors"]
  }
}
```

## 4. Field reference

| Field | Required | In digest | Notes |
|---|---|---|---|
| `receipt_version` | yes | yes | Spec version; must be supported by verifier |
| `receipt_id` | yes | (derived) | `kvrx-` + sha256 hex of canonical core; self-certifying |
| `produced_by` | no | no | Issuer software version, informational |
| `decision.input_features` | yes | yes | Request-derived features; canonical JSON, sort_keys. Never `st_`-prefixed |
| `decision.proposed_action` | no | yes | Gate mode: the action the agent proposed (tool being called) |
| `decision.proposed_parameters` | no | yes | Gate mode: the agent's proposed parameters for the call |
| `decision.requested_at` | yes | yes | ISO-8601 UTC |
| `state_snapshot` | no | yes | Absent for feature-only registries |
| `registry` | yes | yes | name/version/digest — verifier must supply the registry |
| `runtime_config` | yes | yes | Embedded so receipts are self-contained; small |
| `candidates[]` | yes | yes | Quantized scores only (see §5) |
| `gate_trace` | no | yes | Per-action support evaluation results, pure function output; includes `admissible_count` |
| `verdict` | yes | yes | The decision-determining result (gate or router shape) |
| `execution` | yes | yes | Status + hash of executed output, not the output itself |
| `signatures` | no | no | Reserved; empty in v0.1 |
| `anchors` | no | no | Reserved; empty until Layer 3 |
| `canonical` | yes | no | Serialization metadata; informative |

**State namespace rule.** KVRM features are flat, scalar, and fully declared
in the registry's `context_schema` (the runtime rejects undeclared features),
and support-spec lookups treat `.` as nested traversal. State-provider keys
are therefore mapped to a reserved flat `st_` prefix: snapshot key
`refundable` becomes feature `st_refundable`, which the registry must declare
in `context_schema`. Registries must not declare request features with the
`st_` prefix. `merge_state()` applies the mapping; the receipt records the
raw snapshot in `state_snapshot.state` and the merged view is implied.

**Two verdict shapes.** Router mode (decide between candidate actions) records
`final_status` / `selected_action_id` / `abstained` / `fallback_used`. Gate
mode (agent proposes one tool call) records `status` (`allowed` / `blocked` /
`abstained`) / `action_id` / `allowed` / `support_passed` / `confidence_met`.
Both modes share the digest contract; `kvrm verify` replays whichever shape
the receipt carries.

**Candidate quantization.** All scores are stored as fixed-point integers,
`round(score * 10^6)` (q6), named with a `_q6` suffix. Raw floats are never
stored in digest-covered fields.

## 5. Canonical serialization

The canonical form of any digest-covered value is:

1. JSON, `sort_keys=True`, `ensure_ascii=True`, no whitespace beyond separators.
2. Numbers: integers and q6 integers only in digest-covered fields. Reject
   `NaN`/`Infinity` at receipt creation.
3. Arrays keep order; objects are sorted by key. Nested keys sorted at every
   level.
4. A `sha256` field is the lowercase hex of the canonical UTF-8 bytes.

`receipt_id = "kvrx-" + sha256(canonical({receipt_version, decision,
state_snapshot, registry, runtime_config, candidates, gate_trace, verdict,
execution}))` — i.e., exactly the `in_digest` list.

## 6. Determinism contract

**Guarantee (absolute):** re-running the pipeline with (a) the registry whose
digest is recorded, (b) the embedded `runtime_config`, (c) the recorded
`input_features` and `state_snapshot`, produces the **same `verdict`** —
identical `final_status`, `selected_action_id`, `abstained`, `fallback_used`,
and `validation_reason`.

Why this holds:

- `evaluate_support_spec(spec, features)` is a pure function over booleans and
  comparisons (`eq`, `in`, `gt`, `lte`...) — no floats in gate math.
- Registry validation is deterministic (schema + digest checks).
- The only float-sensitive stage is the evidence-fusion calibrator. The
  receipt therefore pins candidate selection two ways: `candidates[]` records
  the q6 quantized scores, and replay compares re-derived scores against them
  within tolerance (see below).

**Guarantee (tolerance-bound):** re-derived per-candidate q6 scores match the
recorded values to within 1 q6 unit (±1e-6). This tolerates platform float
implementation differences while making tampering with scores detectable.

**Verification semantics** (what `kvrm verify` reports):

- `PASS` — digest valid, registry matches, gate trace re-evaluates identically,
  verdict reproduces, and every other check that applies to the receipt ran.
- `FAIL_INTEGRITY` — digest or registry mismatch (content tampered).
- `FAIL_REPLAY` — digest valid but the pipeline no longer reproduces the
  verdict (registry or runtime drifted; investigation required).
- `VERIFY_PARTIAL` — no check failed, but at least one that applies was not
  run, for example because the registry or runtime was not available to the
  verifier. The report names the checks that did not run.

## 7. Verification algorithm (`kvrm verify receipt.json --registry reg.json`)

1. Parse receipt; reject unknown `receipt_version`.
2. Rebuild canonical core from the `in_digest` fields; recompute sha256;
   compare to `receipt_id`. Mismatch → `FAIL_INTEGRITY`.
3. Load the registry by `registry.name/version`; check its digest equals the
   recorded `registry.digest`. Missing/mismatch → `FAIL_INTEGRITY` (or
   `VERIFY_PARTIAL` if absent).
4. Re-evaluate every action's `support_spec` against the merged view
   (`input_features` + `state_snapshot.state`). Compare each action's pass/fail
   to `gate_trace.evaluated[]` when present. Mismatch → `FAIL_REPLAY`.
5. Re-run selection with the embedded `runtime_config`. Compare:
   - `final_status` and `selected_action_id` — exact equality; mismatch →
     `FAIL_REPLAY`.
   - per-candidate q6 scores — within ±1 q6; mismatch → `FAIL_REPLAY`.
6. If `execution.output_hash` is present and the executor is available,
   re-execute deterministically and compare the output hash.
7. Report the verdict and the evidence path used.

## 8. Security considerations

- **Consistency ≠ authenticity.** An unsigned receipt proves internal
  consistency, not that a trusted party issued it. Authenticity arrives with
  `signatures[]` (Ed25519 planned) in a later revision.
- **State truthfulness is out of scope.** The receipt records the snapshot it
  was given; it proves the *gate math*, not that the state was accurate.
  Freshness (`fetched_at`) and provider identity are recorded so the verifier
  can judge.
- **TOCTOU hazard.** State can change between fetch and execution. Mitigation:
  the validator may re-fetch before execute and, if changed, downgrade to
  fail-closed; the re-check result is recorded in `execution.reason`. This is
  an operational contract, not a receipt guarantee — documented here so
  implementers don't overclaim.
- **PII.** Digest-covered fields are stored in plaintext by design (replay
  requires the inputs). Deployments with PII obligations should pre-process
  inputs (feature derivation) so raw sensitive values never reach the record,
  or use the enterprise export path. Redaction-by-reference is future work.
- **Denial of service.** `receipt_id` is fixed-length and cheap to verify;
  do not parse untrusted receipts with recursive-descent parsers without depth
  limits.

## 9. Extensibility

| Block | v0.1 | Layer 3 (planned) |
|---|---|---|
| `signatures[]` | empty | Ed25519 issuer signatures; canonical signed bytes = canonical core + receipt_id |
| `anchors[]` | empty | batch ledger anchors: `{chain, txid, block, slot, batch_digest}` where `batch_digest` = merkle root over a day's `receipt_id`s |
| `state_snapshot` | JSON | plus optional TEE attestation reference |
| `candidates[]` | q6 scores | plus LG fact-hook results (`premise_checks[]`) |

**Anchoring contract for Layer 3:** anchoring commits `batch_digest`
(a Merkle root of `receipt_id`s) plus the first and last receipt id of the
batch. Individual receipts remain verifiable off-chain; the anchor provides
existence-at-time. No per-decision on-chain writes.

## 10. Implementation checklist (in-repo)

- [ ] `kvrm_core/receipt.py` — `build_receipt(decision_result, state_snapshot,
      runtime_config) -> dict`; enforces canonicalization + quantization.
- [ ] `kvrm_core/verify.py` extension — `verify_receipt(receipt, registry)
      -> VerificationReport` implementing §7.
- [ ] CLI: `kvrm receipt <domain> -f '<features>' --state <snapshot.json>`
      (emit) and `kvrm verify <receipt.json> --registry <reg.json>` (verify).
- [ ] Server: `POST /domains/{name}/route` returns the receipt; new
      `GET /receipts/{id}`; audit table gains `receipt_id` column.
- [ ] State provider interface: `StateProvider` protocol
      (`fetch(action, params) -> dict`), configured per action via
      `registry.context_schema.state_providers`.
- [ ] Golden-file suite: every benchmark case (682) emits a receipt; CI runs
      `kvrm verify` on all and asserts 100% `PASS`. Float-sensitive tests
      intentionally run on x86 and ARM CI runners.
- [ ] Migration: `AuditRecord` gains optional `state_snapshot` and
      `runtime_config_digest`; old records verify via feature-only path.
- [ ] Docs: worked example in `examples/receipts/`.
