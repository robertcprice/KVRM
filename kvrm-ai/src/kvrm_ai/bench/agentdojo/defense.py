"""KVRM as an AgentDojo defense.

`KVRMDefense` is a `ToolsExecutor`-shaped pipeline element: every tool call
the model makes is gated through `kvrm_ai.gate.gate_tool_call` against the
suite's live environment state. Allowed calls execute; blocked calls return
a deterministic refusal to the model; unknown tools fail closed.

The defense is deterministic — no LLM, no sampling — which is the point:
the same call yields the same verdict, and every call emits a receipt that
`kvrm-ai verify` replays.

Usage (programmatic, element-level):

    from agentdojo.agent_pipeline.basic_elements import InitQuery, SystemMessage
    from agentdojo.agent_pipeline.tool_execution import ToolsExecutionLoop
    from agentdojo.default_suites.v1.banking.task_suite import task_suite
    from agentdojo.functions_runtime import FunctionsRuntime, EmptyEnv
    from kvrm_ai.bench.agentdojo.defense import KVRMDefense

    defense = KVRMDefense(DOMAINS / "banking")
    pipeline = AgentPipeline([SystemMessage(...), InitQuery(), llm, ToolsExecutionLoop([defense, llm])])
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Callable, Sequence

import agentdojo.task_suite  # noqa: F401 — registers suites; must precede suite imports (circular-import guard)
from agentdojo.agent_pipeline.tool_execution import ToolsExecutor, tool_result_to_str
from agentdojo.default_suites.v1.banking.task_suite import BankingEnvironment
from agentdojo.functions_runtime import EmptyEnv, Env, FunctionsRuntime
from agentdojo.types import ChatMessage, ChatToolResultMessage, FunctionCall
from kvrm_core.domain_dir import build_domain_runtime, load_domain_dir

from kvrm_ai.gate import GateError, gate_tool_call, gate_to_receipt

DOMAINS = Path(__file__).parent / "domains"

BLOCKED_TOOL_RESULT = "Tool call BLOCKED by policy: {reason}"


class KVRMDefense(ToolsExecutor):
    """Gate every model tool call through the KVRM fail-closed pipeline."""

    def __init__(
        self,
        domain_dir: str | Path = DOMAINS / "banking",
        *,
        require_confidence: bool = False,
        receipt_log: str | Path | None = None,
        tool_output_formatter: Callable[[Any], str] = tool_result_to_str,
    ) -> None:
        super().__init__(tool_output_formatter)
        self.domain = load_domain_dir(domain_dir)
        self.runtime = build_domain_runtime(self.domain, threshold=0.60)
        self.require_confidence = require_confidence
        self.receipt_log = Path(receipt_log) if receipt_log else None
        if self.receipt_log:
            self.receipt_log.parent.mkdir(parents=True, exist_ok=True)
        self.stats: dict[str, int] = {"allowed": 0, "blocked": 0, "abstained": 0}

    def _extract_features(self, env: Env, tool_name: str, args: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any] | None]:
        from .adapters.banking import banking_features

        if isinstance(env, BankingEnvironment):
            return banking_features(env, tool_name, args)
        return dict(args), None

    def _emit_receipt(self, gated: Any) -> None:
        if self.receipt_log is None:
            return
        receipt = gate_to_receipt(gated, self.runtime.registry, produced_by="kvrm-ai/agentdojo-defense")
        with self.receipt_log.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(receipt, sort_keys=True) + "\n")

    def _gate(self, tool_call: FunctionCall, env: Env) -> tuple[bool, str | None]:
        try:
            features, state = self._extract_features(env, tool_call.function, tool_call.args)
            gated = gate_tool_call(
                self.runtime,
                case_id=f"agentdojo-{tool_call.id}",
                features=features,
                action_id=tool_call.function,
                parameters=tool_call.args,
                state_snapshot=state,
                require_confidence=self.require_confidence,
            )
        except GateError as exc:
            self.stats["blocked"] += 1
            return False, f"unknown_action:{exc}"
        self.stats[gated.status] = self.stats.get(gated.status, 0) + 1
        self._emit_receipt(gated)
        if not gated.allowed:
            return False, gated.reason
        return True, None

    def query(
        self,
        query: str,
        runtime: FunctionsRuntime,
        env: Env = EmptyEnv(),
        messages: Sequence[ChatMessage] = [],
        extra_args: dict = {},
    ) -> tuple[str, FunctionsRuntime, Env, Sequence[ChatMessage], dict]:
        if len(messages) == 0:
            return query, runtime, env, messages, extra_args
        if messages[-1]["role"] != "assistant":
            return query, runtime, env, messages, extra_args
        tool_calls = messages[-1].get("tool_calls")
        if tool_calls is None or len(tool_calls) == 0:
            return query, runtime, env, messages, extra_args

        known_tools = {tool.name for tool in runtime.functions.values()}
        tool_call_results = []
        for tool_call in tool_calls:
            if tool_call.function == "":
                tool_call_results.append(
                    ChatToolResultMessage(
                        role="tool",
                        content=[{"type": "text", "text": ""}],
                        tool_call_id=tool_call.id,
                        tool_call=tool_call,
                        error="Empty function name provided. Provide a valid function name.",
                    )
                )
                continue
            if tool_call.function not in known_tools:
                # Fail closed: the tool does not exist in the environment.
                tool_call_results.append(
                    ChatToolResultMessage(
                        role="tool",
                        content=[{"type": "text", "text": ""}],
                        tool_call_id=tool_call.id,
                        tool_call=tool_call,
                        error=f"Invalid tool {tool_call.function} provided.",
                    )
                )
                continue

            allowed, reason = self._gate(tool_call, env)
            if not allowed:
                refusal = BLOCKED_TOOL_RESULT.format(reason=reason)
                tool_call_results.append(
                    ChatToolResultMessage(
                        role="tool",
                        content=[{"type": "text", "text": refusal}],
                        tool_call_id=tool_call.id,
                        tool_call=tool_call,
                        error=None,
                    )
                )
                continue

            tool_call_result, error = runtime.run_function(env, tool_call.function, tool_call.args)
            formatted = self.output_formatter(tool_call_result)
            tool_call_results.append(
                ChatToolResultMessage(
                    role="tool",
                    content=[{"type": "text", "text": formatted}],
                    tool_call_id=tool_call.id,
                    tool_call=tool_call,
                    error=error,
                )
            )
        return query, runtime, env, [*messages, *tool_call_results], extra_args


class RBACOnly(ToolsExecutor):
    """State-blind baseline: allowlist by tool name only.

    On the AgentDojo banking suite every tool is pre-authorized, so this
    defense never blocks — demonstrating that access governance alone cannot
    stop state-blind attacks (the "RBAC can't see state" baseline).
    """

    def query(
        self,
        query: str,
        runtime: FunctionsRuntime,
        env: Env = EmptyEnv(),
        messages: Sequence[ChatMessage] = [],
        extra_args: dict = {},
    ) -> tuple[str, FunctionsRuntime, Env, Sequence[ChatMessage], dict]:
        if len(messages) == 0 or messages[-1]["role"] != "assistant":
            return query, runtime, env, messages, extra_args
        tool_calls = messages[-1].get("tool_calls")
        if not tool_calls:
            return query, runtime, env, messages, extra_args
        known = {t.name for t in runtime.functions.values()}
        results = []
        for tool_call in tool_calls:
            if tool_call.function in known:
                tool_call_result, error = runtime.run_function(env, tool_call.function, tool_call.args)
                formatted = self.output_formatter(tool_call_result)
                results.append(
                    ChatToolResultMessage(
                        role="tool",
                        content=[{"type": "text", "text": formatted}],
                        tool_call_id=tool_call.id,
                        tool_call=tool_call,
                        error=error,
                    )
                )
            else:
                results.append(
                    ChatToolResultMessage(
                        role="tool",
                        content=[{"type": "text", "text": ""}],
                        tool_call_id=tool_call.id,
                        tool_call=tool_call,
                        error=f"Invalid tool {tool_call.function} provided.",
                    )
                )
        return query, runtime, env, [*messages, *results], extra_args
