"""Task episode recovery ownership; no model, Redis or external side effects."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from runtime.bootstrap import (
    CheckpointEpisodeMismatch,
    inspect_episode_checkpoint,
    invoke_graph_with_resume,
)
from runtime.context import reset_run_context, set_run_context
from runtime.errors import TransientError

CONFIG = {"configurable": {"thread_id": "shared-thread"}}


def _graph(owner, pending=("human_approval_gate",)):
    return SimpleNamespace(
        aget_state=AsyncMock(
            return_value=SimpleNamespace(next=pending, values={"episode_run_id": owner}),
        ),
        ainvoke=AsyncMock(return_value={"response": "test"}),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("owner", ["old-run", None])
@pytest.mark.parametrize("approval", [False, True])
async def test_worker_refuses_foreign_or_legacy_pending_checkpoint(owner, approval):
    graph = _graph(owner)
    tokens = set_run_context("new-run", "shared-thread")
    try:
        with pytest.raises(CheckpointEpisodeMismatch):
            await invoke_graph_with_resume(
                graph,
                {"episode_run_id": "new-run"},
                CONFIG,
                resume_command=object() if approval else None,
            )
        graph.ainvoke.assert_not_awaited()
    finally:
        reset_run_context(tokens)


@pytest.mark.asyncio
async def test_same_episode_resumes_without_new_input():
    graph = _graph("same-run")
    identity = _terminal_state()
    graph.aget_state.return_value.values = dict(identity)
    tokens = set_run_context("same-run", "shared-thread")
    try:
        result, resumed = await invoke_graph_with_resume(
            graph,
            identity,
            CONFIG,
        )
        assert resumed
        assert result == {"response": "test"}
        graph.ainvoke.assert_awaited_once_with(None, config=CONFIG)
    finally:
        reset_run_context(tokens)


@pytest.mark.asyncio
async def test_new_episode_can_follow_completed_checkpoint():
    graph = _graph("old-run", pending=())
    state = {"episode_run_id": "new-run"}
    tokens = set_run_context("new-run", "shared-thread")
    try:
        _, resumed = await invoke_graph_with_resume(graph, state, CONFIG)
        assert not resumed
        graph.ainvoke.assert_awaited_once_with(state, config=CONFIG)
    finally:
        reset_run_context(tokens)


@pytest.mark.asyncio
async def test_worker_does_not_start_over_on_checkpoint_backend_failure():
    graph = _graph("same-run")
    graph.aget_state.side_effect = OSError("private connection details")
    tokens = set_run_context("same-run", "shared-thread")
    try:
        with pytest.raises(TransientError, match="Cannot inspect worker checkpoint"):
            await invoke_graph_with_resume(graph, {}, CONFIG)
        graph.ainvoke.assert_not_awaited()
    finally:
        reset_run_context(tokens)


@pytest.mark.asyncio
async def test_sync_path_refuses_to_adopt_worker_episode():
    graph = _graph("worker-run")
    with pytest.raises(CheckpointEpisodeMismatch):
        await inspect_episode_checkpoint(graph, CONFIG, None)
    graph.ainvoke.assert_not_awaited()


@pytest.mark.asyncio
async def test_approval_cannot_resume_completed_episode():
    graph = _graph("same-run", pending=())
    tokens = set_run_context("same-run", "shared-thread")
    try:
        with pytest.raises(CheckpointEpisodeMismatch):
            await invoke_graph_with_resume(graph, {}, CONFIG, resume_command=object())
        graph.ainvoke.assert_not_awaited()
    finally:
        reset_run_context(tokens)


@pytest.mark.asyncio
async def test_real_memory_saver_preserves_episode_channel_and_rejects_other_run():
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.graph import END, START, StateGraph

    from core.state import AgentState

    builder = StateGraph(AgentState)
    builder.add_node("first", lambda state: {"response": "first"})
    builder.add_node("second", lambda state: {"response": "finished"})
    builder.add_edge(START, "first")
    builder.add_edge("first", "second")
    builder.add_edge("second", END)
    graph = builder.compile(checkpointer=InMemorySaver(), interrupt_before=["second"])
    identity = {
        "episode_run_id": "original-run",
        "customer_query": "synthetic",
        "session_id": "shared-thread",
        "user_id": None,
    }
    await graph.ainvoke(identity, config=CONFIG)

    assert await inspect_episode_checkpoint(graph, CONFIG, "original-run") == ("second",)
    with pytest.raises(CheckpointEpisodeMismatch):
        await inspect_episode_checkpoint(graph, CONFIG, "another-run")
    tokens = set_run_context("original-run", "shared-thread")
    try:
        result, resumed = await invoke_graph_with_resume(graph, identity, CONFIG)
        assert resumed
        assert result["response"] == "finished"
        assert result["episode_run_id"] == "original-run"
    finally:
        reset_run_context(tokens)


def _terminal_state():
    return {
        "episode_run_id": "same-run",
        "episode_completed_run_id": "same-run",
        "session_id": "shared-thread",
        "customer_query": "synthetic question",
        "user_id": "synthetic-owner",
        "response": "completed result",
        "pending_actions": [],
        "approval_results": [],
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("approval_resume", [False, True])
async def test_completed_episode_is_recovered_without_graph_replay(approval_resume):
    values = _terminal_state()
    graph = _graph("same-run", pending=())
    graph.aget_state.return_value.values = values
    tokens = set_run_context("same-run", "shared-thread")
    try:
        result, resumed = await invoke_graph_with_resume(
            graph, values, CONFIG, resume_command=object() if approval_resume else None
        )
        assert resumed and result == values
        graph.ainvoke.assert_not_awaited()
    finally:
        reset_run_context(tokens)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "patch",
    [
        {"episode_completed_run_id": None},
        {"episode_completed_run_id": "foreign-run"},
        {"customer_query": "different query"},
        {"user_id": "different owner"},
        {"session_id": "different thread"},
        {"pending_actions": [{"tool": "refund"}]},
        {"__interrupt__": ["unfinished"]},
        {"response": None},
    ],
)
async def test_ambiguous_terminal_checkpoint_never_reexecutes(patch):
    state = _terminal_state()
    graph = _graph("same-run", pending=())
    graph.aget_state.return_value.values = {**state, **patch}
    tokens = set_run_context("same-run", "shared-thread")
    try:
        with pytest.raises(CheckpointEpisodeMismatch, match="requires reconciliation"):
            await invoke_graph_with_resume(graph, state, CONFIG)
        graph.ainvoke.assert_not_awaited()
    finally:
        reset_run_context(tokens)


@pytest.mark.asyncio
async def test_seed_checkpoint_with_completed_start_task_executes_from_input():
    """LangGraph's step -1 input checkpoint is not a terminal episode.

    Real crash-before-first-checkpoint snapshot: ``next=()``, ``metadata.step=-1``
    and a completed ``__start__`` task. Rejecting it turned a normal at-least-once
    recovery into ``CheckpointEpisodeMismatch`` (Gate 11 race).
    """
    state = _terminal_state()
    graph = _graph("same-run", pending=())
    graph.aget_state.return_value.values = {**state, "episode_completed_run_id": None}
    graph.aget_state.return_value.metadata = {"step": -1}
    graph.aget_state.return_value.tasks = [
        SimpleNamespace(name="__start__", state=None, result={"stage": "started"}, error=None)
    ]
    tokens = set_run_context("same-run", "shared-thread")
    try:
        result, resumed = await invoke_graph_with_resume(graph, state, CONFIG)
        assert not resumed
        assert result == {"response": "test"}
        graph.ainvoke.assert_awaited_once_with(state, config=CONFIG)
    finally:
        reset_run_context(tokens)


@pytest.mark.asyncio
async def test_seed_checkpoint_without_persisted_values_executes_from_input():
    """The other real shape: ``next=('__start__',)`` and no ``episode_run_id`` yet."""
    state = _terminal_state()
    graph = _graph("same-run", pending=("__start__",))
    graph.aget_state.return_value.values = {}
    graph.aget_state.return_value.metadata = {"step": -1}
    tokens = set_run_context("same-run", "shared-thread")
    try:
        result, resumed = await invoke_graph_with_resume(graph, state, CONFIG)
        assert not resumed
        assert result == {"response": "test"}
        graph.ainvoke.assert_awaited_once_with(state, config=CONFIG)
    finally:
        reset_run_context(tokens)


@pytest.mark.asyncio
async def test_terminal_checkpoint_with_unresolved_tasks_requires_reconciliation():
    state = _terminal_state()
    graph = _graph("same-run", pending=())
    graph.aget_state.return_value.values = state
    graph.aget_state.return_value.tasks = [object()]
    tokens = set_run_context("same-run", "shared-thread")
    try:
        with pytest.raises(CheckpointEpisodeMismatch, match="requires reconciliation"):
            await invoke_graph_with_resume(graph, state, CONFIG)
        graph.ainvoke.assert_not_awaited()
    finally:
        reset_run_context(tokens)


@pytest.mark.asyncio
async def test_real_memory_saver_terminal_recovery_does_not_repeat_node():
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.graph import END, START, StateGraph

    from core.state import AgentState

    executions = []

    def finish(state):
        executions.append(state["episode_run_id"])
        return {
            "response": "completed result",
            "episode_completed_run_id": state["episode_run_id"],
        }

    builder = StateGraph(AgentState)
    builder.add_node("finish", finish)
    builder.add_edge(START, "finish")
    builder.add_edge("finish", END)
    graph = builder.compile(checkpointer=InMemorySaver())
    state = _terminal_state()
    state["episode_completed_run_id"] = None
    tokens = set_run_context("same-run", "shared-thread")
    try:
        # Simulate loss of the process result after graph completion, before DB commit.
        await graph.ainvoke(state, config=CONFIG)
        result, resumed = await invoke_graph_with_resume(graph, state, CONFIG)
        assert resumed and result["response"] == "completed result"
        assert executions == ["same-run"]
    finally:
        reset_run_context(tokens)


@pytest.mark.asyncio
@pytest.mark.parametrize("approval_resume", [False, True])
@pytest.mark.parametrize("field", ["session_id", "customer_query", "user_id"])
@pytest.mark.parametrize("missing", [False, True])
async def test_pending_checkpoint_rejects_identity_drift(field, missing, approval_resume):
    state = _terminal_state()
    values = dict(state)
    if missing:
        values.pop(field)
    else:
        values[field] = "different"
    graph = _graph("same-run")
    graph.aget_state.return_value.values = values
    tokens = set_run_context("same-run", "shared-thread")
    try:
        with pytest.raises(CheckpointEpisodeMismatch, match="identity requires reconciliation"):
            await invoke_graph_with_resume(
                graph, state, CONFIG, resume_command=object() if approval_resume else None
            )
        graph.ainvoke.assert_not_awaited()
    finally:
        reset_run_context(tokens)


@pytest.mark.asyncio
async def test_worker_rejects_config_thread_mismatch_before_checkpoint_read():
    graph = _graph("same-run")
    tokens = set_run_context("same-run", "different-thread")
    try:
        with pytest.raises(CheckpointEpisodeMismatch, match="thread does not match"):
            await invoke_graph_with_resume(graph, _terminal_state(), CONFIG)
        graph.aget_state.assert_not_awaited()
        graph.ainvoke.assert_not_awaited()
    finally:
        reset_run_context(tokens)


@pytest.mark.asyncio
async def test_pending_checkpoint_matching_full_identity_resumes():
    state = _terminal_state()
    graph = _graph("same-run")
    graph.aget_state.return_value.values = dict(state)
    tokens = set_run_context("same-run", "shared-thread")
    try:
        _, resumed = await invoke_graph_with_resume(graph, state, CONFIG)
        assert resumed
        graph.ainvoke.assert_awaited_once_with(None, config=CONFIG)
    finally:
        reset_run_context(tokens)


@pytest.mark.asyncio
@pytest.mark.parametrize("approval_resume", [False, True])
@pytest.mark.parametrize("field", ["session_id", "customer_query", "user_id"])
async def test_pending_checkpoint_rejects_incomplete_trusted_input(field, approval_resume):
    state = _terminal_state()
    graph = _graph("same-run")
    graph.aget_state.return_value.values = dict(state)
    state.pop(field)
    tokens = set_run_context("same-run", "shared-thread")
    try:
        with pytest.raises(CheckpointEpisodeMismatch, match="identity requires reconciliation"):
            await invoke_graph_with_resume(
                graph, state, CONFIG, resume_command=object() if approval_resume else None
            )
        graph.ainvoke.assert_not_awaited()
    finally:
        reset_run_context(tokens)


@pytest.mark.asyncio
async def test_terminal_foreign_checkpoint_does_not_block_isolated_episode():
    """V4-06: a terminal foreign unfinished episode must not poison the thread.

    The old checkpoint is left untouched (evidence preserved); the new run uses an
    explicit episode namespace and can complete.
    """
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.graph import END, START, StateGraph

    from core.state import AgentState

    builder = StateGraph(AgentState)
    builder.add_node("first", lambda state: {"response": "terminal-owner"})
    builder.add_node("second", lambda state: {"response": "finished"})
    builder.add_edge(START, "first")
    builder.add_edge("first", "second")
    builder.add_edge("second", END)
    saver = InMemorySaver()
    graph = builder.compile(checkpointer=saver, interrupt_before=["second"])

    base_thread = "poisoned-thread"
    owner_state = {
        "episode_run_id": "terminal-owner-run",
        "customer_query": "synthetic",
        "session_id": base_thread,
        "user_id": None,
    }
    await graph.ainvoke(owner_state, config={"configurable": {"thread_id": base_thread}})
    # The owner is now terminal but its checkpoint still has next=("second",).
    assert await inspect_episode_checkpoint(
        graph, {"configurable": {"thread_id": base_thread}}, "terminal-owner-run"
    ) == ("second",)

    # A normal run compiles the same workflow without the interrupt boundary.
    runner = builder.compile(checkpointer=saver)
    scope = f"{base_thread}#episode::new-run"
    new_state = {
        "episode_run_id": "new-run",
        "customer_query": "new question",
        "session_id": base_thread,
        "user_id": None,
    }
    tokens = set_run_context("new-run", base_thread)
    try:
        result, resumed = await invoke_graph_with_resume(
            runner,
            new_state,
            {"configurable": {"thread_id": scope}},
            checkpoint_thread_id=scope,
        )
        assert not resumed
        assert result["response"] == "finished"
        assert result["episode_run_id"] == "new-run"
        # The foreign terminal checkpoint is preserved, not deleted/rewritten.
        snapshot = await saver.aget_tuple({"configurable": {"thread_id": base_thread}})
        assert snapshot is not None
        snapshot = snapshot.checkpoint
        saved = await graph.aget_state({"configurable": {"thread_id": base_thread}})
        assert saved.values["episode_run_id"] == "terminal-owner-run"
        assert tuple(saved.next) == ("second",)
    finally:
        reset_run_context(tokens)
