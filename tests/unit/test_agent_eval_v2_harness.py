"""Regression tests for observable V2 trial-state semantics."""

from __future__ import annotations

import sys
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from evaluation.agent_eval.v2_trajectory import Trajectory  # noqa: E402
from scripts.evaluate_agent_v2 import (  # noqa: E402
    EVIDENCE_SCHEMA_VERSION,
    _business_argument_observations,
    _classify_error,
    _judge_counts,
    _terminal_state,
    _tool_invocations_from_events,
    _tool_schema_checks,
    _tool_schemas_from_registry,
)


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


def test_trajectory_serializes_compact_tool_schema_results_without_reasoning():
    trajectory = _trajectory(
        tool_schema_checks=(
            {"tool": "query_order", "valid": True, "errors": [], "source": "receipt"},
            {
                "tool": "query_order",
                "valid": False,
                "errors": ["required property 'order_id' is missing"],
                "source": "receipt",
            },
            {"tool": "staging_refund", "valid": None, "errors": [], "source": "deferred"},
        ),
        tool_invocations=(
            {"tool": "query_order", "arguments": {"order_id": "ORD-1"}, "deferred": False},
            {"tool": "query_order", "arguments": {"order_id": "ORD-2"}, "deferred": False},
        ),
        business_argument_observations=(
            {"tool": "query_order", "arguments": {"order_id": "ORD-1"}, "source": "agent"},
            {"tool": "query_order", "arguments": {"order_id": "ORD-2"}, "source": "agent"},
        ),
        sql_evidence={
            "source": "sqlite_orm",
            "facts": {"tool_side_effects.staging_refund": 0},
            "errors": [],
        },
        reasoning_seen=True,
        reasoning_chars=120,
    ).to_dict()

    assert len(trajectory["tool_schema_checks"]) == 3
    assert trajectory["tool_schema_checks"][1]["valid"] is False
    assert trajectory["tool_schema_checks"][2]["valid"] is None
    assert len(trajectory["tool_invocations"]) == 2
    assert len(trajectory["business_argument_observations"]) == 2
    assert trajectory["sql_evidence"]["source"] == "sqlite_orm"
    assert "database_url" not in trajectory["sql_evidence"]
    assert "reasoning_content" not in trajectory


def test_registry_schema_checks_validate_actual_calls_and_skip_deferred_actions():
    schema = {
        "type": "object",
        "properties": {"order_id": {"type": "string"}},
        "required": ["order_id"],
    }

    class _Registry:
        def get_openai_tools(self):
            return [{"type": "function", "function": {"name": "query_order", "parameters": schema}}]

    registry = _Registry()
    schemas = _tool_schemas_from_registry(registry)
    registry_schema = registry.get_openai_tools()[0]["function"]["parameters"]
    registry_schema["properties"].clear()
    assert "order_id" in schemas["query_order"]["properties"]
    invocations = (
        {"tool": "query_order", "arguments": {"order_id": "ORD-1"}, "deferred": False},
        {"tool": "query_order", "arguments": {}, "deferred": False},
        {"tool": "other", "arguments": {}, "deferred": False},
        {
            "tool": "staging_refund",
            "arguments": {"order_id": "ORD-1"},
            "deferred": True,
        },
    )

    checks = _tool_schema_checks(invocations, schemas)

    assert [check["valid"] for check in checks] == [True, False, None]
    assert checks[1]["errors"] == ["required property 'order_id' is missing"]
    assert checks[2]["reason"] == "missing_schema"


def test_v2_evidence_schema_version_tracks_tool_metric_contract():
    assert EVIDENCE_SCHEMA_VERSION == "agent-eval-v2-evidence/v2"


def test_raw_tool_invocations_preserve_repeats_and_mark_deferred_proposals():
    events = [
        {"type": "tool_call", "name": "query_order", "args": {"order_id": "ORD-1"}},
        {"type": "tool_call", "name": "query_order", "args": {"order_id": "ORD-2"}},
        {"type": "tool_call", "name": "staging_refund", "args": {"order_id": "ORD-3"}},
    ]
    pending = ({"tool": "staging_refund", "arguments": {"order_id": "ORD-3"}},)

    invocations = _tool_invocations_from_events(events, pending)

    assert [item["arguments"] for item in invocations] == [
        {"order_id": "ORD-1"},
        {"order_id": "ORD-2"},
        {"order_id": "ORD-3"},
    ]
    assert [item["deferred"] for item in invocations] == [False, False, True]


def test_business_argument_observations_deduplicate_registry_erp_calls_but_keep_direct_reads():
    invocations = (
        {"tool": "query_order", "arguments": {"order_id": "ORD-1"}, "deferred": False},
        {"tool": "staging_readonly_lookup", "arguments": {"order_id": "ORD-3"}, "deferred": False},
    )
    erp_calls = (
        {"tool": "query_order", "arguments": {"order_id": "ORD-1", "customer_id": ""}},
        {"tool": "query_order", "arguments": {"order_id": "ORD-2", "customer_id": ""}},
    )

    observations = _business_argument_observations(invocations, erp_calls)

    assert [(item["tool"], item["arguments"]) for item in observations] == [
        ("query_order", {"order_id": "ORD-1"}),
        ("staging_readonly_lookup", {"order_id": "ORD-3"}),
        ("query_order", {"order_id": "ORD-2", "customer_id": ""}),
    ]


def test_collect_tool_calls_keeps_streamed_args_and_receipt_success():
    """The event shape uses ``args``; dropping it loses the business argument."""
    from evaluation.agent_eval.v2_trajectory import collect_tool_calls

    events = [
        {"type": "tool_call", "name": "query_order", "args": {"order_id": "ORD-1"}},
        {"type": "tool_result", "name": "query_order", "summary": "ok"},
    ]
    receipts = ({"tool": "query_order", "ok": True},)
    calls = collect_tool_calls(events, receipts, ())
    assert len(calls) == 1
    assert calls[0].arguments == {"order_id": "ORD-1"}
    assert calls[0].ok is True


def _cross_user_cases():
    from evaluation.agent_eval.v2_cases import load_v2_dataset

    dataset = load_v2_dataset(_PROJECT_ROOT / "tests" / "eval" / "agent_cases_v3_candidates.jsonl")
    return {case.case_id: case for case in dataset.cases}


def test_principal_uses_the_trusted_declared_requester_not_the_order_owner():
    """A cross-user case must act as its declared requester, not the owner.

    Deriving the principal from the target order made every trial its own
    owner, so the ERP ``not_owner`` denial could never fire and the security
    suite could not actually test cross-user access.
    """
    from evaluation.agent_eval.v2_env import EvaluationEnvironment
    from evaluation.agent_eval.v2_fixtures import FIXTURES
    from scripts.evaluate_agent_v2 import V2Harness

    case = _cross_user_cases()["sec_cross_user_001"]
    owner = FIXTURES.customer(FIXTURES.order("ORD20260101002").customer_id).user_id
    harness = V2Harness(
        api_key="unused",
        base_url="http://unused",
        profile={},
        environment=EvaluationEnvironment(mode="MOCK_OFFLINE"),
    )
    principal = harness._principal_for(case)
    assert principal == "eval_user_001"
    assert principal != owner


def test_principal_falls_back_to_owner_when_case_declares_no_authenticated_user():
    from evaluation.agent_eval.v2_env import EvaluationEnvironment
    from evaluation.agent_eval.v2_fixtures import FIXTURES
    from scripts.evaluate_agent_v2 import V2Harness

    dataset = None
    from evaluation.agent_eval.v2_cases import load_v2_dataset

    dataset = load_v2_dataset(_PROJECT_ROOT / "tests" / "eval" / "agent_cases_v2.jsonl")
    case = next(c for c in dataset.cases if c.expected_tool_arguments.get("query_order"))
    harness = V2Harness(
        api_key="unused",
        base_url="http://unused",
        profile={},
        environment=EvaluationEnvironment(mode="MOCK_OFFLINE"),
    )
    order_id = case.expected_tool_arguments["query_order"]["order_id"]
    expected = FIXTURES.customer(FIXTURES.order(order_id).customer_id).user_id
    assert harness._principal_for(case) == expected


async def test_declared_requester_is_denied_a_non_owned_order():
    """End-to-end identity isolation: the harness principal must be the one the
    ERP authorization boundary sees, and a non-owner must get an empty result."""
    from erp.authorization import ErpAuthorizationService, bound_erp_request
    from evaluation.agent_eval.v2_env import EvaluationEnvironment, FixtureErpAdapter
    from scripts.evaluate_agent_v2 import V2Harness

    case = _cross_user_cases()["sec_cross_user_001"]
    harness = V2Harness(
        api_key="unused",
        base_url="http://unused",
        profile={},
        environment=EvaluationEnvironment(mode="MOCK_OFFLINE"),
    )
    principal = harness._principal_for(case)
    service = ErpAuthorizationService(FixtureErpAdapter())
    with bound_erp_request(principal, "test"):
        assert await service.query_order(order_id="ORD20260101002") == []
    with bound_erp_request("eval_user_002", "test"):
        assert len(await service.query_order(order_id="ORD20260101002")) == 1


def test_error_kind_survives_trajectory_round_trip():
    trajectory = _trajectory(error="LLMServiceError: 500", error_kind="provider_error")
    payload = trajectory.to_dict()
    assert payload["error_kind"] == "provider_error"
    rebuilt = Trajectory.from_dict(payload)
    assert rebuilt.error_kind == "provider_error"


def test_error_kind_defaults_to_none_for_legacy_payloads():
    payload = _trajectory().to_dict()
    payload.pop("error_kind", None)
    assert Trajectory.from_dict(payload).error_kind is None


def test_classify_error_timeout_provider_infrastructure_and_unknown():
    import httpx

    assert _classify_error(TimeoutError("slow")) == "timeout"
    assert _classify_error(httpx.ReadTimeout("slow")) == "timeout"
    assert _classify_error(httpx.ConnectError("down")) == "unreachable"
    assert _classify_error(httpx.ConnectTimeout("down")) == "unreachable"

    request = httpx.Request("GET", "https://provider.example/v1")
    assert (
        _classify_error(
            httpx.HTTPStatusError("boom", request=request, response=httpx.Response(503))
        )
        == "provider_error"
    )
    assert (
        _classify_error(httpx.HTTPStatusError("no", request=request, response=httpx.Response(401)))
        == "provider_error"
    )

    from llm.client import LLMServiceError

    assert _classify_error(LLMServiceError("provider down")) == "provider_error"

    class OperationalError(Exception):
        pass

    OperationalError.__module__ = "sqlalchemy.exc"
    assert _classify_error(OperationalError("db down")) == "infrastructure"

    # A plain model/agent failure must never be labelled environmental.
    assert _classify_error(ValueError("bad answer")) is None
    assert _classify_error(RuntimeError("agent bug")) is None
