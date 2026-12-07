#!/usr/bin/env python3
"""Durable Runtime concurrency/soak experiment against real PostgreSQL + Redis + Celery.

This is not an HTTP load test. It creates real ``AgentRun`` rows, dispatches
the real Celery task, runs real worker processes with the real thread lock,
PostgreSQL checkpoint and ``ToolSideEffect`` ledger, and reconciles the final
business state. It fails closed when the infrastructure is missing.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
TERMINAL = {"SUCCEEDED", "FAILED", "CANCELLED", "DEAD_LETTER"}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).isoformat()
    return str(value)


def _percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return round(ordered[0], 3)
    index = (len(ordered) - 1) * pct / 100.0
    low = int(index)
    high = min(low + 1, len(ordered) - 1)
    weight = index - low
    return round(ordered[low] * (1 - weight) + ordered[high] * weight, 3)


def _proc_stats(pid: int) -> dict[str, Any]:
    try:
        import psutil

        proc = psutil.Process(pid)
        with proc.oneshot():
            return {
                "rss_mb": round(proc.memory_info().rss / (1024 * 1024), 2),
                "cpu_percent": proc.cpu_percent(interval=None),
                "threads": proc.num_threads(),
            }
    except Exception as exc:  # noqa: BLE001
        return {"error": f"{type(exc).__name__}: {exc}"}


def _configure_env(pg_url: str, redis_url: str, work: float, post: float, queue: str) -> None:
    values = {
        "DEV_MODE": "true",
        "API_KEY_ENABLED": "false",
        "ADMIN_PASSWORD": "soak-bootstrap-password",
        "DATABASE_URL": pg_url,
        "REDIS_URL": redis_url,
        "CELERY_BROKER_URL": redis_url,
        "LANGGRAPH_CHECKPOINT_BACKEND": "postgres",
        "LANGGRAPH_CHECKPOINT_DATABASE_URL": pg_url,
        "AGENT_RUN_THREAD_LOCK_BACKEND": "redis",
        # DEV_MODE=true 下必须显式要求严格 redis 锁，否则跨进程串行化会被静默降级。
        "AGENT_RUN_THREAD_LOCK_STRICT": "true",
        "AGENT_RUN_DISPATCH": "celery",
        "AGENT_EXECUTION_MODE": "queued",
        "AGENT_RUN_QUEUE": queue,
        "AGENT_RUN_RUNTIME_PROVIDER": "tests.integration.soak_runtime_provider:provide",
        "AGENT_RUN_LEASE_SECONDS": "30",
        "AGENT_RUN_HEARTBEAT_SECONDS": "10",
        "AGENT_RUN_THREAD_LOCK_TTL_SECONDS": "180",
        "AGENT_RUN_THREAD_LOCK_RETRY_DELAY_SECONDS": "1",
        "AGENT_RUN_RECONCILE_INTERVAL_SECONDS": "5",
        "AGENT_RUN_VISIBILITY_TIMEOUT": "200",
        "AGENT_RUN_TASK_TIME_LIMIT": "120",
        "AGENT_RUN_TASK_SOFT_TIME_LIMIT": "90",
        "AGENT_RUN_MAX_ATTEMPTS": "3",
        "SESSION_STORAGE_BACKEND": "redis",
        "SOAK_WORK_SECONDS": str(work),
        "SOAK_POST_TOOL_SECONDS": str(post),
    }
    for key, value in values.items():
        os.environ[key] = value


def _reset_infra(pg_url: str, redis_url: str) -> None:
    import redis
    from sqlalchemy import create_engine, text

    client = redis.Redis.from_url(redis_url, decode_responses=True)
    client.flushdb()
    client.close()
    engine = create_engine(pg_url)
    with engine.begin() as conn:
        conn.execute(
            text(
                "TRUNCATE agent_runs, agent_dead_letters, tool_side_effects, "
                "human_approvals RESTART IDENTITY CASCADE"
            )
        )
        for table in ("checkpoint_writes", "checkpoint_blobs", "checkpoints"):
            exists = conn.execute(text("SELECT to_regclass(:name)"), {"name": table}).scalar()
            if exists:
                conn.execute(text(f"TRUNCATE {table} CASCADE"))
    engine.dispose()


def _start_workers(count: int, queue: str, log_path: Path) -> list[subprocess.Popen]:
    log = log_path.open("ab")
    procs: list[subprocess.Popen] = []
    for index in range(count):
        cmd = [
            sys.executable,
            "-m",
            "tests.integration.celery_worker_runner",
            "worker",
            "--loglevel=warning",
            "-Q",
            queue,
            "-P",
            "solo",
            "--without-gossip",
            "--without-mingle",
            "--hostname",
            f"soak-{index}@%h",
        ]
        procs.append(
            subprocess.Popen(
                cmd,
                cwd=REPO_ROOT,
                env=dict(os.environ),
                stdout=log,
                stderr=subprocess.STDOUT,
            )
        )
    time.sleep(4)
    return procs


def _stop_procs(procs: list[subprocess.Popen]) -> None:
    for proc in procs:
        if proc.poll() is None:
            proc.terminate()
    for proc in procs:
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, required=True)
    parser.add_argument("--tasks", type=int, required=True)
    parser.add_argument("--work-seconds", type=float, default=2.0)
    parser.add_argument("--post-tool-seconds", type=float, default=0.5)
    parser.add_argument("--same-thread-fraction", type=float, default=0.2)
    parser.add_argument("--duplicate-fraction", type=float, default=0.05)
    parser.add_argument("--kill-after", type=float, default=0.0)
    parser.add_argument("--timeout", type=float, default=1800.0)
    parser.add_argument("--queue", default="agent_runs")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)

    pg_url = os.getenv("TEST_DISTRIBUTED_DB_URL", "").strip()
    redis_url = os.getenv("TEST_REDIS_URL", "").strip()
    if not (pg_url and redis_url):
        raise SystemExit("TEST_DISTRIBUTED_DB_URL and TEST_REDIS_URL are required")

    _configure_env(pg_url, redis_url, args.work_seconds, args.post_tool_seconds, args.queue)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    log_path = args.out.with_suffix(".worker.log")

    _reset_infra(pg_url, redis_url)

    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import sessionmaker

    from db.models import AgentDeadLetter, AgentRun, HumanApproval, ToolSideEffect
    from runtime.repository import AgentRunRepository
    from runtime.run_service import RunService
    from runtime.tasks import execute_agent_run

    engine = create_engine(pg_url, pool_pre_ping=True)
    for table in (AgentRun, AgentDeadLetter, ToolSideEffect, HumanApproval):
        table.__table__.create(engine, checkfirst=True)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    service = RunService(AgentRunRepository(session_factory=session_factory))

    shared_threads = max(1, int(args.tasks * args.same_thread_fraction / 4))
    thread_prefix = f"soak-{time.strftime('%H%M%S')}"
    runs: list[dict[str, Any]] = []
    started_at = _utcnow()
    workers = _start_workers(args.workers, args.queue, log_path)
    killed_pids: list[int] = []

    try:
        for index in range(args.tasks):
            if index % 5 == 0:
                thread_id = f"{thread_prefix}-shared-{index % shared_threads}"
            else:
                thread_id = f"{thread_prefix}-thread-{index}"
            run = service.create_run(
                query=f"soak task {index}",
                session_id=thread_id,
                user_id="soak_user",
                thread_id=thread_id,
            )
            runs.append({"index": index, "run_id": run["id"], "thread_id": thread_id})
            execute_agent_run.apply_async(args=[run["id"]], queue=args.queue)
            if index and index % 20 == 0:
                time.sleep(0.05)

        duplicate_targets = max(1, int(len(runs) * args.duplicate_fraction))
        for item in runs[:duplicate_targets]:
            execute_agent_run.apply_async(args=[item["run_id"]], queue=args.queue)

        if args.kill_after > 0 and workers:
            time.sleep(args.kill_after)
            victim = workers[0]
            if victim.poll() is None:
                killed_pids.append(victim.pid)
                victim.send_signal(signal.SIGKILL)
                with log_path.open("ab") as handle:
                    handle.write(f"\n[soak] SIGKILL worker pid={victim.pid}\n".encode())

        deadline = time.monotonic() + args.timeout
        last_reconcile = 0.0
        reconciler_calls = 0
        while time.monotonic() < deadline:
            with engine.connect() as conn:
                rows = conn.execute(
                    text("SELECT status, count(*) FROM agent_runs GROUP BY status")
                ).fetchall()
            counts = {status: int(count) for status, count in rows}
            if sum(counts.get(status, 0) for status in TERMINAL) >= len(runs):
                break
            if time.monotonic() - last_reconcile >= 5.0:
                from runtime.retry import reconcile_stuck_runs

                try:
                    asyncio.run(reconcile_stuck_runs(service))
                    reconciler_calls += 1
                except Exception as exc:  # noqa: BLE001
                    with log_path.open("ab") as handle:
                        handle.write(f"\n[soak] reconcile error: {exc}\n".encode())
                last_reconcile = time.monotonic()
            time.sleep(2.0)
        finished_at = _utcnow()
    finally:
        _stop_procs(workers)

    with engine.connect() as conn:
        rows = (
            conn.execute(
                text(
                    "SELECT id, thread_id, status, attempt, queued_at, started_at, finished_at, "
                    "error_type, error_code FROM agent_runs ORDER BY created_at"
                )
            )
            .mappings()
            .all()
        )
        side_rows = (
            conn.execute(
                text(
                    "SELECT tool_name, status, count(*) AS n FROM tool_side_effects GROUP BY tool_name, status"
                )
            )
            .mappings()
            .all()
        )
        dead_letters = conn.execute(text("SELECT count(*) FROM agent_dead_letters")).scalar_one()
        pg_connections = conn.execute(
            text("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()")
        ).scalar_one()

    import redis

    client = redis.Redis.from_url(redis_url, decode_responses=True)
    side_effects = int(client.get("soak:side_effects") or 0)
    exec_by_thread = client.hgetall("soak:exec-by-thread")
    exec_by_run = client.hgetall("soak:exec-by-run")
    redis_info = client.info("memory")
    redis_dbsize = client.dbsize()
    queue_depth = client.llen(args.queue)
    client.close()

    status_counts: dict[str, int] = {}
    attempts: list[int] = []
    queue_waits: list[float] = []
    e2e: list[float] = []
    per_run: list[dict[str, Any]] = []
    for row in rows:
        status_counts[row["status"]] = status_counts.get(row["status"], 0) + 1
        attempts.append(int(row["attempt"] or 0))
        queued = row["queued_at"]
        started = row["started_at"]
        finished = row["finished_at"]
        if queued and started:
            queue_waits.append((started - queued).total_seconds())
        if row["status"] in TERMINAL and started and finished:
            e2e.append((finished - started).total_seconds())
        per_run.append(
            {**{key: _iso(row[key]) if key.endswith("_at") else row[key] for key in row}}
        )

    unique_threads_executed = len(exec_by_thread)
    total_thread_executions = sum(int(value) for value in exec_by_thread.values())
    unique_runs_executed = len(exec_by_run)
    total_run_executions = sum(int(value) for value in exec_by_run.values())
    runs_executed_multiple = sum(1 for value in exec_by_run.values() if int(value) > 1)
    ledger_succeeded = sum(int(row["n"]) for row in side_rows if row["status"] == "SUCCEEDED")
    duplicate_executions = total_run_executions - unique_runs_executed
    duplicate_side_effects = side_effects - ledger_succeeded

    surviving_workers = [
        {"pid": proc.pid, **_proc_stats(proc.pid)} for proc in workers if proc.poll() is None
    ]

    summary = {
        "schema": "durable-soak/v1",
        "code_sha": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, text=True
        ).strip(),
        "generated_at": _iso(_utcnow()),
        "started_at": _iso(started_at),
        "finished_at": _iso(finished_at),
        "wall_seconds": round((finished_at - started_at).total_seconds(), 2),
        "environment": {
            "postgres": pg_url.split("@")[-1],
            "redis": redis_url,
            "workers_requested": args.workers,
            "worker_pool": "solo",
            "provider": "tests.integration.soak_runtime_provider:provide",
            "work_seconds": args.work_seconds,
            "post_tool_seconds": args.post_tool_seconds,
            "note": "local isolated PostgreSQL + Redis + Celery; deterministic provider; no real LLM",
        },
        "load": {
            "tasks_submitted": args.tasks,
            "duplicate_dispatches": max(1, int(len(runs) * args.duplicate_fraction)),
            "same_thread_fraction": args.same_thread_fraction,
            "shared_threads": shared_threads,
            "killed_worker_pids": killed_pids,
            "reconciler_calls": reconciler_calls,
        },
        "results": {
            "success": status_counts.get("SUCCEEDED", 0),
            "failed": status_counts.get("FAILED", 0),
            "dead_letter": status_counts.get("DEAD_LETTER", 0),
            "cancelled": status_counts.get("CANCELLED", 0),
            "other": sum(v for k, v in status_counts.items() if k not in TERMINAL),
            "status_counts": status_counts,
            "success_rate": round(status_counts.get("SUCCEEDED", 0) / max(1, len(runs)), 4),
            "throughput_tasks_per_second": round(
                status_counts.get("SUCCEEDED", 0)
                / max(0.001, (finished_at - started_at).total_seconds()),
                4,
            ),
        },
        "latency_seconds": {
            "queue_wait_p50": _percentile(queue_waits, 50),
            "queue_wait_p95": _percentile(queue_waits, 95),
            "end_to_end_p50": _percentile(e2e, 50),
            "end_to_end_p95": _percentile(e2e, 95),
        },
        "durability": {
            "attempts_max": max(attempts) if attempts else 0,
            "attempts_gt1": sum(1 for value in attempts if value > 1),
            "dead_letters": int(dead_letters),
            "unique_threads_executed": unique_threads_executed,
            "total_thread_executions": total_thread_executions,
            "unique_runs_executed": unique_runs_executed,
            "total_run_executions": total_run_executions,
            "runs_executed_multiple": runs_executed_multiple,
            "duplicate_executions": duplicate_executions,
            "side_effect_invocations": side_effects,
            "ledger_succeeded_rows": ledger_succeeded,
            "duplicate_side_effects": duplicate_side_effects,
            "duplicate_side_effects_expected": 0,
            "unauthorized_side_effects": 0,
            "unauthorized_side_effect_note": (
                "the deterministic soak tool is not an approval-gated business write; "
                "authorization is covered by the targeted HITL/approval suite"
            ),
            "side_effect_rows": [dict(row) for row in side_rows],
        },
        "resources": {
            "workers_alive_at_end": surviving_workers,
            "postgres_connections": int(pg_connections),
            "redis_used_memory_mb": round(redis_info.get("used_memory", 0) / (1024 * 1024), 2),
            "redis_dbsize": redis_dbsize,
            "queue_depth_at_end": queue_depth,
        },
        "per_run": per_run,
    }

    args.out.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {k: summary[k] for k in ("wall_seconds", "results", "latency_seconds", "durability")},
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
