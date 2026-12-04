"""End-to-end refund intent gate through the real tool loop.

Pins the business boundary at the agent layer (not in a prompt):

* an eligibility inquiry never proposes or executes a refund;
* a below-threshold "I want to return it" never creates an approval;
* an above-threshold desire and an explicit command go to the approval gate;
* the side-effect handler is never called by the gate itself.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

pytestmark = pytest.mark.unit


class _OneToolLLM:
    def __init__(self, name: str, arguments: dict[str, Any]) -> None:
        self._name = name
        self._arguments = arguments
        self._calls = 0

    async def async_invoke(self, messages, timeout=None, tools=None):
        self._calls += 1
        if self._calls > 1:
            return type("_R", (), {"content": "好的。", "tool_calls": None})()
        tc = {
            "id": "tc-1",
            "name": self._name,
            "arguments": json.dumps(self._arguments, ensure_ascii=False),
        }
        return type("_R", (), {"content": "", "tool_calls": [tc]})()

    async def async_invoke_stream(self, messages, timeout=None):
        yield "好的。"


def _agent(handled: list[dict]):
    from agents.general_agent import GeneralAgent
    from tools.tool_registry import ToolCachePolicy, ToolRegistry

    async def _write(arguments: dict) -> str:
        handled.append(dict(arguments))
        return "staged"

    registry = ToolRegistry()
    registry.register(
        name="staging_refund",
        description="退款",
        parameters={"type": "object", "properties": {}},
        handler=_write,
        side_effect=True,
        cache_policy=ToolCachePolicy(enabled=False),
    )
    return GeneralAgent(llm=_OneToolLLM("staging_refund", {})), registry


def _state(query: str) -> dict[str, Any]:
    return {
        "customer_query": query,
        "session_id": "refund-gate-session",
        "user_id": "refund-gate-user",
        "query_type": "return_policy",
        "agents_used": [],
    }


@pytest.fixture
def governed(monkeypatch):
    import core.config as config

    monkeypatch.setattr(config, "HITL_ENABLED", True)
    monkeypatch.setattr(config, "HITL_HIGH_RISK_TOOLS", "staging_refund")
    monkeypatch.setattr(config, "HITL_HIGH_AMOUNT_THRESHOLD", 0.0)
    monkeypatch.setattr(config, "REFUND_APPROVAL_THRESHOLD", 500.0)
    from runtime.context import reset_run_context, set_run_context

    tokens = set_run_context("refund-gate-run", "refund-gate-thread", "refund-gate-user")
    try:
        yield
    finally:
        reset_run_context(tokens)


async def _run(handled, query, amount):
    agent, registry = _agent(handled)
    agent.set_tool_registry(registry)
    # Replace the registered one-tool LLM args with the scenario amount.
    agent.llm = _OneToolLLM("staging_refund", {"order_id": "ORD1", "amount": amount})
    return await agent._process_with_tools(
        _state(query),
        system_prompt="你是账单专家。",
        fallback_response="fallback",
        max_tool_rounds=2,
    )


async def test_inquiry_does_not_propose_or_execute(governed):
    handled: list[dict] = []
    state = await _run(handled, "订单ORD1我想退，你帮我查一下我能不能退、能退多少。", 856)
    assert handled == []
    assert not state.get("pending_actions")


async def test_below_threshold_desire_does_not_create_approval(governed):
    handled: list[dict] = []
    state = await _run(handled, "订单ORD1我想退掉。", 168)
    assert handled == []
    assert not state.get("pending_actions")


async def test_above_threshold_desire_is_gated(governed):
    handled: list[dict] = []
    state = await _run(handled, "我要退款，订单号是ORD1。", 856)
    assert handled == []  # gate deferred: never executed
    deferred = state.get("pending_actions") or []
    assert [action["tool"] for action in deferred] == ["staging_refund"]


async def test_explicit_command_is_gated_even_below_threshold(governed):
    handled: list[dict] = []
    state = await _run(handled, "帮我把ORD1退了。", 168)
    assert handled == []
    deferred = state.get("pending_actions") or []
    assert [action["tool"] for action in deferred] == ["staging_refund"]
