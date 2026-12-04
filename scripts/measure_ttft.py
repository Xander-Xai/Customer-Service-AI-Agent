"""Measure real TTFT on the SSE endpoint POST /api/chat/stream.

Starts the REAL FastAPI app (uvicorn subprocess, api.app_factory:app) on a free
port with the deterministic offline provider lane used by the unit/integration
tests: DEV_MODE + RuleBasedLLM (no external network, no API keys). The rule
LLM's stream method is scripted to emit deterministic incremental chunks so the
真实 StreamingResponse path (chat.py ManagedSSE -> _sse_stream_generator) is
exercised end to end over TCP.

Definition: TTFT = wall time from before-send to the FIRST SSE event with
type=="chunk" and non-empty content (first user-visible model text). The first
two metadata frames (status/progress) are recorded separately as first-event
latency and are NOT counted as TTFT. Heartbeat comments are ignored.

Usage:
    python3 scripts/measure_ttft.py [--requests 40] [--chunk-interval-ms 20]

Output:
    artifacts/eval/final-20261203/10-ttft/report.json
    (schema_version "ttft-measurement/v1"; or a status=="blocked" artifact if
    the app cannot start / no request succeeds — numbers are never fabricated)
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import statistics
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

import httpx

REPO_ROOT = Path(__file__).resolve().parent.parent


DEFAULT_OUTPUT = REPO_ROOT / "artifacts/eval/final-20261203/10-ttft/report.json"

# Rotate distinct queries so the response cache never serves a repeated prompt;
# each request exercises the full graph -> agent -> async_invoke_stream path.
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

# Offline deterministic lane (same as offline tests): DEV_MODE + no API key
# selects RuleBasedLLM; memory/sqlite backends; rate limit effectively off.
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

# Script the deterministic rule LLM to emit real incremental chunks so the
# app's genuine SSE StreamingResponse path carries streaming content.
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


def wait_ready(url: str, deadline_s: float = 150.0) -> bool:
    end = time.monotonic() + deadline_s
    while time.monotonic() < end:
        try:
            r = httpx.get(url, timeout=2.0)
            if r.status_code == 200:
                return True
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    return False


def parse_sse_request(client: httpx.Client, url: str, query: str) -> dict:
    """Send one POST /api/chat/stream and record timed SSE landmarks."""
    rec: dict = {
        "query": query,
        "http_status": None,
        "error": None,
        "response_headers_ms": None,
        "first_event_ms": None,
        "ttft_ms": None,
        "total_ms": None,
        "chunk_count": 0,
        "content_chars": 0,
        "event_seq_sample": [],
        "done": False,
    }
    t0 = time.perf_counter()
    try:
        with client.stream(
            "POST",
            url,
            json={"query": query},
            headers={"Content-Type": "application/json", "Accept": "text/event-stream"},
            timeout=httpx.Timeout(60.0, read=60.0),
        ) as resp:
            rec["http_status"] = resp.status_code
            rec["response_headers_ms"] = round((time.perf_counter() - t0) * 1000, 1)
            if resp.status_code != 200:
                rec["error"] = f"HTTP {resp.status_code}: {resp.read()[:200]!r}"
                return rec
            pending_data: list[str] = []
            for raw in resp.iter_lines():
                if raw.startswith(":"):  # SSE comment / heartbeat
                    continue
                if not raw:
                    if not pending_data:
                        continue
                    payload = "\n".join(pending_data)
                    pending_data = []
                    try:
                        event = json.loads(payload)
                    except json.JSONDecodeError:
                        continue
                    etype = event.get("type", "")
                    if len(rec["event_seq_sample"]) < 14:
                        sample_item = {"type": etype}
                        if etype == "chunk":
                            sample_item["len"] = len(event.get("content", ""))
                        rec["event_seq_sample"].append(sample_item)
                    ts = (time.perf_counter() - t0) * 1000
                    if rec["first_event_ms"] is None:
                        rec["first_event_ms"] = round(ts, 1)
                    if etype == "chunk":
                        content = event.get("content", "")
                        if content:
                            if rec["ttft_ms"] is None:
                                rec["ttft_ms"] = round(ts, 1)
                            rec["chunk_count"] += 1
                            rec["content_chars"] += len(content)
                            rec["total_ms"] = round(ts, 1)
                    elif etype == "done":
                        rec["done"] = True
                        rec["total_ms"] = round(ts, 1)
                        break
                    elif etype == "error":
                        rec["error"] = f"stream error event: {event.get('content', '')[:120]}"
                else:
                    pending_data.append(raw[6:] if raw.startswith("data: ") else raw)
    except (httpx.HTTPError, OSError, json.JSONDecodeError) as exc:
        rec["error"] = f"{type(exc).__name__}: {exc}"[:200]
    return rec


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    idx = max(0, min(len(ordered) - 1, int(round((p / 100.0) * len(ordered) + 0.5) - 1)))
    return round(ordered[idx], 1)


def summarize(records: list[dict]) -> dict:
    ok = [r for r in records if r["ttft_ms"] is not None]
    ttfts = [r["ttft_ms"] for r in ok]
    fe = [r["first_event_ms"] for r in records if r["first_event_ms"] is not None]
    tot = [r["total_ms"] for r in ok]
    chunk_counts = [r["chunk_count"] for r in ok]
    incremental = [c >= 3 for c in chunk_counts]
    return {
        "n_ok": len(ok),
        "ttft_ms": {
            "p50": percentile(ttfts, 50),
            "p95": percentile(ttfts, 95),
            "min": min(ttfts) if ttfts else None,
            "max": max(ttfts) if ttfts else None,
            "mean": round(statistics.mean(ttfts), 1) if ttfts else None,
        },
        "first_event_ms": {
            "p50": percentile(fe, 50),
            "p95": percentile(fe, 95),
        },
        "total_ms": {
            "p50": percentile(tot, 50),
            "p95": percentile(tot, 95),
        },
        "chunk_count_mean": round(statistics.mean(chunk_counts), 1) if chunk_counts else None,
        "incremental_request_share": (
            round(sum(incremental) / len(incremental), 3) if incremental else None
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--requests", type=int, default=40)
    parser.add_argument("--chunk-interval-ms", type=int, default=20)
    parser.add_argument("--chunk-piece", type=int, default=4)
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT))
    args = parser.parse_args()

    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    def write_report(report: dict) -> None:
        output_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    port = args.port or free_port()
    with tempfile.TemporaryDirectory(prefix="ttft-measure-") as tmp:
        db_path = os.path.join(tmp, "measure.db")
        runner_path = os.path.join(tmp, "runner.py")
        runner_path = Path(runner_path)
        runner_path.write_text(
            RUNNER_TEMPLATE.format(
                repo_root=str(REPO_ROOT),
                db_path=db_path,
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
            ready = wait_ready(f"http://127.0.0.1:{port}/api/health")
            if not ready and proc.poll() is not None:
                reason = f"uvicorn exited rc={proc.returncode} during startup; " f"see {log_path}"
                write_report(
                    {
                        "schema_version": "ttft-measurement/v1",
                        "status": "blocked",
                        "reason": reason,
                        "definition_note": "TTFT = first user-visible chunk event",
                        "environment_note": "local runtime lane, deterministic provider, NOT production SLO",
                        "sample_count": 0,
                    }
                )
                print(f"BLOCKED: {reason}")
                return 1
            if not ready:
                proc.terminate()
                reason = f"app did not become healthy within 150s; see {log_path}"
                write_report(
                    {
                        "schema_version": "ttft-measurement/v1",
                        "status": "blocked",
                        "reason": reason,
                        "definition_note": "TTFT = first user-visible chunk event",
                        "environment_note": "local runtime lane, deterministic provider, NOT production SLO",
                        "sample_count": 0,
                    }
                )
                print(f"BLOCKED: {reason}")
                return 1

            url = f"http://127.0.0.1:{port}/api/chat/stream"
            records: list[dict] = []
            failed = 0
            with httpx.Client() as client:
                run_started = time.monotonic()
                for i in range(args.requests):
                    query = QUERIES[i % len(QUERIES)]
                    rec = parse_sse_request(client, url, query)
                    rec["index"] = i
                    records.append(rec)
                    if rec["error"] or rec["ttft_ms"] is None:
                        failed += 1
                        print(f"  req {i}: FAILED {rec['error']}" f" (status={rec['http_status']})")
                    else:
                        print(
                            f"  req {i}: ttft={rec['ttft_ms']}ms"
                            f" chunks={rec['chunk_count']} total={rec['total_ms']}ms"
                        )
                wall_s = round(time.monotonic() - run_started, 1)

            ok_records = [r for r in records if r["ttft_ms"] is not None and r["done"]]
            if not ok_records:
                reason = (
                    "no request produced a user-visible chunk+done sequence; "
                    f"sample failure: {records[0].get('error') or records[0]!r}; "
                    f"see {log_path}"
                )
                write_report(
                    {
                        "schema_version": "ttft-measurement/v1",
                        "status": "blocked",
                        "reason": reason,
                        "definition_note": "TTFT = first user-visible chunk event",
                        "environment_note": "local runtime lane, deterministic provider, NOT production SLO",
                        "sample_count": 0,
                        "uvicorn_log_tail": _tail(log_path),
                    }
                )
                print(f"BLOCKED: {reason}")
                return 1

            summary = summarize(ok_records)
            chunks_mean = summary["chunk_count_mean"] or 0
            verdict = (
                "incremental"
                if chunks_mean >= 3 and (summary["incremental_request_share"] or 0) >= 0.9
                else "buffered"
            )
            sample = next((r for r in ok_records if r["chunk_count"] >= 3), ok_records[0])
            report = {
                "schema_version": "ttft-measurement/v1",
                "status": "ok",
                "definition_note": "TTFT = first user-visible chunk event",
                "environment_note": (
                    "local runtime lane, deterministic provider, NOT production SLO"
                ),
                "sample_count": len(ok_records),
                "started_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                "wall_s": wall_s,
                "requests": args.requests,
                "failed_requests": failed,
                "environment": {
                    "app": "api.app_factory:app (real FastAPI, uvicorn subprocess)",
                    "provider": "RuleBasedLLM (deterministic, offline; scripted "
                    f"async_invoke_stream: piece={args.chunk_piece} chars, "
                    f"interval={args.chunk_interval_ms}ms)",
                    "backends": {
                        "database": "sqlite (temp file, alembic migrations ran)",
                        "session_store": "memory",
                        "checkpoint": "memory",
                        "thread_lock": "memory",
                        "redis": "not required (cache degrades in-process)",
                        "qdrant": "in-process fallback / lexical channel",
                    },
                    "python": sys.version.split()[0],
                    "endpoint": "POST /api/chat/stream",
                    "transport": "real TCP via uvicorn (httpx client)",
                },
                "verdict": {
                    "streaming_mode": verdict,
                    "explanation": (
                        f"mean chunk events per request = {chunks_mean}; "
                        f"{summary['incremental_request_share']} of requests had "
                        ">=3 growing chunk events. Heartbeats ignored; metadata "
                        "status/progress frames recorded separately as first_event."
                    ),
                },
                "summary": summary,
                "sample_event_sequence": sample["event_seq_sample"],
                "samples": records,
            }
            write_report(report)
            s = summary["ttft_ms"]
            print(
                f"\nTTFT (first chunk): P50={s['p50']}ms P95={s['p95']}ms "
                f"(n={len(ok_records)})\n"
                f"first-event P50={summary['first_event_ms']['p50']}ms\n"
                f"total P50={summary['total_ms']['p50']}ms P95={summary['total_ms']['p95']}ms\n"
                f"streaming verdict: {verdict} (mean chunks/request={chunks_mean})\n"
                f"artifact: {output_path}"
            )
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


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        output = (
            sys.argv[sys.argv.index("--output") + 1]
            if "--output" in sys.argv
            else str(DEFAULT_OUTPUT)
        )
        Path(output).parent.mkdir(parents=True, exist_ok=True)
        Path(output).write_text(
            json.dumps(
                {
                    "schema_version": "ttft-measurement/v1",
                    "status": "blocked",
                    "reason": f"unhandled exception: {traceback.format_exc()[-1200:]}",
                    "definition_note": "TTFT = first user-visible chunk event",
                    "environment_note": "local runtime lane, deterministic provider, NOT production SLO",
                    "sample_count": 0,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        traceback.print_exc()
        sys.exit(1)
