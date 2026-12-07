#!/usr/bin/env python3
"""Measure *cold-cache* app TTFT / success QPS and an exact-cache cold/hot pair.

Why this exists
---------------
The earlier ``real-ttft`` app probe reused the same eight product queries across
levels. The product answers came back as a 20-char pseudo-stream (17 chunks at
30 ms) with a ~40 ms first chunk, i.e. the response cache answered them, not the
model. That is *not* a model TTFT. This script makes the cache state explicit:

* cold request  -> ``done.cached == false`` and the first ``chunk`` is model text.
* hot request   -> ``done.cached == true`` and the first ``chunk`` is the cache
  pseudo-stream.

It runs a real local app against a real provider (SiliconFlow / Qwen3-8B by
default, because the MiniMax key was out of balance at measurement time). The
fixture ERP is synthetic. This is a local measurement, never a production SLO.

Definition of TTFT: wall time from sending ``POST /api/chat/stream`` to the
first SSE event with ``type == "chunk"`` and non-empty ``content``. ``status``,
``progress`` and ``thinking`` frames are excluded by design.

Usage
-----
    python3 scripts/measure_app_cache_ttft.py --cold-levels 1,2,4 --requests 4 \
        --output artifacts/.../app-cache-ttft/report.json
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
import threading
import time
from pathlib import Path

import httpx

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT = (
    REPO_ROOT
    / "artifacts"
    / "final-governance-20261205"
    / "recheck"
    / "app-cache-ttft"
    / "report.json"
)

# Product / knowledge questions are answered in one model turn with no tool
# call, so the cold phase measures the model stream rather than an ERP lookup.
QUERIES = [
    "玻尿酸保湿面膜适合敏感肌吗？",
    "精华液和面霜的正确使用顺序是什么？",
    "防晒霜的成分安全吗？需要卸妆吗？",
    "洁面乳怎么用最好？能搭配爽肤水吗？",
    "面膜一周敷几次比较合适？",
    "烟酰胺美白精华的主要功效是什么？",
    "冬季干性皮肤应该怎么搭配水乳？",
    "敏感肌换季泛红的护理重点是什么？",
    "眼霜应该在护肤的哪一步使用？",
    "卸妆油和卸妆水有什么区别？",
    "油性皮肤夏天怎么控油补水？",
    "唇部起皮应该怎么护理？",
    "精华可以叠加使用吗？顺序怎么排？",
    "身体乳和面霜可以混用吗？",
    "头皮出油严重应该怎么洗护？",
    "晒后修复应该先做什么？",
]

RUNNER_TEMPLATE = """
import os
import sys

sys.path.insert(0, {repo_root!r})

from pathlib import Path

key = ""
_env_file = Path({repo_root!r}) / "secrets" / "provider.env"
if _env_file.exists():
    for _line in _env_file.read_text(encoding="utf-8", errors="replace").splitlines():
        _line = _line.strip()
        if _line.startswith("export "):
            _line = _line[len("export ") :]
        if _line.startswith({key_name!r} + "="):
            key = _line.split("=", 1)[1].strip().strip('"').strip("'")
            break
if key:
    os.environ["OPENAI_API_KEY"] = key
os.environ["LLM_PROVIDER"] = {provider!r}
os.environ["OPENAI_BASE_URL"] = {base_url!r}
os.environ["OPENAI_MODEL"] = {model!r}
os.environ["LLM_HTTPX_TRUST_ENV"] = "true"
os.environ["DEV_MODE"] = "true"
os.environ["API_KEY_ENABLED"] = "false"
os.environ["ADMIN_PASSWORD"] = "throwaway-bootstrap-password"
os.environ["RATE_LIMIT_MAX"] = "1000000"
os.environ["SESSION_STORAGE_BACKEND"] = "memory"
os.environ["LANGGRAPH_CHECKPOINT_BACKEND"] = "memory"
os.environ["DATABASE_URL"] = "sqlite:///{db_path}"
os.environ["AGENT_RUN_THREAD_LOCK_BACKEND"] = "memory"
os.environ["REDIS_URL"] = {redis_url!r}
os.environ["CACHE_FALLBACK_ENABLED"] = "false"
os.environ["CACHE_QDRANT_COLLECTION"] = {cache_collection!r}
os.environ["QDRANT_HOST"] = {qdrant_host!r}
os.environ["QDRANT_PORT"] = {qdrant_port!r}

import uvicorn

uvicorn.run("api.app_factory:app", host="127.0.0.1", port={port},
            log_level="warning", access_log=False)
"""


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_ready(url: str, deadline_s: float = 300.0) -> bool:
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
        "cached": None,
        "agents_used": [],
        "done_elapsed_s": None,
    }
    started = time.perf_counter()
    try:
        with client.stream(
            "POST",
            url,
            json={"query": query},
            headers={"Content-Type": "application/json", "Accept": "text/event-stream"},
            timeout=httpx.Timeout(180.0, read=180.0),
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
                    event_type = event.get("type")
                    if event_type == "chunk":
                        content = event.get("content", "")
                        if content:
                            if record["ttft_ms"] is None:
                                record["ttft_ms"] = round(ts, 1)
                            record["chunk_count"] += 1
                            record["content_chars"] += len(content)
                            record["total_ms"] = round(ts, 1)
                    elif event_type == "done":
                        record["cached"] = bool(event.get("cached"))
                        record["agents_used"] = event.get("agents_used") or []
                        record["done_elapsed_s"] = event.get("elapsed")
                        record["total_ms"] = round(ts, 1)
                        break
                    elif event_type == "error":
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
    if len(ordered) == 1:
        return round(ordered[0], 1)
    index = (len(ordered) - 1) * pct / 100.0
    low = int(index)
    high = min(low + 1, len(ordered) - 1)
    weight = index - low
    return round(ordered[low] * (1 - weight) + ordered[high] * weight, 1)


def summarize(records: list[dict], concurrency: int, phase: str) -> dict:
    ok = [r for r in records if r["ttft_ms"] is not None]
    ttfts = [r["ttft_ms"] for r in ok]
    totals = [r["total_ms"] for r in ok if r["total_ms"] is not None]
    cached = [r for r in records if r.get("cached") is True]
    return {
        "phase": phase,
        "concurrency": concurrency,
        "requests": len(records),
        "success": len(ok),
        "failure": len(records) - len(ok),
        "success_rate": round(len(ok) / max(1, len(records)), 4),
        "cached_requests": len(cached),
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
            [r["first_event_ms"] for r in records if r["first_event_ms"] is not None], 50
        ),
        "errors": [r["error"] for r in records if r["error"]][:20],
        "records": records,
    }


def _run_level(
    client: httpx.Client, url: str, queries: list[str], concurrency: int
) -> tuple[list[dict], float]:
    records: list[dict] = []
    lock = threading.Lock()

    def _one(query: str) -> None:
        result = parse_sse_request(client, url, query)
        with lock:
            records.append(result)

    started = time.monotonic()
    threads = [threading.Thread(target=_one, args=(q,)) for q in queries]
    active: list[threading.Thread] = []
    for thread in threads:
        thread.start()
        active.append(thread)
        if len(active) >= concurrency:
            for done_thread in active:
                done_thread.join()
            active = []
    for done_thread in active:
        done_thread.join()
    return records, time.monotonic() - started


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--requests", type=int, default=4, help="requests per cold level")
    parser.add_argument("--cold-levels", default="1,2,4")
    parser.add_argument("--hot-concurrency", type=int, default=1)
    parser.add_argument("--provider", default="siliconflow")
    parser.add_argument("--model", default="Qwen/Qwen3-8B")
    parser.add_argument("--base-url", default="https://api.siliconflow.cn/v1")
    parser.add_argument("--key-name", default="SILICONFLOW_API_KEY")
    parser.add_argument("--redis-url", default="redis://127.0.0.1:56379/8")
    parser.add_argument(
        "--qdrant-port",
        default=6399,
        type=int,
        help="unreachable by default so the exact L1 cache is isolated from the L2 semantic cache",
    )
    parser.add_argument("--qdrant-host", default="127.0.0.1")
    parser.add_argument("--cache-collection", default="")
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT))
    args = parser.parse_args()

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    if not args.cache_collection:
        args.cache_collection = f"response_cache_appttft_{int(time.time())}"

    # Start from a clean cache DB so the cold phase is genuinely cold.
    try:
        import redis

        parsed = httpx.URL(args.redis_url)
        db = int((parsed.path or "/0").strip("/") or 0)
        client = redis.Redis(host=parsed.host, port=parsed.port or 6379, db=db, socket_timeout=3)
        client.flushdb()
        client.close()
    except Exception as exc:  # noqa: BLE001
        print(f"WARN could not flush cache db: {type(exc).__name__}: {exc}", file=sys.stderr)

    port = free_port()
    with tempfile.TemporaryDirectory(prefix="app-cache-ttft-") as tmp:
        db_path = os.path.join(tmp, "app-cache-ttft.db")
        runner_path = Path(tmp) / "runner.py"
        runner_path.write_text(
            RUNNER_TEMPLATE.format(
                repo_root=str(REPO_ROOT),
                key_name=args.key_name,
                provider=args.provider,
                base_url=args.base_url,
                model=args.model,
                db_path=db_path,
                redis_url=args.redis_url,
                qdrant_host=args.qdrant_host,
                qdrant_port=str(args.qdrant_port),
                cache_collection=args.cache_collection,
                port=port,
            ),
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
                    "schema_version": "app-cache-ttft/v1",
                    "status": "blocked",
                    "reason": f"app not healthy; see {log_path}",
                }
                output.write_text(
                    json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
                )
                print(json.dumps(report, ensure_ascii=False, indent=2))
                return 1

            url = f"http://127.0.0.1:{port}/api/chat/stream"
            run_token = str(int(time.time()))
            levels = [int(item) for item in args.cold_levels.split(",") if item.strip()]
            cold_summaries: list[dict] = []
            hot_queries: list[str] = []
            with httpx.Client() as client:
                # Cold: every level uses distinct query strings, so the exact
                # cache cannot answer any of them. Verify `cached=false`.
                for level_index, level in enumerate(levels):
                    queries = [
                        QUERIES[(level_index * args.requests + i) % len(QUERIES)]
                        + f"（cold-{run_token}-{level}-{i}）"
                        for i in range(args.requests)
                    ]
                    if level_index == 0:
                        hot_queries = queries
                    records, wall = _run_level(client, url, queries, level)
                    summary = summarize(records, level, "cold")
                    summary["wall_seconds"] = round(wall, 2)
                    summary["successful_throughput_per_second"] = round(
                        summary["success"] / max(0.001, wall), 4
                    )
                    cold_summaries.append(summary)

                # Hot: replay the first level's exact query strings; these must
                # be served by the exact cache (`cached=true`, no model call).
                hot_records, hot_wall = _run_level(client, url, hot_queries, args.hot_concurrency)
                hot_summary = summarize(hot_records, args.hot_concurrency, "hot")
                hot_summary["wall_seconds"] = round(hot_wall, 2)
                hot_summary["successful_throughput_per_second"] = round(
                    hot_summary["success"] / max(0.001, hot_wall), 4
                )

            report = {
                "schema_version": "app-cache-ttft/v1",
                "status": "MEASURED",
                "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "provider": args.provider,
                "model": args.model,
                "base_url": args.base_url,
                "environment": "REAL_API_SYNTHETIC_ENV / local app + fixture ERP",
                "definition": "TTFT = first SSE chunk with non-empty content; status/progress/thinking excluded",
                "cache": {
                    "redis_url": args.redis_url,
                    "fallback_enabled": False,
                    "note": "cold requests must have cached=false; hot requests must have cached=true",
                },
                "cold_levels": cold_summaries,
                "hot": hot_summary,
            }
            output.write_text(
                json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            printable = {
                "cold": [
                    {
                        key: item[key]
                        for key in (
                            "concurrency",
                            "requests",
                            "success",
                            "cached_requests",
                            "ttft_ms",
                            "end_to_end_ms",
                            "wall_seconds",
                            "successful_throughput_per_second",
                        )
                    }
                    for item in cold_summaries
                ],
                "hot": {
                    key: hot_summary[key]
                    for key in (
                        "concurrency",
                        "requests",
                        "success",
                        "cached_requests",
                        "ttft_ms",
                        "end_to_end_ms",
                        "wall_seconds",
                        "successful_throughput_per_second",
                    )
                },
            }
            print(json.dumps(printable, ensure_ascii=False, indent=2))
            return 0
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                proc.kill()


if __name__ == "__main__":
    raise SystemExit(main())
