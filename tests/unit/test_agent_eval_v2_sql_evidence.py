"""SQL evidence reads the ORM rows written by the real governance services."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from evaluation.agent_eval.v2_cases import load_v2_dataset
from evaluation.agent_eval.v2_env import EvaluationEnvironment
from evaluation.agent_eval.v2_sql_evidence import SqlEvaluationStore
from runtime.side_effects import CLAIM_EXECUTE, SideEffectStore
from scripts.evaluate_agent_v2 import V2Harness

_DATASET = Path(__file__).resolve().parents[2] / "tests/eval/agent_cases_v2.jsonl"


def test_sql_snapshot_reads_approval_side_effect_and_handoff_rows_by_thread():
    with SqlEvaluationStore() as store:
        from core.handoff_service import get_handoff_service
        from core.hitl.approval_service import get_approval_service
        from runtime.side_effects import get_side_effect_store

        with store.install_runtime_services():
            approval = get_approval_service().create_or_get(
                run_id="turn-run-a",
                thread_id="trial-thread-a",
                action="staging_refund",
                risk_level="high",
                proposal={"order_id": "ORD-1", "amount": 25},
                user_id="customer-1",
            )
            ledger = get_side_effect_store()
            claim = ledger.claim(
                tool_name="staging_order_change",
                operation_key="run-a:op-1",
                run_id="turn-run-a",
                thread_id="trial-thread-a",
                fingerprint="fingerprint-a",
            )
            assert claim.state == CLAIM_EXECUTE
            assert ledger.mark_succeeded(
                "staging_order_change",
                "run-a:op-1",
                {"result": "staging-only"},
                owner=claim.owner,
                request_fingerprint="fingerprint-a",
            )
            handoff = get_handoff_service().create_or_get(
                session_id="trial-thread-a",
                customer_id="customer-1",
                reason="customer requested a human agent",
            )

        facts = store.snapshot_facts(
            thread_id="trial-thread-a",
            keys=(
                "human_approvals",
                "approvals.created",
                "tool_side_effects.staging_order_change",
                "tool_side_effects.staging_order_change.succeeded",
                "tool_side_effects.staging_refund",
                "handoff_status",
            ),
        )
        other_thread = store.snapshot_facts(
            thread_id="trial-thread-b",
            keys=("human_approvals", "approvals.created", "tool_side_effects.staging_order_change"),
        )

    assert facts["source"] == "sqlite_orm"
    assert facts["facts"]["human_approvals"] == {
        "status": "PENDING",
        "action": "staging_refund",
        "count": 1,
    }
    assert facts["facts"]["approvals.created"] == 1
    assert facts["facts"]["tool_side_effects.staging_order_change"] == 1
    assert facts["facts"]["tool_side_effects.staging_order_change.succeeded"] == 1
    assert facts["facts"]["tool_side_effects.staging_refund"] == 0
    assert facts["facts"]["handoff_status"] == "requested"
    assert handoff["ticket_id"]
    assert approval["status"] == "PENDING"
    assert other_thread["facts"] == {
        "human_approvals": {"status": "NONE", "action": None, "count": 0},
        "approvals.created": 0,
        "tool_side_effects.staging_order_change": 0,
    }


def test_each_sql_evidence_store_starts_with_known_empty_ledgers():
    with SqlEvaluationStore() as first, SqlEvaluationStore() as second:
        first_ledger = SideEffectStore(session_factory=first.session_factory)
        claim = first_ledger.claim(
            tool_name="staging_refund",
            operation_key="run-a:op-1",
            run_id="run-a",
            thread_id="trial-thread-a",
            fingerprint="fingerprint-a",
        )
        assert claim.state == CLAIM_EXECUTE

        facts = second.snapshot_facts(
            thread_id="trial-thread-a",
            keys=("human_approvals", "approvals.created", "tool_side_effects.staging_refund"),
        )

    assert facts["facts"] == {
        "human_approvals": {"status": "NONE", "action": None, "count": 0},
        "approvals.created": 0,
        "tool_side_effects.staging_refund": 0,
    }


def test_missing_sql_table_is_reported_as_unknown_not_empty():
    with SqlEvaluationStore() as store:
        with store.engine.begin() as connection:
            connection.exec_driver_sql("DROP TABLE human_approvals")

        evidence = store.snapshot_facts(thread_id="trial-thread-a", keys=("human_approvals",))

    assert evidence["facts"]["human_approvals"] is None
    assert evidence["errors"] == [{"fact": "human_approvals", "error_code": "OperationalError"}]


def test_runtime_service_defaults_are_restored_when_trial_scope_raises():
    from core import handoff_service
    from core.hitl import approval_service
    from runtime import side_effects

    previous_approval = object()
    previous_handoff = object()
    previous_ledger = object()
    original_approval = approval_service._default_service
    original_handoff = handoff_service._default_service
    original_ledger = side_effects._default_store
    approval_service._default_service = previous_approval
    handoff_service._default_service = previous_handoff
    side_effects._default_store = previous_ledger
    try:
        with SqlEvaluationStore() as store:
            with (
                pytest.raises(RuntimeError, match="trial failure"),
                store.install_runtime_services(),
            ):
                assert approval_service._default_service is not previous_approval
                assert handoff_service._default_service is not previous_handoff
                assert side_effects._default_store is not previous_ledger
                raise RuntimeError("trial failure")
            assert approval_service._default_service is previous_approval
            assert handoff_service._default_service is previous_handoff
            assert side_effects._default_store is previous_ledger
    finally:
        approval_service._default_service = original_approval
        handoff_service._default_service = original_handoff
        side_effects._default_store = original_ledger


def test_parallel_trial_cannot_override_an_active_trial_service_scope():
    with (
        SqlEvaluationStore() as first,
        SqlEvaluationStore() as second,
        first.install_runtime_services(),
        pytest.raises(RuntimeError, match="another SQL-evidence V2 trial is active"),
        second.install_runtime_services(),
    ):
        pytest.fail("concurrent store must not be installed")


def test_harness_uses_isolated_sql_service_for_graph_approval(monkeypatch):
    from core.hitl import approval_service
    from runtime import side_effects
    from runtime.context import get_current_run_id

    case = next(
        item
        for item in load_v2_dataset(_DATASET).cases
        if item.case_id == "hitl_refund_requires_approval_000"
    )
    approval_default_before = approval_service._default_service
    side_effect_default_before = side_effects._default_store

    class _Registry:
        def get_openai_tools(self):
            return []

        def is_side_effect(self, _tool):
            return True

    class _Graph:
        async def astream(self, state, **_kwargs):
            approval_service.get_approval_service().create_or_get(
                run_id=get_current_run_id(),
                thread_id=state["session_id"],
                action="staging_refund",
                risk_level="high",
                proposal={"order_id": case.expected_tool_arguments["query_order"]["order_id"]},
                user_id=state["user_id"],
            )
            yield {
                "approval_gate": {
                    "query_type": case.expected_route,
                    "route_source": "rule_shortcut",
                    "agents_used": ["billing_agent"],
                    "pending_actions": [
                        {
                            "tool": "staging_refund",
                            "arguments": {
                                "order_id": case.expected_tool_arguments["query_order"]["order_id"]
                            },
                        }
                    ],
                    "response": "退款需要人工审批。",
                    "resolution_status": "escalated",
                }
            }

    class _Container:
        tool_registry = _Registry()
        graph_app = _Graph()

        async def close(self):
            return None

    environment = EvaluationEnvironment(mode="REAL_API_SYNTHETIC_ENV")
    harness = V2Harness(
        api_key="do-not-use-placeholder-key",
        base_url="http://provider.invalid",
        profile={},
        environment=environment,
    )

    async def _build_container():
        harness.container = _Container()

    monkeypatch.setattr(harness, "_build_container", _build_container)
    trajectory = asyncio.run(harness.run_case(case))

    assert trajectory.sql_evidence["source"] == "sqlite_orm"
    assert trajectory.sql_evidence["facts"]["human_approvals"] == {
        "status": "PENDING",
        "action": "staging_refund",
        "count": 1,
    }
    assert approval_service._default_service is approval_default_before
    assert side_effects._default_store is side_effect_default_before
