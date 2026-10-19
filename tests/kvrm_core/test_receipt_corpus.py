"""Every case in every bundled domain must produce a receipt that verifies.

This is the corpus-level guarantee behind the evidence claim: not "receipts work
on a toy registry" but "every decision the published benchmark makes is
independently re-derivable from its receipt plus the registry alone".
"""

from __future__ import annotations

import importlib
import json
from pathlib import Path

import pytest

from kvrm_core.receipt import VERIFY_PARTIAL, build_receipt, verify_receipt
from kvrm_core.registry import load_registry
from kvrm_core.runtime import KVRMRuntime
from kvrm_core.types import DecisionInput
from kvrm_core.validation import DeterministicValidator

REPO_ROOT = Path(__file__).resolve().parents[2]
DEMOS = REPO_ROOT / "kvrm-demos"
THRESHOLD = 0.60


def domain_dirs() -> list[Path]:
    return sorted(
        d
        for d in DEMOS.glob("*-router")
        if (d / "data" / "registry.json").exists() and (d / "data" / "cases.jsonl").exists()
    )


def load_cases(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def build_runtime(domain_dir: Path):
    data = domain_dir / "data"
    dom = importlib.import_module(f"{domain_dir.name.replace('-', '_')}.domain")
    registry = load_registry(data / "registry.json")
    runtime = KVRMRuntime(
        registry=registry,
        selector=dom.build_hybrid_selector(data / "train_cases.jsonl"),
        validator=DeterministicValidator(registry),
        executor=dom.build_executor(),
        threshold=THRESHOLD,
        fallback_action_id=dom.CONFIG.fallback_action_id,
    )
    return registry, runtime


@pytest.mark.parametrize("domain_dir", domain_dirs(), ids=lambda d: d.name)
def test_every_case_in_every_domain_emits_a_verifiable_receipt(domain_dir):
    pytest.importorskip(domain_dir.name.replace("-", "_"))
    registry, runtime = build_runtime(domain_dir)
    runtime_config = runtime.runtime_config()

    cases = load_cases(domain_dir / "data" / "cases.jsonl")
    assert cases, f"{domain_dir.name} has no cases"

    for case in cases:
        result = runtime.decide_and_execute(
            DecisionInput(case_id=case["case_id"], features=case["input_features"])
        )
        receipt = build_receipt(result, registry=registry, runtime_config=runtime_config)
        report = verify_receipt(receipt, registry)
        assert report["verdict"] == VERIFY_PARTIAL, (
            f"{domain_dir.name}/{case['case_id']}: {report['verdict']} — {report['detail']}"
        )
        # A receipt is evidence to hand to an auditor, not a data export.
        assert len(json.dumps(receipt)) < 16_384


def test_the_bundled_corpus_is_the_full_published_suite():
    total = sum(len(load_cases(d / "data" / "cases.jsonl")) for d in domain_dirs())
    assert len(domain_dirs()) == 12
    assert total == 682
