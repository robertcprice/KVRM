"""Decision receipts: digest-bound, replayable evidence for KVRM decisions.

Implements docs/specs/DECISION_RECEIPT_SPEC.md v0.1.

A receipt is the machine-verifiable record of a single decision: what was
asked, what state was observed, which actions were considered, which verdict
was produced, and why. `receipt_id` is the SHA-256 of the canonical
decision-determining content — any tampering breaks the id. Verification
replays the gate and, when a runtime is provided, the full pipeline.
"""

from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import dataclass, field
from itertools import zip_longest
from typing import Any

from kvrm_core.registry import compute_registry_digest
from kvrm_core.support import evaluate_support_spec
from kvrm_core.types import DecisionCandidate, DecisionInput, DecisionResult, RegistrySpec

Q6 = 10**6

IN_DIGEST = [
    "receipt_version",
    "decision",
    "state_snapshot",
    "registry",
    "runtime_config",
    "candidates",
    "gate_trace",
    "verdict",
    "execution",
]

EXCLUDED_FROM_DIGEST = ["produced_by", "signatures", "anchors", "canonical"]

RECEIPT_VERSION = "0.1"
RECEIPT_PREFIX = "kvrx-"

VERIFY_PASS = "PASS"
VERIFY_FAIL_INTEGRITY = "FAIL_INTEGRITY"
VERIFY_FAIL_REPLAY = "FAIL_REPLAY"
VERIFY_PARTIAL = "VERIFY_PARTIAL"


class ReceiptError(ValueError):
    """Raised when a receipt cannot be built or parsed."""


def quantize(score: float) -> int:
    """Quantize a float score to fixed-point q6 (round to 1e-6)."""
    if score is None:
        raise ReceiptError("cannot quantize None score")
    if not isinstance(score, (int, float)) or isinstance(score, bool):
        raise ReceiptError(f"score must be a number, got {type(score).__name__}")
    return int(round(score * Q6))


def canonical_json(value: Any) -> str:
    """Canonical JSON: sorted keys, no whitespace, no NaN/Infinity."""
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False)


def sha256_hex(data: str) -> str:
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def hash_json(value: Any) -> str:
    return sha256_hex(canonical_json(value))


STATE_PREFIX = "st_"


def merge_state(features: dict[str, Any], state_snapshot: dict[str, Any] | None) -> dict[str, Any]:
    """Merge a state snapshot into request features under the reserved `st_` prefix.

    KVRM features are flat, scalar, and fully declared in the registry's
    `context_schema` (`reject_unknown_features=True`), and support-spec
    lookups treat `.` as nested traversal. The platform therefore maps every
    snapshot key to a flat `st_<key>` feature that registries must declare.
    Registries must not declare request features with the `st_` prefix.
    """
    merged = copy.deepcopy(features)
    if state_snapshot:
        state = state_snapshot.get("state") or {}
        for key, value in state.items():
            merged[f"{STATE_PREFIX}{key}"] = value
    return merged


def _candidate_to_dict(candidate: DecisionCandidate | dict[str, Any]) -> dict[str, Any]:
    if isinstance(candidate, DecisionCandidate):
        d: dict[str, Any] = {
            "action_id": candidate.action_id,
            "source": candidate.source,
        }
        if candidate.confidence is not None:
            d["confidence_q6"] = quantize(candidate.confidence)
        eff = candidate.effective_confidence()
        if eff is not None:
            d["effective_confidence_q6"] = quantize(eff)
        for key in ("agreement", "margin"):
            value = getattr(candidate, key)
            if value is not None:
                d[f"{key}_q6"] = quantize(value)
        return d
    d = {"action_id": candidate["action_id"], "source": candidate.get("source", "selector")}
    conf = candidate.get("confidence")
    if conf is not None:
        d["confidence_q6"] = quantize(conf)
    eff = candidate.get("effective_confidence") or conf
    if eff is not None:
        d["effective_confidence_q6"] = quantize(eff)
    for key in ("agreement", "margin"):
        value = candidate.get(key)
        if value is not None:
            d[f"{key}_q6"] = quantize(value)
    return d


def build_gate_trace(registry: RegistrySpec, merged_features: dict[str, Any]) -> dict[str, Any]:
    """Re-evaluate every action's support spec; pure function over (registry, features).

    `status` is "blocked" only when NO action is admissible. The fallback /
    handoff action typically has no support spec and always passes, so a
    blocked primary action shows up as `admissible_count == 1` with the
    fallback as the only admissible entry — the per-action entries tell the
    real story.
    """
    evaluated = []
    admissible = 0
    for action in registry.actions:
        passed, reason = evaluate_support_spec(action.support_spec, merged_features)
        if passed:
            admissible += 1
        entry: dict[str, Any] = {"action_id": action.action_id, "passed": bool(passed)}
        if reason:
            entry["reason"] = reason
        evaluated.append(entry)
    return {"status": "blocked" if admissible == 0 else "passed", "admissible_count": admissible, "evaluated": evaluated}


def build_receipt(
    decision_result: DecisionResult,
    registry: RegistrySpec,
    runtime_config: dict[str, Any],
    *,
    state_snapshot: dict[str, Any] | None = None,
    candidates: list[DecisionCandidate | dict[str, Any]] | None = None,
    produced_by: str | None = None,
    include_execution_output: bool = False,
) -> dict[str, Any]:
    """Build a receipt from a decision result (see spec §3).

    `runtime_config` must be embeddable JSON (threshold, fallback_action_id,
    calibrator settings, post_hoc_scaler, ...). Its digest is computed over
    the canonical form minus the `config_digest` key.
    """
    audit = decision_result.audit_record
    merged = merge_state(audit.input_features, state_snapshot)

    config = copy.deepcopy(runtime_config)
    config_digest = hash_json({k: v for k, v in config.items() if k != "config_digest"})
    config["config_digest"] = config_digest

    receipt = {
        "receipt_version": RECEIPT_VERSION,
        "decision": {
            "case_id": audit.case_id,
            "requested_at": None,  # populated by callers with an ISO timestamp; None excluded below
            "input_features": audit.input_features,
        },
        "state_snapshot": state_snapshot,
        "registry": {
            "registry_name": registry.registry_name,
            "version": registry.version,
            "digest": compute_registry_digest(registry),
        },
        "runtime_config": config,
        "candidates": [_candidate_to_dict(c) for c in (candidates or [])],
        "gate_trace": build_gate_trace(registry, merged),
        "verdict": {
            "final_status": audit.final_status.value,
            "selected_action_id": audit.selected_action_id,
            "abstained": audit.abstained,
            "fallback_used": audit.fallback_used,
            "validation_reason": audit.validation_reason,
            "confidence_q6": quantize(audit.confidence) if audit.confidence is not None else None,
        },
        "execution": {
            "status": audit.execution_status,
            "output_hash": None,
            "reason": decision_result.execution_result.reason
            if decision_result.execution_result
            else None,
        },
        "signatures": [],
        "anchors": [],
    }

    if include_execution_output and decision_result.execution_result and decision_result.execution_result.output:
        receipt["execution"]["output_hash"] = hash_json(decision_result.execution_result.output)

    receipt["receipt_id"] = RECEIPT_PREFIX + hash_json(
        {k: receipt[k] for k in IN_DIGEST if receipt.get(k) is not None}
    )
    if produced_by:
        receipt["produced_by"] = produced_by
    receipt["canonical"] = {
        "serializer": f"kvrm-ai-receipt-{RECEIPT_VERSION}",
        "float_quantization": "q6",
        "in_digest": IN_DIGEST,
        "excluded_from_digest": EXCLUDED_FROM_DIGEST,
    }
    return receipt


def _core_of(receipt: dict[str, Any]) -> dict[str, Any]:
    return {k: receipt[k] for k in IN_DIGEST if receipt.get(k) is not None}


@dataclass
class VerificationReport:
    status: str
    checks: list[dict[str, Any]] = field(default_factory=list)
    message: str | None = None
    # Checks that apply to this receipt but were not performed. A report with
    # anything here is never PASS.
    not_run: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        report = {"status": self.status, "checks": self.checks, "message": self.message}
        if self.not_run:
            report["not_run"] = self.not_run
        return report


def _fail(report: VerificationReport, check: str, message: str, status: str = VERIFY_FAIL_INTEGRITY) -> VerificationReport:
    report.checks.append({"check": check, "passed": False, "message": message})
    report.status = status
    report.not_run = []  # the failure is the result; verification stopped here
    return report


def _recorded_scores(receipt: dict[str, Any]) -> tuple[list[tuple[str, int]], bool]:
    """Recorded (action_id, confidence_q6) pairs, and whether every score is comparable.

    An action may appear more than once, so this stays a list. A candidate that
    is malformed, or that records other q6 scores without `confidence_q6`,
    cannot be compared.
    """
    scores: list[tuple[str, int]] = []
    comparable = True
    for entry in receipt.get("candidates") or []:
        if not isinstance(entry, dict) or not isinstance(entry.get("action_id"), str):
            comparable = False
        elif isinstance(entry.get("confidence_q6"), int):
            scores.append((entry["action_id"], entry["confidence_q6"]))
        elif any(key.endswith("_q6") for key in entry):
            comparable = False
    return scores, comparable


def _optional_checks(receipt: dict[str, Any]) -> list[str]:
    """Checks that apply only when the receipt records something to compare."""
    checks = []
    scores, comparable = _recorded_scores(receipt)
    if scores or not comparable:
        checks.append("scores")
    if (receipt.get("execution") or {}).get("output_hash"):
        checks.append("execution")
    return checks


def verify_receipt(
    receipt: dict[str, Any],
    *,
    registry: RegistrySpec | None = None,
    runtime: Any | None = None,
) -> VerificationReport:
    """Verify a receipt (spec §7). Returns a VerificationReport.

    - `registry`: the registry to check against. Missing registry → the
      structure is checked but replay is impossible (VERIFY_PARTIAL).
    - `runtime`: optional KVRMRuntime used to replay the decision and compare
      the verdict. If absent, only the gate trace is re-evaluated and the
      best possible result is VERIFY_PARTIAL.

    PASS means every check that applies to the receipt ran and succeeded. A
    check that applies but could not run is listed in `not_run`, and the status
    is VERIFY_PARTIAL (KVRM-COR-003).
    """
    report = VerificationReport(status=VERIFY_PASS)

    # 1. version support
    if receipt.get("receipt_version") != RECEIPT_VERSION:
        return _fail(report, "version", f"unsupported receipt_version {receipt.get('receipt_version')!r}")

    # 2. digest integrity
    expected_id = RECEIPT_PREFIX + hash_json(_core_of(receipt))
    if receipt.get("receipt_id") != expected_id:
        return _fail(report, "digest", "receipt_id does not match canonical content")
    report.checks.append({"check": "digest", "passed": True, "message": "receipt_id matches canonical content"})

    if registry is None:
        report.status = VERIFY_PARTIAL
        report.checks.append({"check": "registry", "passed": False, "message": "no registry supplied; replay impossible"})
        report.not_run = ["registry", "gate_trace", "replay", *_optional_checks(receipt)]
        report.message = "structure and digest valid; registry required for full verification"
        return report

    # 3. registry match — always recompute; the stored `digest` field may be stale
    actual_digest = compute_registry_digest(registry)
    if actual_digest != receipt["registry"]["digest"]:
        return _fail(report, "registry", f"registry digest mismatch (recorded {receipt['registry']['digest']}, loaded {actual_digest})")
    report.checks.append({"check": "registry", "passed": True, "message": "registry digest matches"})

    # 4. gate trace replay
    merged = merge_state(receipt["decision"]["input_features"], receipt.get("state_snapshot"))
    recorded_trace = receipt.get("gate_trace")
    if not recorded_trace:
        report.not_run.append("gate_trace")
    else:
        replayed = build_gate_trace(registry, merged)
        recorded_actions = recorded_trace.get("evaluated", [])
        mismatches = [
            (a, b) for a, b in zip_longest(replayed["evaluated"], recorded_actions, fillvalue={})
            if a.get("action_id") != b.get("action_id") or a.get("passed") != b.get("passed")
        ]
        if mismatches:
            return _fail(report, "gate_trace", f"support gate replay differs on {len(mismatches)} action(s)", VERIFY_FAIL_REPLAY)
        report.checks.append({"check": "gate_trace", "passed": True, "message": "support gate re-evaluates identically"})

    # 5. full pipeline replay (optional runtime)
    if runtime is None:
        report.not_run += ["replay", *_optional_checks(receipt)]
    else:
        merged = merge_state(receipt["decision"]["input_features"], receipt.get("state_snapshot"))
        proposed_action = receipt.get("decision", {}).get("proposed_action")
        try:
            if proposed_action:
                from .gate import gate_tool_call

                replay = gate_tool_call(
                    runtime,
                    case_id=receipt["decision"]["case_id"],
                    features=receipt["decision"]["input_features"],
                    action_id=proposed_action,
                    parameters=receipt["decision"].get("proposed_parameters"),
                    state_snapshot=receipt.get("state_snapshot"),
                )
                replay_verdict: dict[str, Any] = {
                    "status": replay.status,
                    "action_id": replay.action_id,
                }
                recorded = receipt["verdict"]
                if replay_verdict["status"] != recorded.get("status") or replay_verdict["action_id"] != recorded.get("action_id"):
                    return _fail(
                        report,
                        "replay",
                        f"gate verdict mismatch: recorded {recorded.get('status')}/{recorded.get('action_id')}, "
                        f"replayed {replay.status}/{replay.action_id}",
                        VERIFY_FAIL_REPLAY,
                    )
                report.checks.append({"check": "replay", "passed": True, "message": "gate verdict reproduces"})
            else:
                replay_input = DecisionInput(
                    case_id=receipt["decision"]["case_id"],
                    features=merged,
                )
                replay = runtime.decide_and_execute(replay_input)
                recorded = receipt["verdict"]
                if replay.final_status.value != recorded["final_status"] or replay.selected_action_id != recorded["selected_action_id"]:
                    return _fail(
                        report,
                        "replay",
                        f"verdict mismatch: recorded {recorded['final_status']}/{recorded['selected_action_id']}, "
                        f"replayed {replay.final_status.value}/{replay.selected_action_id}",
                        VERIFY_FAIL_REPLAY,
                    )
                report.checks.append({"check": "replay", "passed": True, "message": "pipeline verdict reproduces"})
        except Exception as exc:  # noqa: BLE001 — any replay failure is reported honestly
            return _fail(report, "replay", f"replay raised {type(exc).__name__}: {exc}", VERIFY_FAIL_REPLAY)

        recorded_scores, comparable = _recorded_scores(receipt)
        if recorded_scores or not comparable:
            unmatched = [] if comparable else ["a candidate without a comparable score"]
            try:
                select_input = DecisionInput(case_id=receipt["decision"]["case_id"], features=merged)
                fresh: dict[str, list[int]] = {}
                for cand in runtime.selector.select(select_input):
                    if cand.confidence is not None:
                        fresh.setdefault(cand.action_id, []).append(quantize(cand.confidence))
                for action_id, recorded_q6 in recorded_scores:
                    pool = fresh.get(action_id)
                    if not pool:
                        unmatched.append(action_id)
                        continue
                    nearest = min(pool, key=lambda q6: abs(q6 - recorded_q6))
                    delta = abs(nearest - recorded_q6)
                    if delta > 1:
                        return _fail(
                            report,
                            "scores",
                            f"candidate {action_id} confidence q6 drift {delta}",
                            VERIFY_FAIL_REPLAY,
                        )
                    pool.remove(nearest)
            except Exception as exc:  # noqa: BLE001
                report.checks.append({"check": "scores", "passed": False, "message": f"score comparison skipped: {type(exc).__name__}"})
                report.not_run.append("scores")
            else:
                if unmatched:
                    report.checks.append({"check": "scores", "passed": False, "message": f"no replayed score for: {', '.join(unmatched)}"})
                    report.not_run.append("scores")
                else:
                    report.checks.append({"check": "scores", "passed": True, "message": "candidate scores within q6 tolerance"})

    # 6. execution output hash (v0.1: verified only when output is included and runtime exposes it)
    execution = receipt.get("execution") or {}
    if execution.get("output_hash") and runtime is not None:
        result = getattr(replay, "execution_result", None)
        if result and result.output is not None:
            if hash_json(result.output) != execution["output_hash"]:
                return _fail(report, "execution", "execution output hash mismatch", VERIFY_FAIL_REPLAY)
            report.checks.append({"check": "execution", "passed": True, "message": "execution output hash matches"})
        else:
            report.not_run.append("execution")

    if report.not_run:
        report.status = VERIFY_PARTIAL
        report.message = f"no check failed, but not every check ran; not run: {', '.join(report.not_run)}"
    else:
        report.message = "receipt verified"
    return report
