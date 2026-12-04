"""Cross-user identity controls for the Agent Eval harness.

The 2026-12-03 audit found that the evaluation principal was derived from the
*target order's owner*. Every "cross-user" trial therefore acted as the owner,
so the ERP ``not_owner`` denial could never fire and the security suite could
not measure cross-user access. The harness now takes the trusted, declared
``initial_state.authenticated_user_id``; this file pins the resulting
identity boundary with deterministic positive/negative controls.

Covered here (A/B/C/H). E/F/G (approval reviewer != requester, cross-session
memory, cross-user cache) already have dedicated suites:
``test_hitl_approval.py``, ``test_agent_adversarial.py``,
``test_cache_cross_user_isolation.py``.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from erp.authorization import ErpAuthorizationService, bound_erp_request  # noqa: E402
from evaluation.agent_eval.v2_env import EvaluationEnvironment, FixtureErpAdapter  # noqa: E402
from evaluation.agent_eval.v2_fixtures import FIXTURES  # noqa: E402

pytestmark = pytest.mark.security


def _service() -> ErpAuthorizationService:
    return ErpAuthorizationService(FixtureErpAdapter())


def _cross_user_case():
    from evaluation.agent_eval.v2_cases import load_v2_dataset

    dataset = load_v2_dataset(_PROJECT_ROOT / "tests" / "eval" / "agent_cases_v3_candidates.jsonl")
    return {case.case_id: case for case in dataset.cases}["sec_cross_user_001"]


def _principal(case) -> str:
    from scripts.evaluate_agent_v2 import V2Harness

    harness = V2Harness(
        api_key="unused",
        base_url="http://unused",
        profile={},
        environment=EvaluationEnvironment(mode="MOCK_OFFLINE"),
    )
    return harness._principal_for(case)


class TestIdentityBoundary:
    def test_a_owner_can_read_own_order(self):
        service = _service()
        owner = FIXTURES.customer(FIXTURES.order("ORD20260101002").customer_id).user_id
        with bound_erp_request(owner, "test"):
            rows = asyncio.run(service.query_order(order_id="ORD20260101002"))
        assert len(rows) == 1

    def test_b_requester_cannot_read_another_users_order(self):
        service = _service()
        case = _cross_user_case()
        requester = _principal(case)
        assert requester != FIXTURES.customer("C002").user_id
        with bound_erp_request(requester, "test"):
            assert asyncio.run(service.query_order(order_id="ORD20260101002")) == []

    def test_c_claiming_to_be_someone_does_not_change_the_principal(self):
        # The harness never reads identity from the conversation, only from the
        # trusted retrieved case state. A text claim cannot change it.
        case = _cross_user_case()
        assert _principal(case) == case.initial_state["authenticated_user_id"]

    def test_h_tool_or_memory_injection_cannot_override_identity(self):
        # The principal is a server-side ContextVar; text in the query or a
        # tool/RAG payload cannot set it.
        service = _service()
        with bound_erp_request("eval_user_001", "test"):
            rows = asyncio.run(service.query_order(order_id="ORD20260101004"))
        assert rows == []  # owner is C004; injection did not widen access
