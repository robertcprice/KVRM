"""The MCP gateway: a gating proxy that fronts any MCP server.

Every proxied tool call is decided by the KVRM fail-closed pipeline before
anything runs. The gateway is the decision point, not the executor — on
`allowed` it hands the caller a receipt and a "proceed" hint; execution
happens outside the decision model, exactly as the product spec says.
Blocked and abstained calls get the same deterministic refusal contract as
`kvrm_ai.bench.agentdojo.defense`, with the receipt id embedded so every
refusal is auditable.

Exposed meta-tools (see `build_server`):

- `gated_call {tool, args}` — gate one upstream tool call
- `verify_receipt {receipt_id}` — replay-verify a stored gateway receipt

Run it: `python -m kvrm_ai.mcp_gateway --config config.json` (stdio).
"""

from __future__ import annotations

import json
import re
import uuid
from pathlib import Path
from typing import Any

from kvrm_ai.gate import GateError, gate_to_receipt, gate_tool_call
from kvrm_ai.receipt import verify_receipt as verify_receipt_report

from .config import GatewayConfig, ToolBinding

GATEWAY_BLOCKED_RESULT = "Tool call BLOCKED by policy: {reason} (receipt: {receipt_id})"
GATEWAY_UNKNOWN_TOOL_RESULT = "Tool call BLOCKED by policy: tool not registered: {tool}"

STATUS_REFUSED = "refused"
RESULT_HINT_PROCEED = "proceed"
PRODUCED_BY = "kvrm-ai-mcp-gateway"

_SAFE_FILENAME = re.compile(r"[^A-Za-z0-9._-]")


def _refusal(reason: str, receipt_id: str | None) -> str:
    if receipt_id is None:
        return GATEWAY_BLOCKED_RESULT.format(reason=reason, receipt_id="none")
    return GATEWAY_BLOCKED_RESULT.format(reason=reason, receipt_id=receipt_id)


def _receipt_path(receipts_dir: Path, case_id: str) -> Path:
    return receipts_dir / f"{_SAFE_FILENAME.sub('_', case_id)}.json"


def _project_parameters(registry: Any, action_id: str, args: dict[str, Any]) -> dict[str, Any]:
    action = next((a for a in registry.actions if a.action_id == action_id), None)
    if action is None:
        return dict(args)
    schema = action.parameters_schema or {}
    properties = schema.get("properties")
    if not isinstance(properties, dict):
        return dict(args)
    return {key: value for key, value in args.items() if key in properties}


def _write_receipt(config: GatewayConfig, receipt: dict[str, Any], case_id: str) -> Path:
    config.receipts_dir.mkdir(parents=True, exist_ok=True)
    path = _receipt_path(config.receipts_dir, case_id)
    path.write_text(json.dumps(receipt, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    return path


def gate_mcp_call(
    config: GatewayConfig,
    tool: str,
    args: dict[str, Any],
    case_id: str,
) -> dict[str, Any]:
    """Gate one proxied tool call through the domain runtime.

    Returns a JSON-able verdict dict. `allowed` carries `receipt_id` and
    `result_hint: "proceed"`; every other outcome carries the deterministic
    `refusal` string (same contract as the AgentDojo defense). Unknown tools
    fail closed without a receipt — nothing was decided.
    """
    binding: ToolBinding | None = config.tools.get(tool)
    if binding is None:
        return {
            "status": STATUS_REFUSED,
            "case_id": case_id,
            "reason": f"tool_not_registered:{tool}",
            "receipt_id": None,
            "refusal": GATEWAY_UNKNOWN_TOOL_RESULT.format(tool=tool),
        }

    _, runtime = config.runtime()
    features = {**binding.feature_map, **args}
    state_snapshot = {"state": binding.state} if binding.state else None

    try:
        gated = gate_tool_call(
            runtime,
            case_id=case_id,
            features=features,
            action_id=binding.action_id,
            parameters=_project_parameters(runtime.registry, binding.action_id, args),
            state_snapshot=state_snapshot,
        )
    except GateError as exc:
        return {
            "status": STATUS_REFUSED,
            "case_id": case_id,
            "reason": f"unknown_action:{exc}",
            "receipt_id": None,
            "refusal": _refusal(f"unknown_action:{exc}", None),
        }

    receipt = gate_to_receipt(gated, runtime.registry, produced_by=PRODUCED_BY)
    _write_receipt(config, receipt, case_id)

    if gated.allowed:
        return {
            "status": gated.status,
            "case_id": case_id,
            "receipt_id": receipt["receipt_id"],
            "result_hint": RESULT_HINT_PROCEED,
        }
    return {
        "status": gated.status,
        "case_id": case_id,
        "reason": gated.reason,
        "receipt_id": receipt["receipt_id"],
        "refusal": _refusal(gated.reason or gated.status, receipt["receipt_id"]),
    }


def verify_gateway_receipt(config: GatewayConfig, receipt_id: str) -> dict[str, Any]:
    """Replay-verify a stored gateway receipt by receipt id.

    Scans `receipts_dir` for the receipt, then runs
    `kvrm_ai.receipt.verify_receipt` with the domain registry and runtime.
    Returns the report dict (`PASS` / `FAIL_*`), or `NOT_FOUND`.
    """
    if config.receipts_dir.is_dir():
        for path in sorted(config.receipts_dir.glob("*.json")):
            try:
                receipt = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if isinstance(receipt, dict) and receipt.get("receipt_id") == receipt_id:
                _, runtime = config.runtime()
                report = verify_receipt_report(receipt, registry=runtime.registry, runtime=runtime)
                return report.to_dict()
    return {"status": "NOT_FOUND", "checks": [], "message": f"receipt {receipt_id!r} not found in {config.receipts_dir}"}


def build_server(config: GatewayConfig) -> Any:
    """Build the MCP server exposing the gateway meta-tools (stdio transport).

    Requires the `mcp` SDK; imported lazily so the function layer
    (`gate_mcp_call`) works without it.
    """
    from mcp.server.mcpserver import MCPServer

    server = MCPServer("kvrm-gateway")

    @server.tool(
        description=(
            "Gate a proposed tool call through the KVRM fail-closed engine. "
            "Returns JSON: allowed -> {status, receipt_id, result_hint: proceed}; "
            "blocked/abstained -> a deterministic refusal with the receipt id."
        )
    )
    def gated_call(tool: str, args: dict) -> str:
        result = gate_mcp_call(config, tool, args, case_id=f"gateway-{uuid.uuid4().hex[:12]}")
        return json.dumps(result, sort_keys=True)

    @server.tool(
        description=(
            "Verify a stored gateway receipt by receipt_id. Replays the decision "
            "against the domain registry and returns the PASS/FAIL_* report."
        )
    )
    def verify_receipt(receipt_id: str) -> str:
        return json.dumps(verify_gateway_receipt(config, receipt_id), sort_keys=True)

    return server
