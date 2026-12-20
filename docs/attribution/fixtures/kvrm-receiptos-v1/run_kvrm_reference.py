#!/usr/bin/env python3
"""Reference KVRM runner for the NOSAI KVRM x ReceiptOS v1 3-run fixture.

Runs unmodified `kvrm_ai.receipt.verify_receipt` against the exact same
`receipt.json` bytes across three evidence conditions:

  1. run_01_matching_registry_and_runtime  (registry_match + runtime)
  2. run_02_runtime_withheld               (registry_match + runtime=None)
  3. run_03_drifted_registry_with_runtime  (registry_drifted + runtime)

Usage (from repository root):
  PYTHONPATH=kvrm-core/src:kvrm-ai/src python3 docs/attribution/fixtures/kvrm-receiptos-v1/run_kvrm_reference.py
  PYTHONPATH=kvrm-core/src:kvrm-ai/src python3 docs/attribution/fixtures/kvrm-receiptos-v1/run_kvrm_reference.py --check
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import sys
from typing import Any

HERE = pathlib.Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[3]
for src in (REPO_ROOT / "kvrm-core/src", REPO_ROOT / "kvrm-ai/src", HERE):
    s = str(src)
    if s not in sys.path:
        sys.path.insert(0, s)

from kvrm_ai.receipt import verify_receipt  # noqa: E402
from kvrm_core.registry import compute_registry_digest, load_registry  # noqa: E402
from runtime import build_runtime  # noqa: E402


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def four_column_projection(checks: list[dict[str, Any]]) -> dict[str, str]:
    """Map kvrm-ai checks[] onto the 4-column table requested for KVRM x ReceiptOS."""
    by_name = {c["check"]: c["passed"] for c in checks}

    def cell(name: str) -> str:
        if name not in by_name:
            return "never_ran"
        return "passed" if by_name[name] else "failed"

    return {
        "receipt_digest": cell("digest"),
        "registry_binding": cell("registry"),
        "gate_trace": cell("gate_trace"),
        "selector_scores": cell("scores"),
    }


def evaluate_all_runs() -> dict[str, Any]:
    receipt_bytes = (HERE / "receipt.json").read_bytes()
    receipt_sha256 = sha256_bytes(receipt_bytes)
    receipt = json.loads(receipt_bytes.decode("utf-8"))

    runtime_config = json.loads((HERE / "runtime_config.json").read_text(encoding="utf-8"))
    reg_match = load_registry(HERE / "registry_match.json")
    reg_drifted = load_registry(HERE / "registry_drifted.json")

    rt_match = build_runtime(reg_match, runtime_config)
    rt_drifted = build_runtime(reg_drifted, runtime_config)

    run_specs = [
        (
            "run_01_matching_registry_and_runtime",
            "Matching registry and pinned deterministic runtime both supplied.",
            "registry_match.json",
            reg_match,
            rt_match,
            True,
        ),
        (
            "run_02_runtime_withheld",
            "Matching registry supplied; runtime withheld (runtime=None). Demonstrates KVRM-COR-003: kvrm-ai reports PASS even though replay and selector score checks never ran.",
            "registry_match.json",
            reg_match,
            None,
            False,
        ),
        (
            "run_03_drifted_registry_with_runtime",
            "Runtime restored; drifted registry supplied whose recomputed digest differs from receipt.registry.digest (despite a stale embedded digest field).",
            "registry_drifted.json",
            reg_drifted,
            rt_drifted,
            True,
        ),
    ]

    runs: list[dict[str, Any]] = []
    for run_id, description, reg_file, reg_obj, rt_obj, runtime_supplied in run_specs:
        # Always parse fresh from the identical raw receipt bytes so runs cannot mutate each other.
        receipt_copy = json.loads(receipt_bytes.decode("utf-8"))
        report = verify_receipt(receipt_copy, registry=reg_obj, runtime=rt_obj)
        report_dict = report.to_dict()
        runs.append(
            {
                "run_id": run_id,
                "description": description,
                "inputs": {
                    "receipt_file": "receipt.json",
                    "receipt_sha256": receipt_sha256,
                    "registry_file": reg_file,
                    "registry_recomputed_digest": compute_registry_digest(reg_obj),
                    "runtime_supplied": runtime_supplied,
                    "runtime_file": "runtime.py" if runtime_supplied else None,
                },
                "kvrm_ai_report": report_dict,
                "four_column_checks": four_column_projection(report_dict["checks"]),
            }
        )

    return {
        "fixture_id": "nosai-kvrm-receiptos-v1",
        "verifier": "kvrm_ai.receipt.verify_receipt",
        "receipt_id": receipt["receipt_id"],
        "receipt_sha256": receipt_sha256,
        "runs": runs,
    }


def verify_manifest_hashes() -> list[str]:
    manifest_path = HERE / "MANIFEST.json"
    if not manifest_path.exists():
        return ["MANIFEST.json not found"]
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    errors: list[str] = []
    for entry in manifest.get("files", []):
        p = HERE / entry["path"]
        if not p.exists():
            errors.append(f"missing file: {entry['path']}")
            continue
        raw = p.read_bytes()
        if len(raw) != entry["bytes"]:
            errors.append(f"size mismatch for {entry['path']}: got {len(raw)}, expected {entry['bytes']}")
        digest = sha256_bytes(raw)
        if digest != entry["sha256"]:
            errors.append(f"sha256 mismatch for {entry['path']}: got {digest}, expected {entry['sha256']}")
    return errors


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write-expected", action="store_true", help="Write expected_kvrm_results.json")
    ap.add_argument("--check", action="store_true", help="Assert outputs match expected_kvrm_results.json and MANIFEST.json")
    args = ap.parse_args()

    results = evaluate_all_runs()
    if args.write_expected:
        out = HERE / "expected_kvrm_results.json"
        out.write_text(json.dumps(results, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"Wrote {out}")

    print(f"Fixture: {results['fixture_id']} | receipt_id={results['receipt_id']}")
    print(f"Receipt SHA-256 (identical across all 3 runs): {results['receipt_sha256']}\n")
    print(f"{'Run':<38} | {'kvrm-ai':<14} | {'digest':<9} | {'registry':<9} | {'gate':<9} | {'scores':<9}")
    print("-" * 102)
    for r in results["runs"]:
        fc = r["four_column_checks"]
        print(
            f"{r['run_id']:<38} | {r['kvrm_ai_report']['status']:<14} | "
            f"{fc['receipt_digest']:<9} | {fc['registry_binding']:<9} | "
            f"{fc['gate_trace']:<9} | {fc['selector_scores']:<9}"
        )

    if args.check:
        expected = json.loads((HERE / "expected_kvrm_results.json").read_text(encoding="utf-8"))
        assert results == expected, "Live results differ from expected_kvrm_results.json"
        errors = verify_manifest_hashes()
        assert not errors, f"Manifest hash verification failed: {errors}"
        print("\nCHECK PASS: all 3 runs match expected_kvrm_results.json and all MANIFEST.json digests match.")


if __name__ == "__main__":
    main()
