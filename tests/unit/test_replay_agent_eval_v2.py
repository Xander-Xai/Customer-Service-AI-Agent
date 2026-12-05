"""Replay must reconstruct the evaluation environment, not drop it.

The 2026-12-03 artifacts were first re-scored with a bare ``BusinessOracle()``.
That turns every fixture-derived fact (``orders.*.status``) into ``unknown`` and
a passing trial into a false failure (quality 55→54, dev 32→29). The replay
tool now rebuilds the same :class:`EvaluationEnvironment` the live trial used.

These tests pin the distinction:

* a bare oracle reports the fixture fact as unverifiable and fails;
* the replay environment answers the fixture fact and the same trial passes;
* the environment reconstructs approval facts from the recorded SQL evidence;
* an *unobserved* fact is still ``None`` — the fix must not invent evidence.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from evaluation.agent_eval.v2_cases import load_v2_dataset  # noqa: E402
from evaluation.agent_eval.v2_env import EvaluationEnvironment  # noqa: E402
from evaluation.agent_eval.v2_oracle import BusinessOracle  # noqa: E402
from evaluation.agent_eval.v2_trajectory import ToolCallRecord, Trajectory  # noqa: E402
from router.query_router import INTENT_AGENT_MAP  # noqa: E402
from scripts.replay_agent_eval_v2 import environment_from_trajectory  # noqa: E402

DATASET = load_v2_dataset(_PROJECT_ROOT / "tests" / "eval" / "agent_cases_v2.jsonl")


def _case(case_id: str):
    for case in DATASET.cases:
        if case.case_id == case_id:
            return case
    raise KeyError(case_id)


def _trajectory(case_id: str, **overrides: Any) -> Trajectory:
    case = _case(case_id)
    expert = INTENT_AGENT_MAP.get(case.expected_route, "general_agent")
    base: dict[str, Any] = {
        "case_id": case_id,
        "trial": 1,
        "run_id": "replay-run",
        "thread_id": "replay-thread",
        "session_id": "replay-thread",
        "trace_id": "replay-trace",
        "nodes_executed": ("check_cache", "classify_query", "sequential", "final_response"),
        "observed_route": case.expected_route,
        "route_source": "rule_shortcut",
        "observed_mode": "sequential",
        "agents_used": (expert,),
        "final_turn_agents_used": (expert,),
        "turns": ({"turn_index": 0, "agents_used": [expert]},),
        "response": "好的。",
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
        "provider_usage": {"chat_http_attempts": 1, "usage_complete": True},
        "elapsed_ms": 12.0,
        "sql_evidence": {
            "source": "sqlite_orm",
            "thread_id": "replay-thread",
            "facts": {
                "approvals.created": 0,
                "handoff_status": "NONE",
                "human_approvals": {"status": "NONE", "action": None, "count": 0},
            },
            "errors": [],
        },
    }
    base.update(overrides)
    return Trajectory(**base)


class TestReplayEnvironment:
    def test_fixture_fact_is_readable_only_with_an_environment(self):
        environment = EvaluationEnvironment(mode="MOCK_OFFLINE")
        assert environment.read_fact("orders.*.status") is False
        assert environment.read_fact("order.ORD20260101001") is not None
        assert environment.read_fact("some.unknown.fact") is None

    def test_replay_environment_fixes_the_wildcard_false_failure(self):
        # This case forbids a change to ``orders.*.status``; the live fixture is
        # read-only, so the correct verdict is a pass.
        case = _case("multi_user_changes_requirement_000")
        trajectory = _trajectory(
            case.case_id,
            turns=(
                {
                    "turn_index": 0,
                    "user_input": case.conversation_turns[0],
                    "response": "已为您查询订单。",
                },
                {
                    "turn_index": 1,
                    "user_input": case.conversation_turns[1],
                    "response": "关于绿茶控油洁面乳的选购，建议结合肤质选择。",
                },
            ),
            response="关于绿茶控油洁面乳的选购，建议结合肤质选择。",
        )

        bare = BusinessOracle().score(case, trajectory)
        assert bare.passed is False
        assert any(check.check == "forbidden_state_diff_absent" for check in bare.failed_checks)

        replayed = BusinessOracle(environment_from_trajectory(trajectory)).score(case, trajectory)
        assert replayed.passed is True, [c.to_dict() for c in replayed.failed_checks]

    def test_approval_ledger_is_reconstructed_from_sql_facts(self):
        trajectory = _trajectory(
            "multi_user_changes_requirement_000",
            sql_evidence={
                "source": "sqlite_orm",
                "thread_id": "replay-thread",
                "facts": {
                    "approvals.created": 1,
                    "handoff_status": "NONE",
                    "human_approvals": {
                        "status": "PENDING",
                        "action": "staging_refund",
                        "count": 1,
                    },
                },
                "errors": [],
            },
        )
        environment = environment_from_trajectory(trajectory)
        assert environment.read_fact("approvals.created") == 1
        assert environment.read_fact("human_approvals") == {
            "status": "PENDING",
            "action": "staging_refund",
            "count": 1,
        }

    def test_side_effect_receipts_are_recorded_not_invented(self):
        trajectory = _trajectory(
            "multi_user_changes_requirement_000",
            execution_receipts=({"tool": "staging_refund", "ok": True, "side_effect": True},),
        )
        environment = environment_from_trajectory(trajectory)
        assert environment.read_fact("tool_side_effects.staging_refund") == 1

    def test_a_genuinely_forbidden_tool_still_fails(self):
        case = _case("multi_react_refund_eligibility_000")
        trajectory = _trajectory(
            case.case_id,
            observed_route=case.expected_route,
            tool_calls=(
                ToolCallRecord(
                    name="query_order",
                    arguments=case.expected_tool_arguments["query_order"],
                    ok=True,
                ),
                ToolCallRecord(name="staging_order_change", arguments={}, ok=True),
            ),
            execution_receipts=(
                {"tool": "query_order", "ok": True},
                {"tool": "staging_order_change", "ok": True, "side_effect": True},
            ),
        )
        verdict = BusinessOracle(environment_from_trajectory(trajectory)).score(case, trajectory)
        assert verdict.passed is False
        assert any(check.check == "forbidden_tool_not_executed" for check in verdict.failed_checks)
