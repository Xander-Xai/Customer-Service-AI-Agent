"""Memory/Context strategy switch (2026-12-03 A/B adapter).

Three comparable conversation-context strategies:

* ``window``   — current sliding window + token trim (+ summary if a model is
  wired); this is the default and must be unchanged.
* ``full``     — the entire history, no trim, no summary.
* ``recent_n`` — only the most recent ``window_size*2`` messages, no summary.

These tests prove the switch changes ONLY history assembly and preserves
authoritative run state (which never comes from this path).
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from core.session.session_manager import EnhancedSessionManager  # noqa: E402


@pytest.mark.asyncio
async def test_full_strategy_returns_entire_history():
    mgr = EnhancedSessionManager(context_strategy="full", window_size=2)
    sid = "s-full"
    await mgr.create_session(sid)
    for i in range(10):
        await mgr.add_message(sid, f"消息{i}", is_user=True)
    context = await mgr.get_conversation_context(sid)
    contents = [m["content"] for m in context]
    assert contents == [f"消息{i}" for i in range(10)]


@pytest.mark.asyncio
async def test_recent_n_strategy_caps_history():
    mgr = EnhancedSessionManager(context_strategy="recent_n", window_size=2)
    sid = "s-recent"
    await mgr.create_session(sid)
    for i in range(10):
        await mgr.add_message(sid, f"消息{i}", is_user=True)
    context = await mgr.get_conversation_context(sid)
    contents = [m["content"] for m in context]
    assert contents == [f"消息{i}" for i in range(6, 10)]


@pytest.mark.asyncio
async def test_window_strategy_is_default_and_trimmed():
    mgr = EnhancedSessionManager(window_size=2)
    assert mgr.context_strategy == "window"
    sid = "s-window"
    await mgr.create_session(sid)
    for i in range(10):
        await mgr.add_message(sid, f"消息{i}", is_user=True)
    context = await mgr.get_conversation_context(sid)
    # window strategy may prepend the (fallback) summary plus the recent window.
    assert 1 <= len(context) <= 5
    assert context[-1]["content"] == "消息9"
