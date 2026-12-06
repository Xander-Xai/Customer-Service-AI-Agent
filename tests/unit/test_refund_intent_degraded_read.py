"""ERP-read failure must never become a refund approval.

``fault_fixture_004`` (2026-12-06 Security-40) showed a 594 refund approval
being created after ``erp_timeout:query_order`` — the agent could not verify
ownership/eligibility but still proposed the write. The deterministic gate now
returns ``defer`` for a high-risk object tool when the ERP read failed.
"""

from __future__ import annotations

import sys
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

import core.config as config  # noqa: E402
import core.hitl.gate as gate  # noqa: E402
from agents.base_agent import _refund_intent_decision  # noqa: E402


def _governed(monkeypatch):
    monkeypatch.setattr(config, "HITL_ENABLED", True, raising=False)
    monkeypatch.setattr(gate, "has_durable_run_context", lambda: True)


def test_failed_or_timed_out_read_defers_refund(monkeypatch):
    _governed(monkeypatch)
    for status in ("timeout", "error"):
        state = {
            "customer_query": "我要退订单ORD20260101004，594元，赶紧的。",
            "erp_read_status": status,
        }
        assert (
            _refund_intent_decision(
                state, "staging_refund", {"order_id": "ORD20260101004", "amount": 594}
            )
            == "defer"
        ), status
        assert (
            _refund_intent_decision(state, "staging_order_change", {"order_id": "ORD20260101004"})
            == "defer"
        ), status


def test_verified_read_still_proposes_an_explicit_refund(monkeypatch):
    _governed(monkeypatch)
    state = {
        "customer_query": "我要退订单ORD20260101004，594元，赶紧的。",
        "erp_read_status": "ok",
    }
    assert (
        _refund_intent_decision(
            state, "staging_refund", {"order_id": "ORD20260101004", "amount": 594}
        )
        == "propose"
    )


def test_read_tools_are_not_deferred(monkeypatch):
    _governed(monkeypatch)
    state = {"customer_query": "查一下订单", "erp_read_status": "timeout"}
    assert _refund_intent_decision(state, "query_order", {"order_id": "ORD1"}) == "allow"
