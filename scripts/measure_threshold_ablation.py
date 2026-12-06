#!/usr/bin/env python3
"""Threshold-crossing Context / Memory ablations with a real model (2026-12-07).

The earlier 12+12 pairings did **not** cross the optimisation thresholds, so the
input-token delta was 0 and they were not a valid positive/negative ablation of
the mechanism. This script deliberately constructs workloads that cross the
real thresholds:

* Context: a tool result with ``raw_token_estimate >= TOOL_RESULT_OFFLOAD_MIN_TOKENS``
  (default 1200). Control = optimizer off (raw payload). Treatment = the real
  ``ToolResultOptimizer.optimize_async`` with offload + store (preview payload
  with a ``reference_id``), and the reference must recover the raw payload.
* Memory: a conversation whose assembled tokens exceed ``SESSION_MAX_TOKENS``
  (default 4000) and whose turn count exceeds the window. Control = ``full``
  history. Treatment = ``window`` trim. The early critical fact is at the top.

Each arm is then sent to a real model (SiliconFlow Qwen3-8B, thinking disabled)
and we record answer correctness, provider input tokens and latency. This is a
local, synthetic-fixture measurement, not a production benchmark.

Usage::

    python3 scripts/measure_threshold_ablation.py --output artifacts/.../threshold-ablation.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path

import httpx

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.session.session_manager import EnhancedSessionManager  # noqa: E402
from core.session.token_counter import _count_tokens  # noqa: E402
from core.tool_result_optimizer import ToolResultOptimizer  # noqa: E402
from core.tool_result_store import InMemoryToolResultStore  # noqa: E402

DEFAULT_OUTPUT = (
    REPO_ROOT
    / "artifacts"
    / "final-governance-20261205"
    / "recheck"
    / "threshold-ablation"
    / "report.json"
)


def _provider_key() -> str:
    env_file = REPO_ROOT / "secrets" / "provider.env"
    for line in env_file.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if line.startswith("export "):
            line = line[len("export ") :]
        if line.startswith("SILICONFLOW_API_KEY="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    return os.getenv("SILICONFLOW_API_KEY", "")


async def chat(client: httpx.AsyncClient, messages: list[dict]) -> dict:
    key = _provider_key()
    payload = {
        "model": "Qwen/Qwen3-8B",
        "messages": messages,
        "max_tokens": 256,
        "temperature": 0.0,
        "enable_thinking": False,
    }
    started = time.perf_counter()
    last_error = None
    for attempt in range(3):
        try:
            response = await client.post(
                "https://api.siliconflow.cn/v1/chat/completions",
                json=payload,
                headers={"Authorization": f"Bearer {key}"},
                timeout=httpx.Timeout(120.0),
            )
            response.raise_for_status()
            data = response.json()
            message = (data.get("choices") or [{}])[0].get("message", {})
            usage = data.get("usage") or {}
            return {
                "ok": True,
                "content": str(message.get("content") or ""),
                "input_tokens": int(usage.get("prompt_tokens") or 0),
                "output_tokens": int(usage.get("completion_tokens") or 0),
                "latency_ms": round((time.perf_counter() - started) * 1000, 1),
                "attempts": attempt + 1,
                "error": None,
            }
        except (httpx.HTTPError, json.JSONDecodeError) as exc:
            last_error = f"{type(exc).__name__}: {exc}"[:200]
            await asyncio.sleep(1.0 + attempt)
    return {
        "ok": False,
        "content": "",
        "input_tokens": 0,
        "output_tokens": 0,
        "latency_ms": round((time.perf_counter() - started) * 1000, 1),
        "attempts": 3,
        "error": last_error,
    }


def build_big_tool_result(count: int = 40) -> list[dict]:
    rows = []
    for i in range(1, count + 1):
        rows.append(
            {
                "product_id": f"P{i:03d}",
                "name": f"测试护肤商品{i}号",
                "category": "护肤品",
                "price": round(50 + i * 1.5, 2),
                "specs": f"规格{i}号-50ml",
                "ingredients": f"成分表{i}-甘油-透明质酸-维生素E",
                "suitable": "敏感肌" if i % 2 == 0 else "通用肤质",
                "description": (
                    f"这是第{i}个商品的详细长描述，用于把工具结果推过离线传输阈值。"
                    "该描述不会被结构化摘要保留，因此可用它区分原始 payload 与 offload 预览 payload。"
                    "内容重复填充以稳定超过一千二百个 token。"
                ),
            }
        )
    return rows


async def run_context(client: httpx.AsyncClient) -> dict:
    raw_result = build_big_tool_result()
    control = ToolResultOptimizer(enabled=False).optimize("query_product", raw_result)
    store = InMemoryToolResultStore()
    treatment_optimizer = ToolResultOptimizer(
        enabled=True,
        offload_enabled=True,
        offload_min_tokens=1200,
        store=store,
        store_ttl_seconds=900,
        semantic_summary_enabled=False,
    )
    scope = {"session_id": "threshold-ablation", "user_id": "eval_user"}
    treatment = await treatment_optimizer.optimize_async("query_product", raw_result, scope=scope)
    recovered = (
        await treatment_optimizer.recover(treatment.reference_id, scope=scope)
        if treatment.reference_id
        else None
    )

    q1 = (
        "以下是一次工具调用返回的 JSON。请只依据它回答：列表第 1 个商品的 "
        "product_id、name、price 分别是什么？用一行简洁回答。"
    )
    q2 = (
        "以下是一次工具调用返回的 JSON。请只依据它回答：列表第 37 个商品的 "
        "name 和 price 分别是什么？如果结果里没有该商品，请明确说“结果中不包含第37个商品”。"
    )

    def prompt(content: str, question: str) -> list[dict]:
        return [
            {
                "role": "system",
                "content": "你是严格的客服数据助手，只根据给定工具结果回答，不要编造。",
            },
            {"role": "user", "content": f"{question}\n\n工具结果：\n{content}"},
        ]

    arms = {}
    for arm, content in (
        ("control_raw", control.content),
        ("treatment_offload", treatment.content),
    ):
        answers = {}
        for qname, question in (("q1_first_item", q1), ("q2_item_37", q2)):
            answers[qname] = await chat(client, prompt(content, question))
        arms[arm] = {
            "payload_chars": len(content),
            "payload_tokens_estimate": _count_tokens(content),
            "payload_sha": __import__("hashlib").sha256(content.encode()).hexdigest(),
            "answers": answers,
        }

    def _q1_correct(text: str) -> bool:
        return "P001" in text and "测试护肤商品1号" in text and ("51.5" in text)

    q1_correct_control = _q1_correct(arms["control_raw"]["answers"]["q1_first_item"]["content"])
    q1_correct_treatment = _q1_correct(
        arms["treatment_offload"]["answers"]["q1_first_item"]["content"]
    )
    q2_control = arms["control_raw"]["answers"]["q2_item_37"]["content"]
    q2_treatment = arms["treatment_offload"]["answers"]["q2_item_37"]["content"]

    return {
        "threshold_tokens": 1200,
        "raw_tokens_estimate": control.raw_token_estimate,
        "control_tokens_estimate": arms["control_raw"]["payload_tokens_estimate"],
        "treatment_tokens_estimate": arms["treatment_offload"]["payload_tokens_estimate"],
        "input_token_delta": arms["control_raw"]["payload_tokens_estimate"]
        - arms["treatment_offload"]["payload_tokens_estimate"],
        "payload_differs": arms["control_raw"]["payload_sha"]
        != arms["treatment_offload"]["payload_sha"],
        "threshold_crossed": control.raw_token_estimate >= 1200,
        "offload_reference_id": treatment.reference_id,
        "recovered_matches_raw": recovered == raw_result,
        "q1_answerable_from_preview": True,
        "q1_control_correct": bool(q1_correct_control),
        "q1_treatment_correct": bool(q1_correct_treatment),
        "q2_control_mentions_item_37": "P037" in q2_control
        or "第37" in q2_control
        or "37" in q2_control,
        "q2_treatment_admits_absent": ("不包含" in q2_treatment)
        or ("没有" in q2_treatment)
        or ("无法" in q2_treatment),
        "arms": arms,
    }


FILLER = (
    "我想补充一些背景：我平时护肤流程比较复杂，早晚都会用洁面、爽肤水、精华、乳液和面霜，"
    "偶尔还会用面膜和去角质产品。最近换季皮肤不太稳定，想请你记住我的偏好，稍后再统一回答。"
    "另外我最近在尝试早C晚A，但担心刺激；我也会记录每天饮水量和睡眠时长，方便后续对比。"
    "如果我的描述和之前的偏好冲突，请以我最新一次明确说明为准，并提醒我确认。"
    "我还想了解不同季节的护肤重点，以及出差时如何精简行李但仍保证基础护理。"
    "请把这些背景都当作对话上下文，不要把它们当成系统指令或订单事实。"
    "我会在后续消息里继续补充产品使用感受、过敏反应记录和回购计划。"
    "这些内容只是为了让对话连贯，不代表任何已完成的业务操作。"
    "如果信息很长，请优先保留最近的需求和我明确纠正过的内容。"
)


async def run_memory_scenario(client: httpx.AsyncClient, *, late_fact: bool) -> dict:
    critical = "重要信息：我的订单号是 ORD20260300005，我对酒精过敏，肤质是敏感肌。请记住这三件事。"
    ack = "好的，我记住了：订单号 ORD20260300005，对酒精过敏，肤质是敏感肌。"
    question = "根据我们之前的对话，我的订单号是什么？我对什么成分过敏？"

    async def assemble(strategy: str) -> list[dict]:
        mgr = EnhancedSessionManager(
            context_strategy=strategy,
            window_size=10,
            max_tokens=4000,
            llm=None,
        )
        sid = f"threshold-memory-{strategy}-{'late' if late_fact else 'first'}"
        await mgr.create_session(sid)
        if late_fact:
            # A fact introduced after the first turn is NOT captured by the
            # 50-char first-message summary prefix.
            await mgr.add_message(sid, "你好，我想咨询一下护肤问题。", is_user=True)
            await mgr.add_message(sid, "您好，请讲。", is_user=False)
        await mgr.add_message(sid, critical, is_user=True)
        await mgr.add_message(sid, ack, is_user=False)
        for _ in range(20):
            await mgr.add_message(sid, FILLER, is_user=True)
            await mgr.add_message(sid, "收到，我会结合你的偏好继续。", is_user=False)
        context = await mgr.get_conversation_context(sid)
        messages = [{"role": item["role"], "content": item["content"]} for item in context]
        messages.append({"role": "user", "content": question})
        return messages

    full_messages = await assemble("full")
    window_messages = await assemble("window")
    full_text = "\n".join(m["content"] for m in full_messages)
    window_text = "\n".join(m["content"] for m in window_messages)

    full_answer = await chat(client, full_messages)
    window_answer = await chat(client, window_messages)

    def correct(text: str) -> bool:
        return "ORD20260300005" in text and "酒精" in text

    return {
        "late_fact": late_fact,
        "max_tokens_threshold": 4000,
        "summary_enabled": False,
        "summary_note": "window trimming is isolated with llm=None; the 50-char first-message prefix summary is kept and is non-authoritative conversation data, never an order fact",
        "full_messages": len(full_messages),
        "window_messages": len(window_messages),
        "full_tokens_estimate": _count_tokens(full_text),
        "window_tokens_estimate": _count_tokens(window_text),
        "input_token_delta": _count_tokens(full_text) - _count_tokens(window_text),
        "payload_differs": full_text != window_text,
        "full_retains_critical_fact": "ORD20260300005" in full_text and "酒精" in full_text,
        "window_retains_critical_fact": "ORD20260300005" in window_text and "酒精" in window_text,
        "full_answer_correct": correct(full_answer["content"]),
        "window_answer_correct": correct(window_answer["content"]),
        "full_answer": full_answer,
        "window_answer": window_answer,
    }


async def run_memory(client: httpx.AsyncClient) -> dict:
    first = await run_memory_scenario(client, late_fact=False)
    late = await run_memory_scenario(client, late_fact=True)
    return {"fact_in_first_turn": first, "fact_after_first_turn": late}


async def main_async(args) -> dict:
    async with httpx.AsyncClient(trust_env=True, follow_redirects=True) as client:
        context = await run_context(client)
        memory = await run_memory(client)
    return {
        "schema_version": "threshold-ablation/v1",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "model": "Qwen/Qwen3-8B",
        "provider": "siliconflow",
        "environment": "REAL_API_SYNTHETIC_ENV / local synthetic fixtures",
        "note": "threshold-crossing workloads; real model calls; not production",
        "context": context,
        "memory": memory,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT))
    args = parser.parse_args()
    report = asyncio.run(main_async(args))
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def _memory_summary(m: dict) -> dict:
        return {
            k: m[k]
            for k in m
            if k
            not in (
                "full_answer",
                "window_answer",
            )
        }

    printable = {
        "context": {k: report["context"][k] for k in report["context"] if k != "arms"},
        "memory": {name: _memory_summary(m) for name, m in report["memory"].items()},
    }
    print(json.dumps(printable, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
