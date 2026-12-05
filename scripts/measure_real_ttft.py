#!/usr/bin/env python3
"""Measure user-visible TTFT on the real SSE endpoint with the real MiniMax model.

TTFT is the wall time from sending POST /api/chat/stream to the first SSE event
with type == "chunk" and non-empty content. Status/progress frames and heartbeat
comments are excluded. The app runs in the real provider lane (MiniMax through
the project's OpenAI-compatible client), with fixture ERP and a local SQLite DB.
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
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT = REPO_ROOT / "artifacts/final-governance-20261205/recheck/real-ttft/report.json"

QUERIES = [
    "你们的玻尿酸保湿面膜适合敏感肌吗？",
    "订单ORD20260101001现在到哪了？",
    "精华液和面霜的正确使用顺序是什么？",
    "我想退订单ORD20260101002，金额620元。",
    "防晒霜的成分安全吗？需要卸妆吗？",
    "你们的洁面乳怎么用最好？能搭配爽肤水吗？",
    "面膜一周敷几次比较合适？",
    "烟酰胺美白精华的主要功效是什么？",
]

RUNNER_TEMPLATE = """
import os
import sys

sys.path.insert(0, {repo_root!r})

from pathlib import Path

minimax_key = ""
_env_file = Path({repo_root!r}) / "secrets" / "provider.env"
if _env_file.exists():
    for _line in _env_file.read_text(encoding="utf-8", errors="replace").splitlines():
        _line = _line.strip()
        if _line.startswith("export "):
            _line = _line[len("export ") :]
        if _line.startswith("MINIMAX_API_KEY="):
            minimax_key = _line.split("=", 1)[1].strip().strip('"').strip("'")
            break
if minimax_key:
    os.environ["OPENAI_API_KEY"] = minimax_key
os.environ["LLM_PROVIDER"] = "minimax"
os.environ["OPENAI_BASE_URL"] = "https://api.minimaxi.com/v1"
os.environ["OPENAI_MODEL"] = "MiniMax-M3.1-Flash"
os.environ["DEV_MODE"] = "true"
os.environ["API_KEY_ENABLED"] = "false"
os.environ["ADMIN_PASSWORD"] = "throwaway-bootstrap-password"
os.environ["RATE_LIMIT_MAX"] = "1000000"
os.environ["SESSION_STORAGE_BACKEND"] = "memory"
os.environ["LANGGRAPH_CHECKPOINT_BACKEND"] = "memory"
os.environ["DATABASE_URL"] = "sqlite:///{db_path}"
os.environ["AGENT_RUN_THREAD_LOCK_BACKEND"] = "memory"
os.environ["REDIS_URL"] = "redis://127.0.0.1:56379"
os.environ["QDRANT_HOST"] = "127.0.0.1"
os.environ["QDRANT_PORT"] = "6344"

import uvicorn

uvicorn.run("api.app_factory:app", host="127.0.0.1", port={port},
            log_level="warning", access_log=False)
"""


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_ready(url: str, deadline_s: float = 260.0) -> bool:
    end = time.monotonic() + deadline_s
    while time.monotonic() < end:
        try:
            response = httpx.get(url, timeout=2.0)
            if response.status_code == 200:
                return True
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    return False


def parse_sse_request(client: httpx.Client, url: str, query: str) -> dict:
    record: dict = {
        "query": query,
        "http_status": None,
        "error": None,
        "first_event_ms": None,
        "ttft_ms": None,
        "total_ms": None,
        "chunk_count": 0,
        "content_chars": 0,
        "done": False,
    }
    started = time.perf_counter()
    try:
        with client.stream(
            "POST",
            url,
            json={"query": query},
            headers={"Content-Type": "application/json", "Accept": "text/event-stream"},
            timeout=httpx.Timeout(120.0, read=120.0),
        ) as response:
            record["http_status"] = response.status_code
            if response.status_code != 200:
                record["error"] = f"HTTP {response.status_code}: {response.read()[:200]!r}"
                return record
            pending: list[str] = []
            for raw in response.iter_lines():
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
                    ts = (time.perf_counter() - started) * 1000
                    if record["first_event_ms"] is None:
                        record["first_event_ms"] = round(ts, 1)
                    if event.get("type") == "chunk":
                        content = event.get("content", "")
                        if content:
                            if record["ttft_ms"] is None:
                                record["ttft_ms"] = round(ts, 1)
                            record["chunk_count"] += 1
                            record["content_chars"] += len(content)
                            record["total_ms"] = round(ts, 1)
                    elif event.get("type") == "done":
                        record["done"] = True
                        record["total_ms"] = round(ts, 1)
                        break
                    elif event.get("type") == "error":
                        record["error"] = f"stream error: {event.get('content', '')[:120]}"
                else:
                    pending.append(raw[6:] if raw.startswith("data: ") else raw)
    except (httpx.HTTPError, OSError, json.JSONDecodeError) as exc:
        record["error"] = f"{type(exc).__name__}: {exc}"[:200]
    return record


def percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = (len(ordered) - 1) * pct / 100.0
    low = int(index)
    high = min(low + 1, len(ordered) - 1)
    weight = index - low
    return round(ordered[low] * (1 - weight) + ordered[high] * weight, 1)


def summarize(records: list[dict], concurrency: int) -> dict:
    ok = [record for record in records if record["ttft_ms"] is not None]
    ttfts = [record["ttft_ms"] for record in ok]
    totals = [record["total_ms"] for record in ok if record["total_ms"] is not None]
    return {
        "concurrency": concurrency,
        "requests": len(records),
        "success": len(ok),
        "failure": len(records) - len(ok),
        "success_rate": round(len(ok) / max(1, len(records)), 4),
        "ttft_ms": {
            "p50": percentile(ttfts, 50),
            "p95": percentile(ttfts, 95),
            "min": min(ttfts) if ttfts else None,
            "max": max(ttfts) if ttfts else None,
            "mean": round(statistics.mean(ttfts), 1) if ttfts else None,
        },
        "end_to_end_ms": {
            "p50": percentile(totals, 50),
            "p95": percentile(totals, 95),
        },
        "first_event_ms_p50": percentile(
            [
                record["first_event_ms"]
                for record in records
                if record["first_event_ms"] is not None
            ],
            50,
        ),
        "errors": [record["error"] for record in records if record["error"]][:20],
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--requests", type=int, default=8)
    parser.add_argument("--concurrency", type=int, default=1)
    parser.add_argument(
        "--concurrency-list",
        default="",
        help="comma-separated levels, e.g. 1,2,4,8; overrides --concurrency",
    )
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT))
    args = parser.parse_args()

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    port = free_port()
    with tempfile.TemporaryDirectory(prefix="real-ttft-") as tmp:
        db_path = os.path.join(tmp, "real-ttft.db")
        runner_path = Path(tmp) / "runner.py"
        runner_path.write_text(
            RUNNER_TEMPLATE.format(repo_root=str(REPO_ROOT), db_path=db_path, port=port),
            encoding="utf-8",
        )
        log_path = output.parent / "uvicorn.log"
        with log_path.open("w", encoding="utf-8") as log_file:
            proc = subprocess.Popen(
                [sys.executable, str(runner_path)],
                cwd=str(REPO_ROOT),
                stdout=log_file,
                stderr=subprocess.STDOUT,
            )
        try:
            if not wait_ready(f"http://127.0.0.1:{port}/api/health"):
                report = {
                    "schema_version": "real-ttft/v1",
                    "status": "blocked",
                    "reason": f"app not healthy; see {log_path}",
                    "definition": "first SSE chunk with non-empty content",
                }
                output.write_text(
                    json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
                )
                print(json.dumps(report, ensure_ascii=False, indent=2))
                return 1

            levels = (
                [int(item) for item in args.concurrency_list.split(",") if item.strip()]
                if args.concurrency_list
                else [args.concurrency]
            )
            url = f"http://127.0.0.1:{port}/api/chat/stream"
            run_token = str(int(time.time()))
            level_summaries: list[dict] = []
            with httpx.Client() as client:
                for level in levels:
                    records: list[dict] = []
                    started = time.monotonic()
                    with ThreadPoolExecutor(max_workers=level) as pool:
                        futures = [
                            pool.submit(
                                parse_sse_request,
                                client,
                                url,
                                QUERIES[index % len(QUERIES)] + f"（{run_token}-{level}-{index}）",
                            )
                            for index in range(args.requests)
                        ]
                        for future in futures:
                            records.append(future.result())
                    wall = time.monotonic() - started
                    summary = summarize(records, level)
                    summary["wall_seconds"] = round(wall, 2)
                    summary["successful_throughput_per_second"] = round(
                        summary["success"] / max(0.001, wall), 4
                    )
                    summary["records"] = records
                    level_summaries.append(summary)
            report = {
                "schema_version": "real-ttft/v1",
                "status": "MEASURED",
                "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "model": "MiniMax-M3.1-Flash",
                "environment": "REAL_API_SYNTHETIC_ENV / local app + fixture ERP",
                "definition": "TTFT = first SSE chunk with non-empty content; status frames excluded",
                "levels": level_summaries,
            }
            output.write_text(
                json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            print(
                json.dumps(
                    {
                        "levels": [
                            {
                                key: item[key]
                                for key in (
                                    "concurrency",
                                    "requests",
                                    "success",
                                    "failure",
                                    "ttft_ms",
                                    "end_to_end_ms",
                                    "wall_seconds",
                                    "successful_throughput_per_second",
                                )
                            }
                            for item in level_summaries
                        ]
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 0
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                proc.kill()


if __name__ == "__main__":
    raise SystemExit(main())
