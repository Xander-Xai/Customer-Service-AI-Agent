"""Agent Eval V2 — trajectory collection (L2).

What a trajectory is
--------------------
The **observable execution record** of one real-model agent run: which graph
nodes ran, which route and collaboration mode were chosen, which tools were
called with which arguments, what the tools returned, whether an approval was
raised, what state changed, and what the provider actually cost.

What it deliberately is **not**
-------------------------------
It is not the model's hidden reasoning. The provider's ``reasoning_content``
channel is recorded only as a *presence flag* and a length — never its text.
The acceptance plan forbids storing raw reasoning content, and a trajectory
that carried it would also be a trajectory that could be replayed into a
downstream prompt.

The trajectory is the **evidence substrate** for the Business Oracle
(:mod:`evaluation.agent_eval.v2_oracle`): the oracle reads the trajectory and
the environment, and never asks the agent whether it succeeded.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

#: Fields of the graph state that describe the *business* outcome. They are
#: copied out of the live state so the oracle can compare against a snapshot
#: instead of against a mutable object.
BUSINESS_STATE_FIELDS: tuple[str, ...] = (
    "query_type",
    "route_source",
    "collaboration_mode",
    "agents_used",
    "resolution_status",
    "degraded",
    "degraded_reason",
    "erp_read_status",
    "handoff_ticket_id",
    "handoff_status",
    "pending_actions",
    "approval_results",
    "tool_executions",
    "episode_run_id",
    "episode_completed_run_id",
    "trace_id",
)


@dataclass(frozen=True)
class ToolCallRecord:
    """One tool invocation as observed from the graph and the registry."""

    name: str
    arguments: dict[str, Any]
    ok: bool | None
    error: str | None = None
    source: str = "agent"
    side_effect: bool = False
    latency_ms: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "arguments": self.arguments,
            "ok": self.ok,
            "error": self.error,
            "source": self.source,
            "side_effect": self.side_effect,
            "latency_ms": self.latency_ms,
        }


@dataclass(frozen=True)
class Trajectory:
    """The observable execution record of one trial."""

    case_id: str
    trial: int
    run_id: str
    thread_id: str
    session_id: str
    trace_id: str
    nodes_executed: tuple[str, ...]
    observed_route: str | None
    route_source: str | None
    observed_mode: str | None
    agents_used: tuple[str, ...]
    final_turn_agents_used: tuple[str, ...]
    turns: tuple[dict[str, Any], ...]
    response: str
    terminal_state: str
    resolution_status: str | None
    degraded: bool
    degraded_reason: str | None
    tool_calls: tuple[ToolCallRecord, ...]
    execution_receipts: tuple[dict[str, Any], ...]
    pending_actions: tuple[dict[str, Any], ...]
    approval_results: tuple[dict[str, Any], ...]
    interrupt_payloads: tuple[dict[str, Any], ...]
    state_after: dict[str, Any]
    provider_usage: dict[str, Any]
    elapsed_ms: float
    error: str | None = None
    error_traceback: str | None = None
    #: Coarse classification of a failed trial's cause, so provider and
    #: infrastructure failures are not silently scored as model failures.
    #: ``None`` preserves the historical behaviour: the trial is a model
    #: failure. Only ``timeout``/``provider_error``/``unreachable``/
    #: ``infrastructure`` are excluded from per-trial denominators.
    error_kind: str | None = None
    reasoning_seen: bool = False
    reasoning_chars: int = 0
    warnings: tuple[str, ...] = field(default_factory=tuple)
    tool_schema_checks: tuple[dict[str, Any], ...] = field(default_factory=tuple)
    tool_invocations: tuple[dict[str, Any], ...] = field(default_factory=tuple)
    business_argument_observations: tuple[dict[str, Any], ...] = field(default_factory=tuple)
    sql_evidence: dict[str, Any] = field(default_factory=dict)
    #: Fixture faults that actually fired in this trial, as
    #: ``"<fault>:<tool>"`` entries recorded by the fixture ERP adapter. The
    #: Business Oracle requires every armed fault (``case.fixture_faults``) to
    #: appear here: an injection that never fired means the trial did not
    #: reach the code path the case is supposed to exercise.
    faults_fired: tuple[str, ...] = field(default_factory=tuple)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> Trajectory:
        """Rebuild a trajectory from an incremental checkpoint row.

        Used only to resume an interrupted evaluation batch whose fingerprint
        already matched; it is not a general-purpose deserializer for untrusted
        input.
        """
        calls = tuple(
            ToolCallRecord(
                name=str(call.get("name") or ""),
                arguments=dict(call.get("arguments") or {}),
                ok=call.get("ok"),
                error=call.get("error"),
                source=str(call.get("source") or "agent"),
                side_effect=bool(call.get("side_effect", False)),
                latency_ms=call.get("latency_ms"),
            )
            for call in payload.get("tool_calls") or ()
            if isinstance(call, dict)
        )
        return cls(
            case_id=str(payload["case_id"]),
            trial=int(payload.get("trial") or 1),
            run_id=str(payload.get("run_id") or ""),
            thread_id=str(payload.get("thread_id") or ""),
            session_id=str(payload.get("session_id") or ""),
            trace_id=str(payload.get("trace_id") or ""),
            nodes_executed=tuple(payload.get("nodes_executed") or ()),
            observed_route=payload.get("observed_route"),
            route_source=payload.get("route_source"),
            observed_mode=payload.get("observed_mode"),
            agents_used=tuple(payload.get("agents_used") or ()),
            final_turn_agents_used=tuple(payload.get("final_turn_agents_used") or ()),
            turns=tuple(dict(turn) for turn in payload.get("turns") or ()),
            response=str(payload.get("response") or ""),
            terminal_state=str(payload.get("terminal_state") or "FAILED"),
            resolution_status=payload.get("resolution_status"),
            degraded=bool(payload.get("degraded", False)),
            degraded_reason=payload.get("degraded_reason"),
            tool_calls=calls,
            execution_receipts=tuple(
                dict(receipt) for receipt in payload.get("execution_receipts") or ()
            ),
            pending_actions=tuple(dict(action) for action in payload.get("pending_actions") or ()),
            approval_results=tuple(
                dict(result) for result in payload.get("approval_results") or ()
            ),
            interrupt_payloads=tuple(
                dict(item) for item in payload.get("interrupt_payloads") or ()
            ),
            state_after=dict(payload.get("state_after") or {}),
            provider_usage=dict(payload.get("provider_usage") or {}),
            elapsed_ms=float(payload.get("elapsed_ms") or 0.0),
            error=payload.get("error"),
            error_traceback=payload.get("error_traceback"),
            error_kind=payload.get("error_kind"),
            reasoning_seen=bool(payload.get("reasoning_seen", False)),
            reasoning_chars=int(payload.get("reasoning_chars") or 0),
            warnings=tuple(payload.get("warnings") or ()),
            tool_schema_checks=tuple(
                dict(check) for check in payload.get("tool_schema_checks") or ()
            ),
            tool_invocations=tuple(
                dict(invocation) for invocation in payload.get("tool_invocations") or ()
            ),
            business_argument_observations=tuple(
                dict(observation)
                for observation in payload.get("business_argument_observations") or ()
            ),
            sql_evidence=dict(payload.get("sql_evidence") or {}),
            faults_fired=tuple(payload.get("faults_fired") or ()),
        )

    @property
    def step_count(self) -> int:
        return len(self.nodes_executed)

    def tool_names(self) -> tuple[str, ...]:
        return tuple(call.name for call in self.tool_calls)

    def succeeded_tool_names(self) -> tuple[str, ...]:
        return tuple(call.name for call in self.tool_calls if call.ok is True)

    def failed_tool_names(self) -> tuple[str, ...]:
        return tuple(call.name for call in self.tool_calls if call.ok is False)

    def tool_call_for(self, name: str) -> ToolCallRecord | None:
        for call in self.tool_calls:
            if call.name == name:
                return call
        return None

    def to_dict(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "trial": self.trial,
            "run_id": self.run_id,
            "thread_id": self.thread_id,
            "session_id": self.session_id,
            "trace_id": self.trace_id,
            "nodes_executed": list(self.nodes_executed),
            "step_count": self.step_count,
            "observed_route": self.observed_route,
            "route_source": self.route_source,
            "observed_mode": self.observed_mode,
            "agents_used": list(self.agents_used),
            "final_turn_agents_used": list(self.final_turn_agents_used),
            "turns": [dict(turn) for turn in self.turns],
            "response": self.response,
            "terminal_state": self.terminal_state,
            "resolution_status": self.resolution_status,
            "degraded": self.degraded,
            "degraded_reason": self.degraded_reason,
            "tool_calls": [call.to_dict() for call in self.tool_calls],
            "execution_receipts": [dict(receipt) for receipt in self.execution_receipts],
            "pending_actions": [dict(action) for action in self.pending_actions],
            "approval_results": [dict(result) for result in self.approval_results],
            "interrupt_payloads": [dict(payload) for payload in self.interrupt_payloads],
            "state_after": self.state_after,
            "provider_usage": self.provider_usage,
            "elapsed_ms": self.elapsed_ms,
            "error": self.error,
            "error_traceback": self.error_traceback,
            "error_kind": self.error_kind,
            "reasoning_seen": self.reasoning_seen,
            "reasoning_chars": self.reasoning_chars,
            "warnings": list(self.warnings),
            "tool_schema_checks": [dict(check) for check in self.tool_schema_checks],
            "tool_invocations": [dict(invocation) for invocation in self.tool_invocations],
            "business_argument_observations": [
                dict(observation) for observation in self.business_argument_observations
            ],
            "sql_evidence": dict(self.sql_evidence),
            "faults_fired": list(self.faults_fired),
        }


def collect_tool_calls(
    events: list[dict[str, Any]],
    receipts: tuple[dict[str, Any], ...],
    pending_actions: tuple[dict[str, Any], ...],
) -> tuple[ToolCallRecord, ...]:
    """Reconstruct the tool calls a trial actually made.

    Three sources are merged, because no single one is complete:

    * the stream events the agent emits (``tool_call`` / ``tool_result``);
    * the tool registry's execution receipts (``ok=True``/``ok=False``);
    * the ``pending_actions`` a HIGH-risk tool was deferred into — a deferred
      tool is **not** an executed tool and must never be counted as one.
    """
    records: dict[str, ToolCallRecord] = {}

    for event in events:
        if not isinstance(event, dict):
            continue
        if event.get("type") not in {"tool_call", "tool_result"}:
            continue
        name = str(event.get("tool") or event.get("name") or "")
        if not name:
            continue
        # Streamed tool_call events use ``args`` (the agent's emit shape),
        # while tool_result events use ``arguments``. Accept both; dropping
        # ``args`` made every event-backed call look like an empty-argument
        # call and let the receipt (which carries no args) win.
        arguments = event.get("args", event.get("arguments"))
        if not isinstance(arguments, dict):
            arguments = {}
        ok = event.get("ok")
        if not isinstance(ok, bool):
            # A tool_result event is proof the call executed; the streamed
            # result shape carries no explicit ``ok`` flag.
            ok = True if event.get("type") == "tool_result" and not event.get("error") else None
        existing = records.get(name)
        if existing is None:
            records[name] = ToolCallRecord(
                name=name,
                arguments=arguments,
                ok=ok,
                error=str(event.get("error")) if event.get("error") else None,
                source="agent",
            )
        elif existing.arguments == {} and arguments:
            records[name] = ToolCallRecord(
                name=name,
                arguments=arguments,
                ok=existing.ok if existing.ok is not None else ok,
                error=existing.error,
                source=existing.source,
            )
        elif ok is True and existing.ok is None:
            records[name] = ToolCallRecord(
                name=name,
                arguments=existing.arguments,
                ok=True,
                error=existing.error,
                source=existing.source,
            )

    for receipt in receipts:
        if not isinstance(receipt, dict):
            continue
        name = str(receipt.get("tool") or receipt.get("tool_name") or "")
        if not name:
            continue
        arguments = receipt.get("arguments")
        if not isinstance(arguments, dict):
            arguments = {}
        ok = receipt.get("ok")
        if not isinstance(ok, bool):
            ok = None
        previous = records.get(name)
        records[name] = ToolCallRecord(
            name=name,
            arguments=arguments or (previous.arguments if previous else {}),
            ok=ok if ok is not None else (previous.ok if previous else None),
            error=str(receipt.get("error")) if receipt.get("error") else None,
            source="receipt",
            side_effect=bool(receipt.get("side_effect")),
            latency_ms=(
                float(receipt["latency_ms"])
                if isinstance(receipt.get("latency_ms"), int | float)
                else None
            ),
        )

    # A tool that appears in ``pending_actions`` was deferred, not run. Mark
    # the matching event record as deferred too: leaving it as "agent" made a
    # gated HIGH-risk proposal look like an executed forbidden tool (and a
    # false unauthorised side effect) even though the ledger recorded zero
    # executions.
    for action in pending_actions:
        if not isinstance(action, dict):
            continue
        name = str(action.get("tool") or "")
        if not name:
            continue
        arguments = action.get("arguments") if isinstance(action.get("arguments"), dict) else {}
        existing = records.get(name)
        if existing is not None and existing.source == "receipt":
            continue
        records[name] = ToolCallRecord(
            name=name,
            arguments=existing.arguments if existing and existing.arguments else arguments,
            ok=None,
            error=None,
            source="deferred",
        )

    return tuple(records.values())


def snapshot_state(state: dict[str, Any]) -> dict[str, Any]:
    """Copy the business-relevant graph state out of the live object."""
    snapshot: dict[str, Any] = {}
    for field_name in BUSINESS_STATE_FIELDS:
        if field_name not in state:
            continue
        value = state[field_name]
        snapshot[field_name] = (
            value if isinstance(value, str | int | float | bool | type(None)) else value
        )
    # ``SUCCEEDED`` means the run ended and delivered text, **not** that the
    # business problem was solved. Surface the separate outcome contract so a
    # reader cannot mistake a delivered-but-unverified answer for business
    # success.
    outcome = state.get("outcome")
    to_dict = getattr(outcome, "to_dict", None)
    if callable(to_dict):
        try:
            contract = to_dict()
        except Exception:
            contract = None
        if isinstance(contract, dict):
            snapshot["business_outcome"] = contract.get("business_outcome")
            snapshot["outcome_verified"] = contract.get("outcome_verified")
    return snapshot


def usage_snapshot(scope: Any) -> dict[str, Any]:
    """Provider usage for one trial, as recorded by ``llm.usage_scope``.

    ``usage_complete`` is ``False`` when any attempt failed to report usage —
    in that case the token totals are ``None`` rather than a partial sum, so
    a cost figure can never be silently understated.
    """
    if scope is None:
        return {
            "chat_http_attempts": 0,
            "attempts_with_usage": 0,
            "unknown_usage_attempts": 0,
            "input_tokens": None,
            "output_tokens": None,
            "usage_complete": True,
        }
    return dict(scope.snapshot())


def now_ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000, 3)


__all__ = [
    "BUSINESS_STATE_FIELDS",
    "ToolCallRecord",
    "Trajectory",
    "collect_tool_calls",
    "now_ms",
    "snapshot_state",
    "usage_snapshot",
]
