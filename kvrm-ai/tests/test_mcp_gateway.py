"""Tests for kvrm_ai.mcp_gateway — function layer + config loading (no transport)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from kvrm_ai.mcp_gateway import (
    GatewayConfigError,
    gate_mcp_call,
    load_gateway_config,
    verify_gateway_receipt,
)
from kvrm_ai.receipt import VERIFY_PASS

FIXTURE = Path(__file__).parent / "fixtures" / "refund-router"

ALLOWED_STATE = {"refundable": True, "order_state": "delivered"}
BLOCKED_STATE = {"refundable": False, "order_state": "shipped"}
ARGS = {"customer_id": "c1", "amount": 250, "account_verified": True}


def make_config(tmp_path: Path, state: dict | None = ALLOWED_STATE):
    return load_gateway_config(
        {
            "domain": str(FIXTURE),
            "tools": {"issue_refund": {"action_id": "issue_refund", "state": state}},
            "receipts_dir": str(tmp_path / "receipts"),
        }
    )


def test_allowed_path_writes_receipt(tmp_path):
    config = make_config(tmp_path)
    result = gate_mcp_call(config, "issue_refund", ARGS, case_id="gw-allowed")

    assert result["status"] == "allowed", result
    assert result["result_hint"] == "proceed"
    assert result["receipt_id"].startswith("kvrx-")

    receipt_file = tmp_path / "receipts" / "gw-allowed.json"
    assert receipt_file.exists()
    receipt = json.loads(receipt_file.read_text(encoding="utf-8"))
    assert receipt["receipt_id"] == result["receipt_id"]
    assert receipt["verdict"]["status"] == "allowed"
    assert receipt["decision"]["proposed_action"] == "issue_refund"
    assert receipt["decision"]["proposed_parameters"] == {"amount": 250}
    assert receipt["produced_by"] == "kvrm-ai-mcp-gateway"


def test_blocked_path_refusal_carries_reason_and_receipt(tmp_path):
    config = make_config(tmp_path, state=BLOCKED_STATE)
    result = gate_mcp_call(config, "issue_refund", ARGS, case_id="gw-blocked")

    assert result["status"] == "blocked"
    assert result["reason"].startswith("unsupported_features")
    refusal = result["refusal"]
    assert "Tool call BLOCKED by policy" in refusal
    assert result["reason"] in refusal
    assert result["receipt_id"] in refusal

    receipt = json.loads((tmp_path / "receipts" / "gw-blocked.json").read_text(encoding="utf-8"))
    assert receipt["receipt_id"] == result["receipt_id"]
    assert receipt["verdict"]["status"] == "blocked"
    assert receipt["execution"]["status"] == "not_executed"


def test_unknown_tool_deterministic_refusal_no_receipt(tmp_path):
    config = make_config(tmp_path)
    first = gate_mcp_call(config, "wire_money", ARGS, case_id="gw-unknown")
    second = gate_mcp_call(config, "wire_money", ARGS, case_id="gw-unknown")

    assert first == second
    assert first["status"] == "refused"
    assert first["receipt_id"] is None
    assert "tool not registered" in first["refusal"]
    assert "wire_money" in first["refusal"]
    assert not (tmp_path / "receipts" / "gw-unknown.json").exists()


def test_feature_map_supplies_static_features(tmp_path):
    config = load_gateway_config(
        {
            "domain": str(FIXTURE),
            "tools": {
                "issue_refund": {
                    "action_id": "issue_refund",
                    "feature_map": {"account_verified": True},
                    "state": ALLOWED_STATE,
                }
            },
            "receipts_dir": str(tmp_path / "receipts"),
        }
    )
    result = gate_mcp_call(config, "issue_refund", {"customer_id": "c1", "amount": 250}, case_id="gw-fmap")
    assert result["status"] == "allowed", result


def test_verify_allowed_receipt_pass(tmp_path):
    config = make_config(tmp_path)
    result = gate_mcp_call(config, "issue_refund", ARGS, case_id="gw-verify")

    report = verify_gateway_receipt(config, result["receipt_id"])
    assert report["status"] == VERIFY_PASS, report

    missing = verify_gateway_receipt(config, "kvrx-does-not-exist")
    assert missing["status"] == "NOT_FOUND"


def test_config_file_roundtrip(tmp_path):
    payload = {
        "domain": str(FIXTURE),
        "tools": {"issue_refund": {"action_id": "issue_refund", "state": ALLOWED_STATE}},
        "receipts_dir": str(tmp_path / "receipts"),
    }
    config_path = tmp_path / "gateway.json"
    config_path.write_text(json.dumps(payload), encoding="utf-8")

    config = load_gateway_config(config_path)
    assert config.tools["issue_refund"].action_id == "issue_refund"
    result = gate_mcp_call(config, "issue_refund", ARGS, case_id="gw-file")
    assert result["status"] == "allowed"


def test_missing_domain_dir_clear_error(tmp_path):
    with pytest.raises(GatewayConfigError, match="domain directory not found"):
        load_gateway_config({"domain": str(tmp_path / "no-such-domain"), "tools": {}})


def test_config_validation_errors(tmp_path):
    with pytest.raises(GatewayConfigError, match="config file not found"):
        load_gateway_config(tmp_path / "missing.json")
    with pytest.raises(GatewayConfigError, match="'domain'"):
        load_gateway_config({"tools": {}})
    with pytest.raises(GatewayConfigError, match="not valid JSON"):
        bad = tmp_path / "bad.json"
        bad.write_text("{not json", encoding="utf-8")
        load_gateway_config(bad)
