"""Deterministic side-effect runtime provider for the durable concurrency soak.

It exercises the real compiled-graph worker path with a real PostgreSQL
checkpointer and the real ``ToolRegistry`` side-effect ledger. Each run sleeps
for a configurable amount of work time, executes an idempotent side-effect tool,
then sleeps in a post-tool window so a worker kill can land after the external
write but before the node commits.

Injected with::

    AGENT_RUN_RUNTIME_PROVIDER=tests.integration.soak_runtime_provider:provide
"""

from __future__ import annotations

import asyncio
import os
from typing import Any, TypedDict

WORK_SECONDS = float(os.getenv("SOAK_WORK_SECONDS", "2"))
POST_TOOL_SECONDS = float(os.getenv("SOAK_POST_TOOL_SECONDS", "0.5"))
TOOL_NAME = "soak_increment"


def _redis_client():
    import redis

    return redis.Redis.from_url(
        os.getenv("REDIS_URL", "redis://localhost:6379"), decode_responses=True, socket_timeout=5
    )


class _State(TypedDict, total=False):
    episode_run_id: str | None
    session_id: str
    user_id: str | None
    customer_query: str
    response: str
    stage: str


def _build_registry():
    from tools.tool_registry import ToolRegistry

    registry = ToolRegistry()

    async def soak_increment(arguments: dict[str, Any]) -> dict[str, Any]:
        client = _redis_client()
        try:
            value = int(client.incr("soak:side_effects"))
        finally:
            client.close()
        return {"counter": value, "order": arguments.get("order")}

    registry.register(
        name=TOOL_NAME,
        description="Soak side-effect counter",
        parameters={
            "type": "object",
            "properties": {"order": {"type": "string"}},
            "required": ["order"],
        },
        handler=soak_increment,
        side_effect=True,
    )
    return registry


def _build_graph(thread_id: str, registry: Any, checkpointer: Any):
    from langgraph.graph import END, START, StateGraph

    async def work(state: _State) -> dict[str, Any]:
        run_id = str(state.get("episode_run_id") or thread_id)
        client = _redis_client()
        try:
            client.incr("soak:executions")
            client.hincrby("soak:exec-by-run", run_id, 1)
            client.hincrby("soak:exec-by-thread", thread_id, 1)
        finally:
            client.close()
        await asyncio.sleep(WORK_SECONDS)
        result = await registry.execute_raw(
            TOOL_NAME,
            {"order": thread_id},
            tool_call_id=f"{thread_id}:soak",
        )
        await asyncio.sleep(POST_TOOL_SECONDS)
        return {"response": str(result), "stage": "done"}

    return (
        StateGraph(_State)
        .add_node("work", work)
        .add_edge(START, "work")
        .add_edge("work", END)
        .compile(checkpointer=checkpointer)
    )


class _SoakRuntime:
    def __init__(self, registry: Any, checkpointer: Any):
        self._registry = registry
        self._checkpointer = checkpointer

    def graph_for_thread(self, thread_id: str):
        """Expose a graph for the executor's read-only episode pre-check.

        The pre-check must observe the *same* checkpointer-backed world so a
        queued run can wait for another run's unfinished episode on the thread.
        The graph is only used for ``aget_state`` here.
        """
        return _build_graph(thread_id, self._registry, self._checkpointer)

    async def run(
        self,
        *,
        thread_id: str,
        query: str,
        user_id: str | None = None,
        multimodal_content: list | None = None,
        resume_command: Any = None,
        checkpoint_thread_id: str | None = None,
    ) -> dict[str, Any]:
        from runtime.bootstrap import invoke_graph_with_resume
        from runtime.context import get_current_run_id

        scope = checkpoint_thread_id or thread_id
        graph = self.graph_for_thread(scope)
        config = {"configurable": {"thread_id": scope}}
        state: dict[str, Any] = {
            "episode_run_id": get_current_run_id(),
            "session_id": thread_id,
            "user_id": user_id,
            "customer_query": query,
            "response": "",
            "stage": "",
        }
        result, _resumed = await invoke_graph_with_resume(
            graph, state, config, checkpoint_thread_id=checkpoint_thread_id
        )
        return {"response": result.get("response", ""), "stage": result.get("stage", "")}


_runtime: _SoakRuntime | None = None


async def provide() -> _SoakRuntime:
    global _runtime
    if _runtime is not None:
        return _runtime

    from core.checkpointer import build_postgres_checkpointer

    db_url = os.getenv("LANGGRAPH_CHECKPOINT_DATABASE_URL", "").strip() or os.getenv(
        "DATABASE_URL", ""
    )
    if not db_url:
        raise RuntimeError("soak_runtime_provider requires PostgreSQL")
    rt = await build_postgres_checkpointer(db_url, min_size=1, max_size=3)
    if rt.backend != "postgres":
        raise RuntimeError(f"postgres checkpointer required, got {rt.backend}")
    _runtime = _SoakRuntime(_build_registry(), rt.checkpointer)
    return _runtime
