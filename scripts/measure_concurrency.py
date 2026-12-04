"""Measure concurrency on the SSE endpoint POST /api/chat/stream.

Starts the REAL FastAPI app (uvicorn subprocess, api.app_factory:app) with the
same deterministic offline provider lane as scripts/measure_ttft.py
(DEV_MODE + RuleBasedLLM, scripted incremental stream; no external network).

Runs the listed concurrency tiers sequentially. Each tier fires
``--requests-per-tier`` requests with at most ``concurrency`` in flight,
each fully consuming the SSE stream over real TCP.

Success = HTTP 200 AND a "done" SSE event received within the per-request
timeout. Records QPS, latency P50/P95/P99, success rate and timeout rate
per tier into artifacts/eval/final-20261203/11-concurrency/report.json.
Numbers are only written when measured; on failure a status=="blocked"
artifact with the exact reason is written instead.

Usage:
    python3 scripts/measure_concurrency.py [--tiers 1,5,10,20,30]
        [--requests-per-tier 100] [--max-wall-s 900]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

import httpx

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT = REPO_ROOT / "artifacts/eval/final-20261203/11-concurrency/report.json"

QUERIES = [
    "你们的精华液含有哪些主要成分？适合敏感肌使用吗？",
    "面霜和精华液的正确使用顺序是什么？",
    "玻尿酸面膜多久用一次？效果如何？",
    "你们的洁面乳怎么用最好？能搭配爽肤水吗？",
    "烟酰胺美白霜的主要功效和成分是什么？",
    "你们的面膜适合油性皮肤吗？价格多少钱？",
    "防晒霜的成分安全吗？敏感肌能不能用？",
    "精华液和乳液的搭配顺序是什么？",
    "补水面膜一周敷几次合适？",
    "护手霜的成分表里有没有过敏原？",
]

RUNNER_TEMPLATE = """
import asyncio
import os
import sys

sys.path.insert(0, {repo_root!r})

os.environ.setdefault("DEV_MODE", "true")
os.environ.setdefault("API_KEY_ENABLED", "false")
os.environ.setdefault("ADMIN_PASSWORD", "throwaway-bootstrap-password")
os.environ.setdefault("RATE_LIMIT_MAX", "1000000")
os.environ.setdefault("SESSION_STORAGE_BACKEND", "memory")
os.environ.setdefault("LANGGRAPH_CHECKPOINT_BACKEND", "memory")
os.environ.setdefault("DATABASE_URL", "sqlite:///{db_path}")
os.environ.setdefault("AGENT_RUN_THREAD_LOCK_BACKEND", "memory")
os.environ.pop("OPENAI_API_KEY", None)
os.environ.pop("EMBEDDING_API_KEY", None)

import llm.rule_based_llm as rbl

CHUNK_PIECE = {chunk_piece}
CHUNK_INTERVAL = {chunk_interval_ms} / 1000.0


async def scripted_stream(self, messages, timeout=None):
    resp = await self.async_invoke(messages, timeout=timeout)
    content = resp.content or "您好，这里是无结果的测试回复。"
    for i in range(0, len(content), CHUNK_PIECE):
        await asyncio.sleep(CHUNK_INTERVAL)
        yield content[i : i + CHUNK_PIECE]


rbl.RuleBasedLLM.async_invoke_stream = scripted_stream

import uvicorn

uvicorn.run("api.app_factory:app", host="127.0.0.1", port={port},
            log_level="warning", access_log=False)
"""


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_ready(port: int, deadline_s: float = 150.0) -> bool:
    end = time.monotonic() + deadline_s
    while time.monotonic() < end:
        try:
            r = httpx.get(f"http://127.0.0.1:{port}/api/health", timeout=2.0)
            if r.status_code == 200:
                return True
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    return False


def blocked_report(reason: str, extra: dict | None = None) -> dict:
    report = {
        "schema_version": "concurrency-measurement/v1",
        "status": "blocked",
        "reason": reason,
        "environment_note": ("local runtime lane, deterministic provider, NOT production SLO"),
        "tiers": [],
    }
    if extra:
        report.update(extra)
    return report


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    idx = max(0, min(len(ordered) - 1, int(round((p / 100.0) * len(ordered) + 0.5) - 1)))
    return round(ordered[idx], 1)


async def _consume_stream(
    client: httpx.AsyncClient, url: str, query: str, timeout_s: float, out: dict, t0: float
) -> None:
    async with client.stream(
        "POST",
        url,
        json={"query": query},
        headers={"Content-Type": "application/json", "Accept": "text/event-stream"},
        timeout=httpx.Timeout(timeout_s, read=timeout_s),
    ) as resp:
        if resp.status_code != 200:
            body = (await resp.aread())[:200]
            out["error"] = f"HTTP {resp.status_code}: {body!r}"
            out["latency_ms"] = round((time.perf_counter() - t0) * 1000, 1)
            return
        pending: list[str] = []
        async for raw in resp.aiter_lines():
            if raw.startswith(":"):
                continue
            if not raw:
                if not pending:
                    continue
                payload = "\n".join(pending)
                pending = []
                try:
                    event = json.loads(payload)
                except json.JSONDecodeError:
                    continue
                etype = event.get("type", "")
                ts = (time.perf_counter() - t0) * 1000
                if etype == "chunk" and event.get("content") and out["ttft_ms"] is None:
                    out["ttft_ms"] = round(ts, 1)
                elif etype == "done":
                    out["ok"] = True
                    out["latency_ms"] = round(ts, 1)
                    return
                elif etype == "error":
                    out["error"] = f"stream error: {event.get('content', '')[:120]}"
            else:
                pending.append(raw[6:] if raw.startswith("data: ") else raw)
        if not out["ok"] and out["error"] is None:
            out["error"] = "stream ended without done event"
            out["latency_ms"] = round((time.perf_counter() - t0) * 1000, 1)


async def one_request(client: httpx.AsyncClient, url: str, query: str, timeout_s: float) -> dict:
    t0 = time.perf_counter()
    out: dict = {
        "ok": False,
        "latency_ms": None,
        "error": None,
        "timed_out": False,
        "ttft_ms": None,
    }
    try:
        await asyncio.wait_for(
            _consume_stream(client, url, query, timeout_s, out, t0), timeout=timeout_s
        )
    except (asyncio.TimeoutError, TimeoutError):
        out["timed_out"] = True
        out["error"] = f"request exceeded {timeout_s}s"
        out["latency_ms"] = round((time.perf_counter() - t0) * 1000, 1)
    except (httpx.HTTPError, OSError, json.JSONDecodeError) as exc:
        out["error"] = f"{type(exc).__name__}: {exc}"[:200]
        out["latency_ms"] = round((time.perf_counter() - t0) * 1000, 1)
    return out


async def run_tier(port: int, concurrency: int, n_requests: int, timeout_s: float) -> dict:
    url = f"http://127.0.0.1:{port}/api/chat/stream"
    sem = asyncio.Semaphore(concurrency)
    results: list[dict] = []

    async def worker(i: int):
        query = QUERIES[i % len(QUERIES)]
        async with sem:
            results.append(await one_request(client, url, query, timeout_s))

    timeout_s = timeout_s
    async with httpx.AsyncClient(
        limits=httpx.Limits(max_connections=concurrency + 10, max_keepalive_connections=concurrency)
    ) as client:
        started = time.monotonic()
        await asyncio.gather(*(worker(i) for i in range(n_requests)))
        wall = time.monotonic() - started

    ok = [r for r in results if r["ok"]]
    lat = [r["latency_ms"] for r in results if r["latency_ms"] is not None]
    timeouts = sum(1 for r in results if r["timed_out"])
    tier_report = {
        "concurrency": concurrency,
        "requests": n_requests,
        "wall_s": round(wall, 2),
        "qps": round(n_requests / wall, 2) if wall > 0 else None,
        "success": len(ok),
        "success_rate": round(len(ok) / n_requests, 3),
        "timeouts": timeouts,
        "timeout_rate": round(timeouts / n_requests, 3),
        "latency_ms_p50": percentile(lat, 50),
        "latency_ms_p95": percentile(lat, 95),
        "latency_ms_p99": percentile(lat, 99),
        "ttft_ms_p50": percentile([r["ttft_ms"] for r in ok if r["ttft_ms"]], 50),
        "ttft_ms_p95": percentile([r["ttft_ms"] for r in ok if r["ttft_ms"]], 95),
        "errors": {},
    }
    for r in results:
        if r["error"]:
            key = r["error"][:80]
            tier_report["errors"][key] = tier_report["errors"].get(key, 0) + 1
    tier_report["errors"] = dict(list(tier_report["errors"].items())[:5])
    tier_report["sample_latencies_ms"] = sorted(
        r["latency_ms"] for r in results if r["latency_ms"] is not None
    )[:10]
    return tier_report


async def async_main(args: argparse.Namespace) -> int:
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    def write_report(report: dict) -> None:
        output_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    port = args.port or free_port()
    with tempfile.TemporaryDirectory(prefix="conc-measure-") as tmp:
        runner_path = Path(tmp) / "runner.py"
        runner_path.write_text(
            RUNNER_TEMPLATE.format(
                repo_root=str(REPO_ROOT),
                db_path=os.path.join(tmp, "measure.db"),
                chunk_interval_ms=args.chunk_interval_ms,
                chunk_piece=args.chunk_piece,
                port=port,
            ),
            encoding="utf-8",
        )
        log_path = output_path.parent / "uvicorn.log"
        with open(log_path, "w", encoding="utf-8") as log_file:
            proc = subprocess.Popen(
                [sys.executable, str(runner_path)],
                cwd=str(REPO_ROOT),
                stdout=log_file,
                stderr=subprocess.STDOUT,
            )
        try:
            if not wait_ready(port):
                if proc.poll() is not None:
                    reason = (
                        f"uvicorn exited rc={proc.returncode} during startup; " f"see {log_path}"
                    )
                else:
                    reason = f"app did not become healthy within 150s; see {log_path}"
                    proc.terminate()
                write_report(blocked_report(reason))
                print(f"BLOCKED: {reason}")
                return 1

            tiers = [int(t) for t in args.tiers.split(",")]
            tier_reports: list[dict] = []
            total_started = time.monotonic()
            skipped: list[int] = []
            for tier in tiers:
                elapsed = time.monotonic() - total_started
                if elapsed > args.max_wall_s and tier not in (1, 5):
                    skipped.append(tier)
                    print(f"tier {tier}: skipped (wall budget {args.max_wall_s}s exceeded)")
                    continue
                print(f"tier concurrency={tier}: {args.requests_per_tier} requests...")
                rep = await run_tier(port, tier, args.requests_per_tier, args.request_timeout_s)
                tier_reports.append(rep)
                print(
                    f"  -> QPS={rep['qps']} success={rep['success_rate']} "
                    f"p50={rep['latency_ms_p50']}ms p99={rep['latency_ms_p99']}ms "
                    f"timeout_rate={rep['timeout_rate']}"
                )

            measured_tiers = [t["concurrency"] for t in tier_reports]
            if not tier_reports or all(t["success_rate"] == 0 for t in tier_reports):
                reason = (
                    f"no tier completed any successful request "
                    f"(measured tiers={measured_tiers}); see {log_path}"
                )
                write_report(blocked_report(reason, {"uvicorn_log_tail": _tail(log_path)}))
                print(f"BLOCKED: {reason}")
                return 1

            report = {
                "schema_version": "concurrency-measurement/v1",
                "status": "ok",
                "environment_note": (
                    "local runtime lane, deterministic provider, NOT production SLO; "
                    "single uvicorn worker; dev backends: sqlite/memory; rate limit "
                    "effectively disabled via RATE_LIMIT_MAX=1000000; not comparable "
                    "to production multi-worker QPS"
                ),
                "definition_note": (
                    "QPS = completed requests / tier wall time; success = HTTP 200 "
                    "+ done SSE event; timeout = per-request budget exceeded"
                ),
                "started_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                "endpoint": "POST /api/chat/stream",
                "requests_per_tier": args.requests_per_tier,
                "request_timeout_s": args.request_timeout_s,
                "provider": (
                    "RuleBasedLLM deterministic offline provider with scripted "
                    f"incremental async_invoke_stream (piece={args.chunk_piece} "
                    f"chars, interval={args.chunk_interval_ms}ms)"
                ),
                "backends": {
                    "database": "sqlite (temp file, alembic migrations ran)",
                    "session_store": "memory",
                    "checkpoint": "memory",
                    "thread_lock": "memory",
                    "redis": "not required",
                    "qdrant": "in-process fallback / lexical channel",
                },
                "python": sys.version.split()[0],
                "tiers": tier_reports,
                "skipped_tiers": skipped,
                "total_wall_s": round(time.monotonic() - total_started, 1),
            }
            write_report(report)
            print(f"\nartifact: {output_path}")
            return 0
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    proc.kill()


def _tail(path: Path, lines: int = 30) -> str:
    try:
        content = path.read_text(encoding="utf-8", errors="replace")
        return "\n".join(content.splitlines()[-lines:])
    except OSError:
        return ""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tiers", default="1,5,10,20,30")
    parser.add_argument("--requests-per-tier", type=int, default=100)
    parser.add_argument("--request-timeout-s", type=float, default=60.0)
    parser.add_argument("--chunk-interval-ms", type=int, default=10)
    parser.add_argument("--chunk-piece", type=int, default=6)
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--max-wall-s", type=float, default=900.0)
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT))
    args = parser.parse_args()
    return asyncio.run(async_main(args))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        argv = sys.argv
        output = argv[argv.index("--output") + 1] if "--output" in argv else str(DEFAULT_OUTPUT)
        Path(output).parent.mkdir(parents=True, exist_ok=True)
        Path(output).write_text(
            json.dumps(
                {
                    "schema_version": "concurrency-measurement/v1",
                    "status": "blocked",
                    "reason": f"unhandled exception: {traceback.format_exc()[-1200:]}",
                    "environment_note": "local runtime lane, deterministic provider, NOT production SLO",
                    "tiers": [],
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        traceback.print_exc()
        sys.exit(1)
