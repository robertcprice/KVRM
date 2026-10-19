"""Entry point: `python -m kvrm_ai.mcp_gateway --config config.json`."""

from __future__ import annotations

import argparse

from .config import load_gateway_config
from .gateway import build_server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="kvrm-ai-mcp-gateway",
        description="kvrm-ai MCP gateway — gate every proxied tool call through the KVRM engine",
    )
    parser.add_argument("--config", required=True, help="gateway config JSON file")
    parser.add_argument("--transport", choices=["stdio"], default="stdio", help="MCP transport (stdio)")
    args = parser.parse_args(argv)

    config = load_gateway_config(args.config)
    server = build_server(config)
    server.run(args.transport)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
