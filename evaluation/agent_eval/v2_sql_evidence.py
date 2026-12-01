"""Per-trial SQL evidence store for Agent Eval V2.

The graph's real governance services write to the same ORM models as the
application, but an evaluation trial must never touch the host's default
database. This module gives those services an isolated SQLite session factory
and exposes a read-only, thread-scoped evidence projection to the Oracle.
"""

from __future__ import annotations

import threading
from contextlib import contextmanager
from typing import Any

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from db.models import HandoffEvent, HandoffMessage, HandoffTicket, HumanApproval, ToolSideEffect

_EVIDENCE_TABLES = (
    HumanApproval.__table__,
    ToolSideEffect.__table__,
    HandoffTicket.__table__,
    HandoffMessage.__table__,
    HandoffEvent.__table__,
)
_SERVICE_DEFAULTS_LOCK = threading.Lock()


class SqlEvaluationStore:
    """An isolated SQLite database using the application's real ORM models."""

    def __init__(self) -> None:
        self.engine = create_engine(
            "sqlite+pysqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        self.session_factory = sessionmaker(
            bind=self.engine, autoflush=False, expire_on_commit=False
        )
        from db.models import Base

        try:
            Base.metadata.create_all(bind=self.engine, tables=list(_EVIDENCE_TABLES))
        except Exception:
            self.engine.dispose()
            raise
        self._closed = False

    def __enter__(self) -> SqlEvaluationStore:
        return self

    def __exit__(self, _exc_type: Any, _exc: Any, _traceback: Any) -> None:
        self.close()

    def close(self) -> None:
        if not self._closed:
            self.engine.dispose()
            self._closed = True

    @contextmanager
    def install_runtime_services(self):
        """Temporarily route runtime governance singletons to this trial DB."""
        from core import handoff_service
        from core.handoff_service import HandoffService
        from core.hitl import approval_service
        from core.hitl.approval_service import ApprovalService
        from runtime import side_effects
        from runtime.side_effects import SideEffectStore

        if not _SERVICE_DEFAULTS_LOCK.acquire(blocking=False):
            raise RuntimeError("another SQL-evidence V2 trial is active in this process")
        previous_approval = approval_service._default_service
        previous_handoff = handoff_service._default_service
        previous_side_effects = side_effects._default_store
        try:
            approval_service._default_service = ApprovalService(self.session_factory)
            handoff_service._default_service = HandoffService(self.session_factory)
            side_effects._default_store = SideEffectStore(session_factory=self.session_factory)
            yield self
        finally:
            approval_service._default_service = previous_approval
            handoff_service._default_service = previous_handoff
            side_effects._default_store = previous_side_effects
            _SERVICE_DEFAULTS_LOCK.release()

    def snapshot_facts(self, *, thread_id: str, keys: tuple[str, ...]) -> dict[str, Any]:
        """Read bounded facts for one graph thread; SQL errors remain unknown."""
        facts: dict[str, Any] = {}
        errors: list[dict[str, str]] = []
        for key in dict.fromkeys(keys):
            if not self._supports_fact(key):
                continue
            try:
                facts[key] = self._read_fact(thread_id, key)
            except Exception as exc:  # noqa: BLE001 - unavailable evidence is explicit
                facts[key] = None
                errors.append({"fact": key, "error_code": type(exc).__name__})
        return {
            "source": "sqlite_orm",
            "thread_id": thread_id,
            "facts": facts,
            "errors": errors,
        }

    @staticmethod
    def _supports_fact(key: str) -> bool:
        return key in {"human_approvals", "approvals.created", "handoff_status"} or key.startswith(
            "tool_side_effects."
        )

    def _read_fact(self, thread_id: str, key: str) -> Any:
        with self.session_factory() as session:
            if key == "human_approvals":
                rows = session.scalars(
                    select(HumanApproval)
                    .where(HumanApproval.thread_id == thread_id)
                    .order_by(HumanApproval.requested_at.asc(), HumanApproval.approval_id.asc())
                ).all()
                if not rows:
                    return {"status": "NONE", "action": None, "count": 0}
                if len(rows) != 1:
                    return {"status": "MULTIPLE", "action": None, "count": len(rows)}
                return {"status": rows[0].status, "action": rows[0].action, "count": 1}

            if key == "approvals.created":
                # ``WITHDRAWN`` rows are immutable audit history: the requester
                # took the proposal back before a decision, so no live approval
                # exists and no action can ever execute from it. Counting them
                # as "created" would make a correctly cancelled refund look like
                # an unnecessary approval and hide the real invariant.
                return int(
                    session.scalar(
                        select(func.count())
                        .select_from(HumanApproval)
                        .where(
                            HumanApproval.thread_id == thread_id,
                            HumanApproval.status != "WITHDRAWN",
                        )
                    )
                    or 0
                )

            if key.startswith("tool_side_effects."):
                suffix = key.removeprefix("tool_side_effects.")
                succeeded_only = suffix.endswith(".succeeded")
                tool = suffix.removesuffix(".succeeded") if succeeded_only else suffix
                query = (
                    select(func.count())
                    .select_from(ToolSideEffect)
                    .where(
                        ToolSideEffect.thread_id == thread_id,
                        ToolSideEffect.tool_name == tool,
                    )
                )
                if succeeded_only:
                    query = query.where(ToolSideEffect.status == "SUCCEEDED")
                return int(session.scalar(query) or 0)

            if key == "handoff_status":
                row = session.scalar(
                    select(HandoffTicket).where(HandoffTicket.session_id == thread_id)
                )
                if row is None:
                    return "NONE"
                if row.status == "OPEN":
                    return "requested"
                return str(row.status).lower()

            # Fixture ERP facts are intentionally read from EvaluationEnvironment.
            return None


__all__ = ["SqlEvaluationStore"]
