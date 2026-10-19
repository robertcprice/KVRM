"""kvrm-ai CLI: build and verify decision receipts."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from kvrm_core.domain_dir import DomainDir, build_domain_runtime, load_domain_dir
from kvrm_core.types import DecisionInput

from . import __version__
from .gate import gate_tool_call, gate_to_receipt
from .receipt import build_receipt, merge_state, verify_receipt


def _load_runtime(domain_dir: str, threshold: float):
    domain: DomainDir = load_domain_dir(domain_dir)
    runtime = build_domain_runtime(domain, threshold=threshold)
    return domain, runtime


def cmd_receipt(args: argparse.Namespace) -> int:
    domain, runtime = _load_runtime(args.domain, args.threshold)
    try:
        features = json.loads(args.features)
    except json.JSONDecodeError as exc:
        print(f"error: --features is not valid JSON: {exc}", file=sys.stderr)
        return 2
    state = json.loads(args.state) if args.state else None
    merged = merge_state(features, state)

    decision_input = DecisionInput(case_id=args.case_id, features=merged)
    result = runtime.decide_and_execute(decision_input)

    try:
        fresh_candidates = runtime.selector.select(decision_input)
    except Exception:  # noqa: BLE001
        fresh_candidates = []

    runtime_config = {
        "threshold": runtime.threshold,
        "fallback_action_id": runtime.fallback_action_id,
        "calibrator": {
            "name": type(runtime.calibrator).__name__,
        },
    }

    receipt = build_receipt(
        result,
        runtime.registry,
        runtime_config,
        state_snapshot=state,
        candidates=fresh_candidates,
        produced_by=f"kvrm-ai/{__version__}",
    )

    payload = json.dumps(receipt, sort_keys=True, indent=2)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(payload + "\n", encoding="utf-8")
        print(f"receipt written to {out}")
    else:
        print(payload)
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    try:
        receipt = json.loads(Path(args.receipt).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"error: cannot read receipt: {exc}", file=sys.stderr)
        return 2

    registry = None
    runtime = None
    if args.registry:
        from kvrm_core.registry import load_registry

        registry = load_registry(args.registry)
    if args.domain:
        domain, runtime = _load_runtime(args.domain, args.threshold)
        if registry is None:
            registry = domain.registry

    report = verify_receipt(receipt, registry=registry, runtime=runtime)
    print(json.dumps(report.to_dict(), sort_keys=True, indent=2))
    return 0 if report.status.startswith("PASS") or report.status == "VERIFY_PARTIAL" else 1


def cmd_gate(args: argparse.Namespace) -> int:
    """Gate a proposed tool call: agent proposes action+params, engine decides."""
    domain, runtime = _load_runtime(args.domain, args.threshold)
    try:
        features = json.loads(args.features)
    except json.JSONDecodeError as exc:
        print(f"error: --features is not valid JSON: {exc}", file=sys.stderr)
        return 2
    state = json.loads(args.state) if args.state else None
    parameters = json.loads(args.params) if args.params else {}

    gated = gate_tool_call(
        runtime,
        case_id=args.case_id,
        features=features,
        action_id=args.action,
        parameters=parameters,
        state_snapshot=state,
    )
    receipt = gate_to_receipt(gated, runtime.registry, produced_by=f"kvrm-ai/{__version__}")

    if args.json_only:
        print(json.dumps({"status": gated.status, "reason": gated.reason}))
        return 0
    payload = json.dumps(receipt, sort_keys=True, indent=2)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(payload + "\n", encoding="utf-8")
        print(f"{gated.status}: {gated.reason or 'ok'} — receipt written to {out}")
    else:
        print(f"{gated.status}: {gated.reason or 'ok'}")
        print(payload)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="kvrm-ai", description="kvrm-ai — fail-closed action validator engine")
    parser.add_argument("--version", action="version", version=f"kvrm-ai {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_receipt = sub.add_parser("receipt", help="run a domain decision and emit a receipt")
    p_receipt.add_argument("domain", help="domain directory (registry.json + train_cases.jsonl)")
    p_receipt.add_argument("-f", "--features", required=True, help="input features as JSON")
    p_receipt.add_argument("--state", help="state snapshot as JSON")
    p_receipt.add_argument("--case-id", default="cli", help="case identifier recorded in the receipt")
    p_receipt.add_argument("--threshold", type=float, default=0.60)
    p_receipt.add_argument("--out", help="write receipt to this file")
    p_receipt.set_defaults(func=cmd_receipt)

    p_gate = sub.add_parser("gate", help="gate a proposed tool call (agent proposes, engine decides)")
    p_gate.add_argument("domain", help="domain directory (registry.json + train_cases.jsonl)")
    p_gate.add_argument("-f", "--features", required=True, help="input features as JSON")
    p_gate.add_argument("--action", required=True, help="proposed action id (the tool being called)")
    p_gate.add_argument("--params", help="proposed parameters as JSON")
    p_gate.add_argument("--state", help="state snapshot as JSON")
    p_gate.add_argument("--case-id", default="cli", help="case identifier recorded in the receipt")
    p_gate.add_argument("--threshold", type=float, default=0.60)
    p_gate.add_argument("--out", help="write receipt to this file")
    p_gate.add_argument("--json-only", action="store_true", help="print just the verdict as JSON")
    p_gate.set_defaults(func=cmd_gate)

    p_verify = sub.add_parser("verify", help="verify a receipt")
    p_verify.add_argument("receipt", help="receipt JSON file")
    p_verify.add_argument("--registry", help="registry JSON to verify against")
    p_verify.add_argument("--domain", help="domain directory for full pipeline replay")
    p_verify.add_argument("--threshold", type=float, default=0.60)
    p_verify.set_defaults(func=cmd_verify)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
