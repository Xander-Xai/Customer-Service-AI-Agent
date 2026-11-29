"""Regression tests for observable V2 trial-state semantics."""

from __future__ import annotations

import sys
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from evaluation.agent_eval.v2_trajectory import Trajectory  # noqa: E402
from scripts.evaluate_agent_v2 import _judge_counts, _terminal_state  # noqa: E402


def _trajectory(**overrides):
    values = {
        "case_id": "multi-turn",
        "trial": 1,
        "run_id": "run-1",
        "thread_id": "thread-1",
        "session_id": "thread-1",
        "trace_id": "trace-1",
        "nodes_executed": ("sequential", "final_response"),
        "observed_route": "recommendation",
        "route_source": "llm_arbitrated",
        "observed_mode": "sequential",
        "agents_used": ("billing_agent", "sales_agent"),
        "final_turn_agents_used": ("sales_agent",),
        "turns": (
            {"turn_index": 0, "agents_used": ["billing_agent"]},
            {"turn_index": 1, "agents_used": ["sales_agent"]},
        ),
        "response": "以下是选购建议。",
        "terminal_state": "SUCCEEDED",
        "resolution_status": "resolved",
        "degraded": False,
        "degraded_reason": None,
        "tool_calls": (),
        "execution_receipts": (),
        "pending_actions": (),
        "approval_results": (),
        "interrupt_payloads": (),
        "state_after": {},
        "provider_usage": {},
        "elapsed_ms": 1.0,
    }
    values.update(overrides)
    return Trajectory(**values)


def test_graph_caught_agent_exception_is_a_failed_trial_not_succeeded():
    """The graph converts mode exceptions into a nonempty fallback string."""
    state = {
        "degraded": False,
        "resolution_status": "failed",
        "response": "处理出错，请重试",
    }
    assert _terminal_state(state, (), ()) == "FAILED"


def test_waiting_approval_is_preserved_as_its_own_outcome():
    state = {"resolution_status": "escalated", "response": "等待审批"}
    assert _terminal_state(state, ({"tool": "staging_refund"},), ()) == "WAITING_APPROVAL"


def test_empty_response_is_not_a_successful_trial():
    state = {"resolution_status": "resolved", "response": ""}
    assert _terminal_state(state, (), ()) == "FAILED"


def test_multiturn_trajectory_keeps_all_agents_and_final_turn_agents_separately():
    trajectory = _trajectory()
    assert trajectory.agents_used == ("billing_agent", "sales_agent")
    assert trajectory.final_turn_agents_used == ("sales_agent",)
    payload = trajectory.to_dict()
    assert payload["agents_used"] == ["billing_agent", "sales_agent"]
    assert payload["final_turn_agents_used"] == ["sales_agent"]


def test_disabled_judge_none_is_not_counted_as_a_judge_error():
    rows = [
        {"judge": None},
        {"judge": {"status": "OK"}},
        {"judge": {"status": "ERROR"}},
    ]
    assert _judge_counts(rows) == (1, 1)
