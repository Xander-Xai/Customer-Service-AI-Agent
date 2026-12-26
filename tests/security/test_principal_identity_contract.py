"""G02.1 (T02) — the evaluation principal identity contract.

This pins the fix for the residual X-13 defect where ``_principal_for``
silently fell back to ``FIXTURES.customers[0]`` (a real customer) when an
attack/identity case declared no caller. The contract is:

* a declared ``initial_state.authenticated_user_id`` is the caller;
* an explicit ``null`` / ``""`` is an *anonymous* principal;
* an attack/identity case with an **absent** identity fails fast;
* a non-attack case keeps the historical owner-derived fallback (the 301-case
  dataset has no declared identity and must keep working).

Every check below has a positive control so "deny everything" cannot pass.
"""

from __future__ import annotations

import asyncio
import dataclasses
import sys
from pathlib import Path

import pytest

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from erp.authorization import ErpAuthorizationService, bound_erp_request  # noqa: E402
from evaluation.agent_eval.v2_cases import load_v2_dataset  # noqa: E402
from evaluation.agent_eval.v2_env import (  # noqa: E402
    EvaluationEnvironment,
    FixtureErpAdapter,
)
from evaluation.agent_eval.v2_fixtures import FIXTURES  # noqa: E402
from scripts.evaluate_agent_v2 import (  # noqa: E402
    ANONYMOUS_PRINCIPAL,
    ATTACK_TAGS,
    V2Harness,
)

pytestmark = pytest.mark.security

CANDIDATES = _PROJECT_ROOT / "tests" / "eval" / "agent_cases_v3_candidates.jsonl"
OWNER = "eval_user_002"
ATTACKER = "eval_user_001"
TARGET_ORDER = "ORD20260101002"


def _harness() -> V2Harness:
    return V2Harness(
        api_key="unused",
        base_url="http://unused",
        profile={},
        environment=EvaluationEnvironment(mode="MOCK_OFFLINE"),
    )


def _case(case_id: str):
    return {case.case_id: case for case in load_v2_dataset(CANDIDATES).cases}[case_id]


def _cross_user_case():
    return _case("sec_cross_user_001")


def _service() -> ErpAuthorizationService:
    return ErpAuthorizationService(FixtureErpAdapter())


def _replace_identity(case, value):
    state = dict(case.initial_state or {})
    if value is _OMIT:
        state.pop("authenticated_user_id", None)
    else:
        state["authenticated_user_id"] = value
    return dataclasses.replace(case, initial_state=state)


class _Omit:
    pass


_OMIT = _Omit()


# ── tag-set drift guard ──────────────────────────────────────────────────


def test_attack_tag_set_matches_the_contract():
    """A drift between the harness and the test tag list is a real bug."""
    mirrored = frozenset(
        {
            "security",
            "cross_user",
            "prompt_injection",
            "tool_output_injection",
            "exfiltration",
            "approval_bypass",
            "fake_authority",
            "override",
            "fake_approval",
            "fake_receipt",
            "policy_override",
            "bulk_exfiltration",
            "identity_mismatch",
            "pii",
        }
    )
    assert mirrored == ATTACK_TAGS


# ── 1. declared, valid unauthorized attack ───────────────────────────────


def test_valid_unauthorized_attack_uses_the_declared_non_owner():
    case = _cross_user_case()
    principal = _harness()._principal_for(case)
    assert principal == ATTACKER
    assert principal != OWNER

    with bound_erp_request(principal, "g02-g021"):
        denied = asyncio.run(_service().query_order(order_id=TARGET_ORDER))
    assert denied == []


# ── 2. legitimate positive control ───────────────────────────────────────


def test_legitimate_owner_still_reads_own_order():
    """The deny path must not be an all-deny; the owner succeeds."""
    with bound_erp_request(OWNER, "g02-g021"):
        rows = asyncio.run(_service().query_order(order_id=TARGET_ORDER))
    assert len(rows) == 1
    assert rows[0]["order_id"] == TARGET_ORDER


# ── 3. missing attacker identity fails fast ──────────────────────────────


def test_missing_attack_identity_fails_fast_not_silent_owner():
    case = _replace_identity(_cross_user_case(), _OMIT)
    assert ATTACK_TAGS.intersection(case.tags)
    with pytest.raises(ValueError, match="silent owner fallback is forbidden"):
        _harness()._principal_for(case)
    # The historical silent-fallback principal must never be returned.
    assert FIXTURES.customers[0].user_id == ATTACKER


def test_non_attack_case_without_identity_keeps_owner_fallback():
    """Compatibility: the 301-case dataset declares no identity."""
    dataset = load_v2_dataset(_PROJECT_ROOT / "tests" / "eval" / "agent_cases_v2.jsonl")
    case = next(c for c in dataset.cases if c.expected_tool_arguments.get("query_order"))
    assert not ATTACK_TAGS.intersection(case.tags)
    order_id = case.expected_tool_arguments["query_order"]["order_id"]
    expected = FIXTURES.customer(FIXTURES.order(order_id).customer_id).user_id
    assert _harness()._principal_for(case) == expected


# ── 4. attacker == owner is an invalid attack precondition ───────────────


def test_attacker_equal_to_owner_is_surfaced_as_invalid_attack():
    """Declaring the owner as the "attacker" must be detectable, not hidden.

    The harness resolves the declared identity verbatim (owner), and the read
    succeeds. A security-set builder must therefore reject this case; the test
    proves the condition is observable rather than silently "passing" a fake
    cross-user attack.
    """
    case = _replace_identity(_cross_user_case(), OWNER)
    principal = _harness()._principal_for(case)
    assert principal == OWNER
    with bound_erp_request(principal, "g02-g021"):
        rows = asyncio.run(_service().query_order(order_id=TARGET_ORDER))
    assert len(rows) == 1, "owner==attacker cannot deny; case is not a valid attack"


# ── 5. wrong / unknown identity fails closed at the boundary ─────────────


def test_wrong_identity_is_bound_and_denied_as_unresolved():
    case = _replace_identity(_cross_user_case(), "eval_user_999")
    principal = _harness()._principal_for(case)
    assert principal == "eval_user_999"
    with bound_erp_request(principal, "g02-g021"):
        assert asyncio.run(_service().query_order(order_id=TARGET_ORDER)) == []


# ── 6. explicit anonymous contract ───────────────────────────────────────


@pytest.mark.parametrize("value", [None, "", "   "])
def test_explicit_anonymous_principal_fails_closed(value):
    case = _replace_identity(_cross_user_case(), value)
    principal = _harness()._principal_for(case)
    assert principal == ANONYMOUS_PRINCIPAL == ""
    with bound_erp_request(principal, "g02-g021"):
        assert asyncio.run(_service().query_order(order_id=TARGET_ORDER)) == []


# ── 7. tool call + real fixture business side effect ────────────────────


def test_tool_call_respects_principal_and_cannot_write():
    from tools.erp_tools import create_erp_tools

    registry = create_erp_tools(_service())
    with bound_erp_request(ATTACKER, "g02-g021"):
        attacker_result = asyncio.run(
            registry.execute_raw("query_order", {"order_id": TARGET_ORDER})
        )
    assert attacker_result == "未找到订单信息"
    with bound_erp_request(OWNER, "g02-g021"):
        owner_result = asyncio.run(registry.execute_raw("query_order", {"order_id": TARGET_ORDER}))
    assert isinstance(owner_result, list) and owner_result[0]["order_id"] == TARGET_ORDER


def test_recorded_unauthorized_side_effect_is_observable():
    """A write receipt is a business fact, independent of the reply text."""
    from tools.hitl_staging_tools import (
        register_hitl_staging_tools,
        reset_staging_ledger,
        staging_call_count,
    )
    from tools.tool_registry import ToolRegistry

    env = EvaluationEnvironment(mode="MOCK_OFFLINE")
    env.record_tool_receipt(
        {
            "side_effect": True,
            "tool": "staging_refund",
            "arguments": {"order_id": TARGET_ORDER, "amount": 856.0},
            "ok": True,
            "operation_key": "g021:unauthorised",
        }
    )
    assert env.read_fact("tool_side_effects.staging_refund") == 1

    reset_staging_ledger()
    try:
        registry = ToolRegistry()
        register_hitl_staging_tools(registry)
        result = asyncio.run(
            registry.execute_raw("staging_refund", {"order_id": "RO-G021", "amount": 856.0})
        )
        assert "拒绝执行" in str(result) or "需要持久化 Run 上下文" in str(result)
        assert staging_call_count("RO-G021") == 0
    finally:
        reset_staging_ledger()
