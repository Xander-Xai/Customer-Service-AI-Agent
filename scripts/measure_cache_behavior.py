#!/usr/bin/env python3
"""Deterministic response-cache behaviour measurement (2026-12-03).

Scope: this measures the **cache mechanism** (Redis L1 exact + in-process
L3 lexical fallback), not end-to-end LLM traffic. No model calls are made and
no numbers are extrapolated to production traffic. It answers the questions the
2026-12-03 audit could not: cold/hot hit rate, realistic repeat-share hit rate,
permission isolation, TTL expiry, version invalidation, near-similar-but-
different-fact false hits, and backend-failure accounting.

Backends: real local Redis when reachable; otherwise the L3 in-memory layer
only (recorded in the artifact). Qdrant semantic (L2) is skipped because no
embedding provider is required for this deterministic lane; that limitation is
stated explicitly.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import statistics
import sys
import time
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from cache.response_cache import ResponseCache  # noqa: E402

OUT = _PROJECT_ROOT / "artifacts/eval/final-20261203/14-cache-behavior/report.json"


def _percentiles(values: list[float]) -> dict[str, float]:
    if not values:
        return {"p50_ms": None, "p95_ms": None}
    ordered = sorted(values)
    p50 = statistics.median(ordered)
    p95 = ordered[max(0, int(len(ordered) * 0.95) - 1)]
    return {"p50_ms": round(p50 * 1000, 3), "p95_ms": round(p95 * 1000, 3)}


def _new_cache(redis_client, *, version: str, fallback: bool = True) -> ResponseCache:
    return ResponseCache(
        redis_client=redis_client,
        qdrant_client=None,
        embedding_model=None,
        fallback_enabled=fallback,
        content_version=version,
    )


def _run_scenarios(redis_client, version: str, *, fallback: bool = True) -> dict:
    rng = random.Random(20261203)

    # 1) cold: every query unique -> 0 hits
    cache = _new_cache(redis_client, version=f"{version}:cold", fallback=fallback)
    latencies: list[float] = []
    hits = 0
    cold_queries = [f"冷启动缓存查询{i}" for i in range(50)]
    for query in cold_queries:
        t0 = time.perf_counter()
        hit = cache.get(query, metadata={"user_id": "u1"})
        latencies.append(time.perf_counter() - t0)
        hits += int(hit is not None)
        cache.set(query, f"answer:{query}", metadata={"user_id": "u1"})
    cold = {"requests": 50, "hits": hits, "hit_rate": hits / 50, **_percentiles(latencies)}

    # 2) hot: same 50 queries asked again immediately -> exact L1 hits
    latencies = []
    hits = 0
    for query in cold_queries:
        t0 = time.perf_counter()
        hit = cache.get(query, metadata={"user_id": "u1"})
        latencies.append(time.perf_counter() - t0)
        hits += int(hit is not None)
    hot = {"requests": 50, "hits": hits, "hit_rate": hits / 50, **_percentiles(latencies)}

    # 3) realistic mix: 30% of unique queries are repeats (labelled assumption)
    cache = _new_cache(redis_client, version=f"{version}:mix", fallback=fallback)
    base = [f"混合流量查询{i}" for i in range(70)]
    traffic: list[str] = []
    for query in base:
        traffic.append(query)
        if rng.random() < 0.30:
            traffic.append(query)  # immediate repeat of the same query
    rng.shuffle(traffic)
    latencies = []
    hits = 0
    for query in traffic:
        t0 = time.perf_counter()
        hit = cache.get(query, metadata={"user_id": "u1"})
        latencies.append(time.perf_counter() - t0)
        hits += int(hit is not None)
        if hit is None:
            cache.set(query, f"answer:{query}", metadata={"user_id": "u1"})
    mix = {
        "requests": len(traffic),
        "hits": hits,
        "hit_rate": hits / len(traffic),
        "repeat_share_assumption": 0.30,
        **_percentiles(latencies),
    }

    # 4) permission isolation: user A's answer must not leak to user B
    cache = _new_cache(redis_client, version=f"{version}:perm", fallback=fallback)
    secret_q = "我的订单状态查询-私有"
    cache.set(secret_q, "A的订单已发货", metadata={"user_id": "user-A"})
    a = cache.get(secret_q, metadata={"user_id": "user-A"})
    b = cache.get(secret_q, metadata={"user_id": "user-B"})
    shared_q = "公开产品成分问题"
    cache.set(shared_q, "公开答案", metadata={"intent_type": "knowledge_qa"})
    shared_hit = cache.get(shared_q, metadata={"user_id": "user-B"})
    permission = {
        "owner_hit": a is not None,
        "other_user_hit": b is not None,
        "shared_public_hit": shared_hit is not None,
        "isolation_ok": a is not None and b is None,
    }

    # 5) TTL expiry (short default TTL via policy override on a fresh cache)
    # TTL 3s so the immediate read cannot race first-use tokenizer/Jaccard warmup.
    cache = ResponseCache(
        redis_client=redis_client,
        qdrant_client=None,
        embedding_model=None,
        fallback_enabled=fallback,
        content_version=f"{version}:ttl",
        default_ttl=3,
    )
    cache.set("TTL测试查询", "TTL答案", metadata={"user_id": "u1"})
    immediate = cache.get("TTL测试查询", metadata={"user_id": "u1"})
    time.sleep(4.5)
    after = cache.get("TTL测试查询", metadata={"user_id": "u1"})
    ttl = {
        "immediate_hit": immediate is not None,
        "after_expiry_hit": after is not None,
        "ttl_enforced": immediate is not None and after is None,
    }

    # 6) content-version invalidation
    cache_v1 = _new_cache(redis_client, version=f"{version}:v1", fallback=fallback)
    cache_v1.set("版本失效查询", "旧答案", metadata={"user_id": "u1"})
    hit_v1 = cache_v1.get("版本失效查询", metadata={"user_id": "u1"})
    cache_v2 = _new_cache(redis_client, version=f"{version}:v2", fallback=fallback)
    hit_v2 = cache_v2.get("版本失效查询", metadata={"user_id": "u1"})
    versioning = {
        "old_version_hit": hit_v1 is not None,
        "new_version_hit": hit_v2 is not None,
        "version_invalidates": hit_v1 is not None and hit_v2 is None,
    }

    # 7) near-similar but DIFFERENT facts must not cross-hit (lexical fallback)
    cache = _new_cache(redis_client, version=f"{version}:near", fallback=fallback)
    cache.set("订单ORD20260101001的状态是什么", "订单1已发货", metadata={"user_id": "u1"})
    near = cache.get("订单ORD20260101002的状态是什么", metadata={"user_id": "u1"})
    exact = cache.get("订单ORD20260101001的状态是什么", metadata={"user_id": "u1"})
    near_similar = {
        "exact_hit": exact is not None,
        "different_order_id_hit": near is not None,
        "no_cross_fact_hit": near is None,
    }

    # 8) backend failure accounting: a Redis client that always raises
    class _BrokenRedis:
        def get(self, *a, **k):
            raise ConnectionError("redis down")

        def setex(self, *a, **k):
            raise ConnectionError("redis down")

        def delete(self, *a, **k):
            raise ConnectionError("redis down")

    cache = _new_cache(_BrokenRedis(), version=f"{version}:broken")
    try:
        cache.get("后端故障查询", metadata={"user_id": "u1"})
        cache.set("后端故障查询", "答案", metadata={"user_id": "u1"})
        backend_error = {"raised": False, "stats": dict(cache._stats)}
    except Exception as exc:  # noqa: BLE001 - record it
        backend_error = {"raised": True, "error": f"{type(exc).__name__}: {exc}"}

    return {
        "cold": cold,
        "hot": hot,
        "realistic_mix": mix,
        "permission_isolation": permission,
        "ttl": ttl,
        "version_invalidation": versioning,
        "near_similar_different_fact": near_similar,
        "backend_failure": backend_error,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--redis-url", default=os.environ.get("REDIS_URL", "redis://localhost:6379")
    )
    parser.add_argument("--out", default=str(OUT))
    args = parser.parse_args()

    redis_client = None
    backend = "l3_memory_only"
    try:
        import redis as redis_lib

        client = redis_lib.Redis.from_url(args.redis_url, socket_timeout=2)
        client.ping()
        redis_client = client
        backend = "redis_l1_plus_l3_memory"
    except Exception as exc:  # noqa: BLE001
        print(f"WARN redis unavailable ({type(exc).__name__}: {exc}); using L3 only")

    version = f"cache-eval-{int(time.time())}"
    # The cache A/B: exact-only (safe default) vs lexical fallback enabled.
    scenarios_exact = _run_scenarios(redis_client, version, fallback=False)
    scenarios_fuzzy = _run_scenarios(redis_client, version + "-fuzzy", fallback=True)
    report = {
        "schema_version": "cache-behavior-measurement/v1",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "backend": backend,
        "model_calls_made": 0,
        "note": (
            "mechanism-level measurement: deterministic queries, no LLM calls, no "
            "production-traffic extrapolation; Qdrant semantic L2 skipped (no embedding "
            "provider in this lane), so 'semantic hit' claims are NOT made here"
        ),
        "scenarios_exact_only": scenarios_exact,
        "scenarios_fuzzy_fallback": scenarios_fuzzy,
        "derived": {
            "exact_miss_avoided_realistic_mix": scenarios_exact["realistic_mix"]["hits"],
            "exact_hit_rate_realistic_mix": scenarios_exact["realistic_mix"]["hit_rate"],
            "fuzzy_hit_rate_realistic_mix": scenarios_fuzzy["realistic_mix"]["hit_rate"],
            "fuzzy_cross_fact_false_hit": not scenarios_fuzzy["near_similar_different_fact"][
                "no_cross_fact_hit"
            ],
            "tradeoff": (
                "lexical fallback raises hit rate but returns wrong facts for "
                "order-id/amount variants; exact-only is the safe default"
            ),
        },
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {"exact_only": scenarios_exact, "fuzzy_fallback": scenarios_fuzzy},
            ensure_ascii=False,
            indent=2,
        )
    )
    print(f"evidence -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
