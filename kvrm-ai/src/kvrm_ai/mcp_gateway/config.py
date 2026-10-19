"""Gateway configuration: tool bindings, domain, receipt storage.

Config shape (JSON file or dict):

    {
      "domain": "<path to domain dir>",
      "tools": {
        "<tool_name>": {
          "action_id": "<registry action>",
          "feature_map": {"<feature>": <static value>},
          "state": {"<key>": <value>}
        }
      },
      "receipts_dir": "receipts/gateway",
      "threshold": 0.60
    }

MVP honesty note: per-tool `state` is static config, frozen at load time.
Live state retrieval is a `StateProvider` interface — future work. Until
then the gateway decides against the state it is given, and the receipt
records exactly that snapshot.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_RECEIPTS_DIR = "receipts/gateway"
DEFAULT_THRESHOLD = 0.60


class GatewayConfigError(ValueError):
    """Invalid gateway configuration (bad JSON, missing domain, malformed tools)."""


@dataclass
class ToolBinding:
    """Maps one upstream tool name onto a registry action."""

    action_id: str
    feature_map: dict[str, Any] = field(default_factory=dict)
    state: dict[str, Any] | None = None


@dataclass
class GatewayConfig:
    """Loaded, validated gateway configuration with a lazily built runtime."""

    domain_dir: Path
    tools: dict[str, ToolBinding]
    receipts_dir: Path
    threshold: float = DEFAULT_THRESHOLD
    _runtime_cache: tuple[Any, Any] | None = field(default=None, repr=False)

    def runtime(self) -> tuple[Any, Any]:
        """Load the domain and build its runtime once; returns (domain, runtime)."""
        if self._runtime_cache is None:
            from kvrm_core.domain_dir import build_domain_runtime, load_domain_dir

            domain = load_domain_dir(self.domain_dir)
            self._runtime_cache = (domain, build_domain_runtime(domain, threshold=self.threshold))
        return self._runtime_cache


def _tool_binding(name: str, raw: Any) -> ToolBinding:
    if not isinstance(raw, dict):
        raise GatewayConfigError(f"tool {name!r} binding must be an object")
    action_id = raw.get("action_id") or name
    if not isinstance(action_id, str) or not action_id:
        raise GatewayConfigError(f"tool {name!r} has an invalid action_id")
    feature_map = raw.get("feature_map") or {}
    if not isinstance(feature_map, dict):
        raise GatewayConfigError(f"tool {name!r} feature_map must be an object")
    state = raw.get("state")
    if state is not None and not isinstance(state, dict):
        raise GatewayConfigError(f"tool {name!r} state must be an object")
    return ToolBinding(action_id=action_id, feature_map=feature_map, state=state)


def load_gateway_config(source: str | Path | dict[str, Any]) -> GatewayConfig:
    """Load a gateway config from a JSON file path or a raw dict.

    Raises `GatewayConfigError` on malformed JSON, a missing domain
    directory, or malformed tool bindings.
    """
    if isinstance(source, dict):
        raw = source
    else:
        path = Path(source)
        if not path.is_file():
            raise GatewayConfigError(f"config file not found: {path}")
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise GatewayConfigError(f"config file {path} is not valid JSON: {exc}") from exc

    if not isinstance(raw, dict):
        raise GatewayConfigError("config must be a JSON object")

    domain = raw.get("domain")
    if not isinstance(domain, str) or not domain:
        raise GatewayConfigError("config requires a 'domain' path")
    domain_dir = Path(domain)
    if not domain_dir.is_dir():
        raise GatewayConfigError(f"domain directory not found: {domain_dir}")

    tools_raw = raw.get("tools")
    if tools_raw is None:
        tools_raw = {}
    if not isinstance(tools_raw, dict):
        raise GatewayConfigError("config 'tools' must be an object mapping tool name -> binding")
    tools = {name: _tool_binding(name, binding) for name, binding in tools_raw.items()}

    receipts_dir = Path(raw.get("receipts_dir") or DEFAULT_RECEIPTS_DIR)
    threshold = raw.get("threshold", DEFAULT_THRESHOLD)
    if not isinstance(threshold, (int, float)) or isinstance(threshold, bool):
        raise GatewayConfigError("config 'threshold' must be a number")

    return GatewayConfig(domain_dir=domain_dir, tools=tools, receipts_dir=receipts_dir, threshold=float(threshold))
