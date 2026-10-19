"""SKU B — the KVRM MCP gateway: proxy any MCP server, gate every tool call.

The gateway is an MCP server exposing two meta-tools: `gated_call` (decide
one proposed upstream tool call against a KVRM domain) and `verify_receipt`
(replay-verify a stored receipt). Decisions are written as receipts; the
function layer (`gate_mcp_call`) is transport-free and unit-tested without
the MCP SDK.

Run: `python -m kvrm_ai.mcp_gateway --config config.json` (stdio).
"""

from .config import (
    DEFAULT_RECEIPTS_DIR,
    DEFAULT_THRESHOLD,
    GatewayConfig,
    GatewayConfigError,
    ToolBinding,
    load_gateway_config,
)
from .gateway import (
    GATEWAY_BLOCKED_RESULT,
    GATEWAY_UNKNOWN_TOOL_RESULT,
    PRODUCED_BY,
    RESULT_HINT_PROCEED,
    STATUS_REFUSED,
    build_server,
    gate_mcp_call,
    verify_gateway_receipt,
)

__all__ = [
    "DEFAULT_RECEIPTS_DIR",
    "DEFAULT_THRESHOLD",
    "GATEWAY_BLOCKED_RESULT",
    "GATEWAY_UNKNOWN_TOOL_RESULT",
    "GatewayConfig",
    "GatewayConfigError",
    "PRODUCED_BY",
    "RESULT_HINT_PROCEED",
    "STATUS_REFUSED",
    "ToolBinding",
    "build_server",
    "gate_mcp_call",
    "load_gateway_config",
    "verify_gateway_receipt",
]
