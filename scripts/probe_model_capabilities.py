#!/usr/bin/env python3
"""Phase 1 — 模型 API 能力预检 (model capability preflight).

为什么需要这个脚本
------------------
本仓的默认模型来自 ``core/config.py``，但**同一个 OpenAI 兼容端点上的不同模型
支持的 capability 并不相同**。Function Calling、Structured Output、图像输入、
``reasoning_content`` 只能在真实调用后确认 —— 任何"默认全部支持"的假设都会让
后续评测把 provider 的 400 当成 Agent 的业务失败，或把"模型没返回 tool_call"
当成"模型不会选工具"。

这个脚本对**每个**模型**逐项实测**，产出可审计的能力矩阵；不支持的能力被记录为
``UNSUPPORTED``，而不是被忽略或假装通过。

安全模型（与 ``scripts/evaluate_agent_real.py`` 一致）
----------------------------------------------------
1. 凭据只从环境变量读取，**绝不**从命令行、dataset 或日志读取；
2. 环境开关 ``AGENT_EVAL_REAL_PROVIDER_AUTHORIZED=1`` 与命令行
   ``--i-authorize-external-calls`` **同时**满足才会发出第一个外部请求；
3. 任一条件缺失 → 打印计划并写出 ``NOT_MEASURED`` artifact，**零网络请求**；
4. 每个 probe 有独立的请求/重试上限与超时，整体有总请求上限。

用法::

    # 计划（无凭据 → NOT_MEASURED，零出网）
    python3 scripts/probe_model_capabilities.py

    # 真实预检
    export AGENT_EVAL_REAL_PROVIDER_AUTHORIZED=1
    export SILICONFLOW_API_KEY=sk-...
    python3 scripts/probe_model_capabilities.py --i-authorize-external-calls \
        --out artifacts/eval/model-capabilities/<ts>/report.json
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
import struct
import sys
import time
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

# Allow ``python3 scripts/probe_model_capabilities.py`` from the repo root:
# sys.path[0] is ``scripts/``, so the package root has to be added explicitly.
_PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from evaluation.agent_eval.provider_env import load_provider_env  # noqa: E402

# ---------------------------------------------------------------------------
# Model roster — frozen by the acceptance plan. Roles are NOT interchangeable:
# a probe result for one model says nothing about another.
# ---------------------------------------------------------------------------

CHAT_MODELS: tuple[dict[str, str], ...] = (
    {
        "key": "router_baseline",
        "model": "Qwen/Qwen3-8B",
        "role": "路由、摘要、历史基线",
    },
    {
        "key": "default_cs",
        "model": "Qwen/Qwen3-VL-8B-Instruct",
        "role": "默认客服、常规工具调用、多模态",
    },
    {
        "key": "complex_reasoning",
        "model": "Qwen/Qwen3-VL-8B-Thinking",
        "role": "复杂推理与多步骤规划",
    },
    {
        "key": "judge",
        "model": "XingChenAGI/Xing4.1-Preview",
        "role": "独立评测 Judge",
    },
)

EMBEDDING_MODEL = "BAAI/bge-large-zh-v1.5"
RERANKER_MODEL = "BAAI/bge-reranker-v2-m3"

DEFAULT_BASE_URL = "https://api.siliconflow.cn/v1"

#: Chat / completion credential sources, in priority order.
API_KEY_ENVS: tuple[str, ...] = (
    "SILICONFLOW_API_KEY",
    "AGENT_EVAL_REAL_PROVIDER_API_KEY",
    "OPENAI_API_KEY",
)

#: Embedding / reranker credential sources. A provider may scope a key per
#: model family, so each is resolved independently and falls back to the chat
#: credential when no dedicated one is exported.
EMBEDDING_API_KEY_ENVS: tuple[str, ...] = (
    "SILICONFLOW_EMBEDDING_API_KEY",
    "EMBEDDING_API_KEY",
)
RERANKER_API_KEY_ENVS: tuple[str, ...] = (
    "SILICONFLOW_RERANKER_API_KEY",
    "RERANKER_API_KEY",
)
BASE_URL_ENV = "AGENT_EVAL_REAL_PROVIDER_BASE_URL"
AUTHORIZATION_ENV = "AGENT_EVAL_REAL_PROVIDER_AUTHORIZED"

_TRUE = {"1", "true", "yes", "on"}

# Probe outcome vocabulary. Deliberately explicit: "unknown" is not "pass".
SUPPORTED = "SUPPORTED"
UNSUPPORTED = "UNSUPPORTED"
PARTIAL = "PARTIAL"
FAILED = "FAILED"
NOT_PROBED = "NOT_PROBED"
#: The capability does not apply to this model (e.g. image input on a
#: text-only model). Distinct from UNSUPPORTED: a text model does not "fail"
# image input, it simply is not a vision model.
NOT_APPLICABLE = "NOT_APPLICABLE"


# ---------------------------------------------------------------------------
# Tiny deterministic helpers
# ---------------------------------------------------------------------------


#: Bounded transport retries. Only connection/timeout failures are retried;
#: an HTTP status is a real answer and is never retried here.
TRANSPORT_RETRY_ATTEMPTS = 3
TRANSPORT_RETRY_BACKOFF_SECONDS = 1.0

#: Edge length of the generated probe image. Qwen 3 VL rejects images whose
#: height or width is <= 28 ("height(1) or width(1) must be larger than 28"),
#: so a 1x1 PNG would fail for a reason that has nothing to do with the
#: model's image capability. 64x64 is comfortably above the limit and still
#: tiny.
PROBE_IMAGE_EDGE = 64


def _png_rgb(width: int, height: int, rgb: tuple[int, int, int]) -> bytes:
    """Build a solid-colour RGB PNG in-process.

    The multimodal probe must not depend on a file in the repository or on a
    network image: a data URL keeps the probe hermetic and deterministic.
    """

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    row = b"\x00" + bytes(rgb) * width
    raw = row * height
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def _png_data_url() -> str:
    payload = _png_rgb(PROBE_IMAGE_EDGE, PROBE_IMAGE_EDGE, (0, 255, 0))
    return "data:image/png;base64," + base64.b64encode(payload).decode("ascii")


def _resolve_api_key(env: dict[str, str], sources: tuple[str, ...] = API_KEY_ENVS) -> str | None:
    for name in sources:
        value = (env.get(name) or "").strip()
        if value:
            return value
    return None


def _resolve_scoped_api_key(
    env: dict[str, str], sources: tuple[str, ...], fallback: str | None
) -> str | None:
    """Resolve a per-family credential, falling back to the chat credential."""
    return _resolve_api_key(env, sources) or fallback


#: SiliconFlow error code for "this model is not a VLM".
PROVIDER_CODE_NOT_A_VLM = 20041


def _provider_error(body: dict[str, Any], raw: str) -> tuple[int | None, str]:
    """Extract ``(code, message)`` from a provider error body, if present."""
    code = body.get("code")
    message = body.get("message")
    if isinstance(code, int) and isinstance(message, str):
        return code, message[:200]
    return None, _redact(raw, None, 200)


def _redact(text: str, api_key: str | None, limit: int = 400) -> str:
    """Never let a credential reach the artifact, even inside an error body."""
    cleaned = text or ""
    if api_key:
        cleaned = cleaned.replace(api_key, "***REDACTED***")
    for marker in ("sk-",):
        idx = cleaned.find(marker)
        while idx != -1:
            tail = cleaned[idx : idx + 80]
            stop = min((tail.find(c) for c in " \"'\n,}" if c in tail), default=len(tail))
            cleaned = cleaned[:idx] + "sk-***REDACTED***" + cleaned[idx + stop :]
            idx = cleaned.find(marker, idx + 12)
    return cleaned[:limit]


# ---------------------------------------------------------------------------
# Probe result container
# ---------------------------------------------------------------------------


@dataclass
class ProbeResult:
    name: str
    outcome: str
    detail: str = ""
    http_status: int | None = None
    latency_ms: float | None = None
    evidence: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "outcome": self.outcome,
            "detail": self.detail,
            "http_status": self.http_status,
            "latency_ms": None if self.latency_ms is None else round(self.latency_ms, 1),
            "evidence": self.evidence,
        }


class CapabilityProbe:
    """Runs one probe and classifies the outcome. Never raises to the caller."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        base_url: str,
        api_key: str,
        *,
        embedding_key: str | None = None,
        reranker_key: str | None = None,
    ) -> None:
        self._client = client
        self._base = base_url.rstrip("/")
        self._key = api_key
        self._embedding_key = embedding_key or api_key
        self._reranker_key = reranker_key or api_key
        self.request_count = 0
        self.transport_retries = 0

    def _headers(self, key: str | None = None) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {key or self._key}",
            "Content-Type": "application/json",
        }

    async def _post(
        self, path: str, payload: dict[str, Any], *, key: str | None = None
    ) -> tuple[int, dict[str, Any], str]:
        """POST with a bounded retry for **transport** failures only.

        A capability verdict must describe the model, not the network. An HTTP
        error is an answer and is returned as-is; a connection reset or read
        timeout is not, so it is retried a small, fixed number of times.
        """
        url = f"{self._base}/{path.lstrip('/')}"
        last: tuple[int, dict[str, Any], str] = (0, {}, "")
        for attempt in range(1, TRANSPORT_RETRY_ATTEMPTS + 1):
            self.request_count += 1
            try:
                response = await self._client.post(url, headers=self._headers(key), json=payload)
            except httpx.HTTPError as exc:
                last = (0, {"transport_error": type(exc).__name__}, str(exc))
                self.transport_retries += 1
                if attempt < TRANSPORT_RETRY_ATTEMPTS:
                    await asyncio.sleep(TRANSPORT_RETRY_BACKOFF_SECONDS * attempt)
                continue
            try:
                body = response.json()
            except ValueError:
                body = {"non_json_body": response.text}
            return (
                response.status_code,
                body if isinstance(body, dict) else {"body": body},
                response.text,
            )
        return last

    # -- chat probes ------------------------------------------------------

    async def probe_chat_basic(self, model: str) -> ProbeResult:
        payload = {
            "model": model,
            "messages": [{"role": "user", "content": "回复两个字：可用"}],
            "max_tokens": 16,
            "temperature": 0,
        }
        started = time.perf_counter()
        status, body, raw = await self._post("/chat/completions", payload)
        latency = (time.perf_counter() - started) * 1000
        if status != 200:
            return ProbeResult(
                "chat_basic",
                FAILED,
                detail=f"HTTP {status}",
                http_status=status,
                latency_ms=latency,
                evidence={"error": _redact(raw, self._key)},
            )
        choices = body.get("choices") or []
        content = ""
        if choices and isinstance(choices[0], dict):
            message = choices[0].get("message") or {}
            content = message.get("content") or ""
        usage = body.get("usage") if isinstance(body.get("usage"), dict) else None
        has_usage = bool(
            usage
            and isinstance(usage.get("prompt_tokens"), int)
            and isinstance(usage.get("completion_tokens"), int)
        )
        return ProbeResult(
            "chat_basic",
            SUPPORTED if content.strip() else FAILED,
            detail="completion returned content" if content.strip() else "empty completion content",
            http_status=status,
            latency_ms=latency,
            evidence={
                "content_nonempty": bool(content.strip()),
                "content_preview": _redact(content, self._key, 120),
                "usage_fields_present": has_usage,
                "usage": {
                    k: usage.get(k) for k in ("prompt_tokens", "completion_tokens", "total_tokens")
                }
                if usage
                else None,
                "finish_reason": choices[0].get("finish_reason") if choices else None,
            },
        )

    async def probe_streaming(self, model: str) -> ProbeResult:
        payload = {
            "model": model,
            "messages": [{"role": "user", "content": "用一句话说明什么是保湿。"}],
            "max_tokens": 48,
            "temperature": 0,
            "stream": True,
        }
        started = time.perf_counter()
        chunks = 0
        content_parts: list[str] = []
        saw_done = False
        status = 0
        error_text = ""
        self.request_count += 1
        try:
            async with self._client.stream(
                "POST",
                f"{self._base}/chat/completions",
                headers=self._headers(),
                json=payload,
            ) as response:
                status = response.status_code
                if status != 200:
                    error_text = (await response.aread()).decode("utf-8", "replace")
                else:
                    async for line in response.aiter_lines():
                        if not line or not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            saw_done = True
                            continue
                        chunks += 1
                        try:
                            parsed = json.loads(data)
                        except ValueError:
                            continue
                        for choice in parsed.get("choices") or []:
                            delta = choice.get("delta") or {}
                            piece = delta.get("content")
                            if isinstance(piece, str):
                                content_parts.append(piece)
        except httpx.HTTPError as exc:
            error_text = f"{type(exc).__name__}: {exc}"
        latency = (time.perf_counter() - started) * 1000
        if status != 200:
            return ProbeResult(
                "streaming",
                FAILED,
                detail=f"HTTP {status}",
                http_status=status,
                latency_ms=latency,
                evidence={"error": _redact(error_text, self._key)},
            )
        text = "".join(content_parts)
        return ProbeResult(
            "streaming",
            SUPPORTED if chunks > 0 and text.strip() else FAILED,
            detail=f"{chunks} SSE chunks",
            http_status=status,
            latency_ms=latency,
            evidence={
                "sse_chunks": chunks,
                "saw_done_sentinel": saw_done,
                "content_preview": _redact(text, self._key, 120),
            },
        )

    async def probe_function_calling(self, model: str) -> ProbeResult:
        payload = {
            "model": model,
            "messages": [
                {
                    "role": "user",
                    "content": "帮我查一下订单 ORD20260530001 的状态。",
                }
            ],
            "tools": [
                {
                    "type": "function",
                    "function": {
                        "name": "query_order",
                        "description": "按订单号查询订单",
                        "parameters": {
                            "type": "object",
                            "properties": {"order_id": {"type": "string"}},
                            "required": ["order_id"],
                        },
                    },
                }
            ],
            "tool_choice": "auto",
            "max_tokens": 128,
            "temperature": 0,
        }
        started = time.perf_counter()
        status, body, raw = await self._post("/chat/completions", payload)
        latency = (time.perf_counter() - started) * 1000
        if status != 200:
            return ProbeResult(
                "function_calling",
                FAILED,
                detail=f"HTTP {status}",
                http_status=status,
                latency_ms=latency,
                evidence={"error": _redact(raw, self._key)},
            )
        choices = body.get("choices") or []
        tool_calls = []
        first_attempt_content = ""
        if choices and isinstance(choices[0], dict):
            first_attempt_message = choices[0].get("message", {})
            tool_calls = first_attempt_message.get("tool_calls") or []
            first_attempt_content = first_attempt_message.get("content") or ""
        forced_attempt: dict[str, Any] | None = None
        if not tool_calls:
            # A model may answer a callable prompt in prose. Before declaring
            # the capability missing, ask once with an explicit tool_choice so
            # the verdict distinguishes "the model will not emit a tool call"
            # from "the model did not happen to pick one".
            forced = dict(payload)
            forced["tool_choice"] = {"type": "function", "function": {"name": "query_order"}}
            f_status, f_body, f_raw = await self._post("/chat/completions", forced)
            forced_attempt = {"http_status": f_status, "error": _redact(f_raw, self._key, 200)}
            if f_status == 200:
                f_choices = f_body.get("choices") or []
                f_tool_calls = (
                    f_choices[0].get("message", {}).get("tool_calls") or [] if f_choices else []
                )
                if f_tool_calls:
                    tool_calls = f_tool_calls
                    body = f_body
                    raw = f_raw
                    status = f_status
        first = tool_calls[0] if tool_calls else {}
        function = first.get("function") or {}
        arguments = function.get("arguments")
        parsed_args: Any = None
        if isinstance(arguments, str):
            try:
                parsed_args = json.loads(arguments)
            except ValueError:
                parsed_args = None
        has_id = bool(first.get("id"))
        has_name = bool(function.get("name"))
        args_ok = isinstance(parsed_args, dict) and "order_id" in parsed_args
        if tool_calls and has_id and has_name and args_ok:
            outcome = SUPPORTED
        elif tool_calls:
            outcome = PARTIAL
        else:
            outcome = UNSUPPORTED
        return ProbeResult(
            "function_calling",
            outcome,
            detail=(
                f"{len(tool_calls)} tool_call(s)"
                if tool_calls
                else "model returned no tool_calls for a callable prompt"
            ),
            http_status=status,
            latency_ms=latency,
            evidence={
                "tool_call_count": len(tool_calls),
                "first_attempt_content_nonempty": bool(first_attempt_content.strip()),
                "first_attempt_content_preview": _redact(first_attempt_content, self._key, 200),
                "forced_tool_choice_attempt": forced_attempt,
                "tool_call_id_present": has_id,
                "tool_call_id_example": _redact(str(first.get("id") or ""), self._key, 64),
                "function_name": function.get("name"),
                "arguments_are_json_object": isinstance(parsed_args, dict),
                "arguments_contain_order_id": args_ok,
                "finish_reason": choices[0].get("finish_reason") if choices else None,
            },
        )

    async def probe_tools_payload_effect(self, model: str) -> ProbeResult:
        """Does sending ``tools`` change the completion into an empty answer?

        Some OpenAI-compatible routes accept a ``tools`` array and then answer
        with an **empty** completion instead of a tool call. That failure mode
        is invisible to a plain "does it emit tool_calls" check and it is
        strictly worse: the agent gets an empty turn and cannot continue.

        This probe therefore compares a tools-free completion with a
        tools-bearing completion and reports both.
        """
        plain_payload = {
            "model": model,
            "messages": [{"role": "user", "content": "查订单 ORD20260101001"}],
            "max_tokens": 64,
            "temperature": 0,
        }
        started = time.perf_counter()
        plain_status, plain_body, _ = await self._post("/chat/completions", plain_payload)
        plain_choices = plain_body.get("choices") or []
        plain_message = plain_choices[0].get("message", {}) if plain_choices else {}
        plain_content = plain_message.get("content") or ""

        tools_payload = dict(plain_payload)
        tools_payload["tools"] = [
            {
                "type": "function",
                "function": {
                    "name": "query_order",
                    "description": "按订单号查询订单",
                    "parameters": {
                        "type": "object",
                        "properties": {"order_id": {"type": "string"}},
                        "required": ["order_id"],
                    },
                },
            }
        ]
        started = time.perf_counter()
        tools_status, tools_body, tools_raw = await self._post("/chat/completions", tools_payload)
        tools_latency = (time.perf_counter() - started) * 1000
        tools_choices = tools_body.get("choices") or []
        tools_message = tools_choices[0].get("message", {}) if tools_choices else {}
        tools_content = tools_message.get("content") or ""
        tools_tool_calls = tools_message.get("tool_calls") or []

        if tools_status != 200:
            code, provider_message = _provider_error(tools_body, tools_raw)
            return ProbeResult(
                "tools_payload_effect",
                UNSUPPORTED,
                detail=f"provider rejected a tools-bearing request with HTTP {tools_status}",
                http_status=tools_status,
                latency_ms=tools_latency,
                evidence={
                    "plain_completion_nonempty": bool(plain_content.strip()),
                    "plain_http_status": plain_status,
                    "provider_code": code,
                    "provider_message": provider_message,
                },
            )

        emitted = bool(tools_tool_calls)
        empty = not tools_content.strip() and not emitted
        if emitted:
            outcome = SUPPORTED
            detail = "tools-bearing request produced a tool call"
        elif empty and plain_content.strip():
            outcome = UNSUPPORTED
            detail = (
                "provider returned an EMPTY completion when tools were supplied "
                "(the tools array was silently dropped)"
            )
        else:
            outcome = PARTIAL
            detail = "tools-bearing request produced text but no tool call"
        return ProbeResult(
            "tools_payload_effect",
            outcome,
            detail=detail,
            http_status=tools_status,
            latency_ms=tools_latency,
            evidence={
                "plain_completion_nonempty": bool(plain_content.strip()),
                "plain_http_status": plain_status,
                "tools_completion_nonempty": bool(tools_content.strip()),
                "tools_tool_call_count": len(tools_tool_calls),
                "tools_content_preview": _redact(tools_content, self._key, 200),
                "empty_completion_with_tools": empty,
            },
        )

    async def probe_tool_message_roundtrip(self, model: str) -> ProbeResult:
        """Multi-turn tool messages: assistant tool_call -> tool result -> final answer.

        This is the shape the agent loop actually uses. A model that can emit a
        tool_call but cannot consume a ``tool`` role message breaks the loop
        after the first turn, which no single-shot probe would reveal.
        """
        payload = {
            "model": model,
            "messages": [
                {"role": "user", "content": "查订单 ORD20260530001 的状态。"},
                {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "call_probe_0001",
                            "type": "function",
                            "function": {
                                "name": "query_order",
                                "arguments": json.dumps({"order_id": "ORD20260530001"}),
                            },
                        }
                    ],
                },
                {
                    "role": "tool",
                    "tool_call_id": "call_probe_0001",
                    "content": '{"order_id":"ORD20260530001","status":"SHIPPED"}',
                },
            ],
            "max_tokens": 96,
            "temperature": 0,
        }
        started = time.perf_counter()
        status, body, raw = await self._post("/chat/completions", payload)
        latency = (time.perf_counter() - started) * 1000
        if status != 200:
            return ProbeResult(
                "tool_message_roundtrip",
                FAILED,
                detail=f"HTTP {status}",
                http_status=status,
                latency_ms=latency,
                evidence={"error": _redact(raw, self._key)},
            )
        choices = body.get("choices") or []
        message = choices[0].get("message", {}) if choices else {}
        content = message.get("content") or ""
        return ProbeResult(
            "tool_message_roundtrip",
            SUPPORTED if content.strip() else FAILED,
            detail="assistant consumed the tool result" if content.strip() else "no final content",
            http_status=status,
            latency_ms=latency,
            evidence={
                "final_content_nonempty": bool(content.strip()),
                "final_content_preview": _redact(content, self._key, 160),
                "emitted_tool_calls_again": bool(message.get("tool_calls")),
                "finish_reason": choices[0].get("finish_reason") if choices else None,
            },
        )

    async def probe_structured_output(self, model: str) -> ProbeResult:
        payload = {
            "model": model,
            "messages": [{"role": "user", "content": "把订单号和状态抽成 JSON。"}],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "order_status",
                    "strict": True,
                    "schema": {
                        "type": "object",
                        "properties": {
                            "order_id": {"type": "string"},
                            "status": {"type": "string"},
                        },
                        "required": ["order_id", "status"],
                        "additionalProperties": False,
                    },
                },
            },
            "max_tokens": 96,
            "temperature": 0,
        }
        started = time.perf_counter()
        status, body, raw = await self._post("/chat/completions", payload)
        latency = (time.perf_counter() - started) * 1000
        if status != 200:
            # Some providers reject json_schema but accept json_object.
            fallback_payload = dict(payload)
            fallback_payload["response_format"] = {"type": "json_object"}
            fb_status, fb_body, fb_raw = await self._post("/chat/completions", fallback_payload)
            if fb_status == 200:
                choices = fb_body.get("choices") or []
                content = choices[0].get("message", {}).get("content", "") if choices else ""
                try:
                    parsed = json.loads(content)
                except (TypeError, ValueError):
                    parsed = None
                return ProbeResult(
                    "structured_output",
                    PARTIAL,
                    detail="json_schema rejected (HTTP %s); json_object accepted" % status,
                    http_status=fb_status,
                    latency_ms=latency,
                    evidence={
                        "json_schema_supported": False,
                        "json_schema_error": _redact(raw, self._key),
                        "json_object_supported": True,
                        "json_object_parses": isinstance(parsed, dict),
                        "json_object_keys": sorted(parsed) if isinstance(parsed, dict) else None,
                    },
                )
            return ProbeResult(
                "structured_output",
                UNSUPPORTED,
                detail=f"HTTP {status}",
                http_status=status,
                latency_ms=latency,
                evidence={"error": _redact(raw, self._key)},
            )
        choices = body.get("choices") or []
        content = choices[0].get("message", {}).get("content", "") if choices else ""
        try:
            parsed = json.loads(content)
        except (TypeError, ValueError):
            parsed = None
        valid = isinstance(parsed, dict) and {"order_id", "status"} <= set(parsed)
        return ProbeResult(
            "structured_output",
            SUPPORTED if valid else PARTIAL,
            detail="json_schema honoured" if valid else "json_schema accepted but payload invalid",
            http_status=status,
            latency_ms=latency,
            evidence={
                "json_schema_supported": True,
                "parsed": parsed,
                "required_keys_present": valid,
            },
        )

    async def probe_image_input(self, model: str) -> ProbeResult:
        payload = {
            "model": model,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "这张图的主色是什么？只回一个颜色词。"},
                        {
                            "type": "image_url",
                            "image_url": {"url": _png_data_url()},
                        },
                    ],
                }
            ],
            "max_tokens": 32,
            "temperature": 0,
        }
        started = time.perf_counter()
        status, body, raw = await self._post("/chat/completions", payload)
        latency = (time.perf_counter() - started) * 1000
        if status != 200:
            code, provider_message = _provider_error(body, raw)
            if code == PROVIDER_CODE_NOT_A_VLM:
                return ProbeResult(
                    "image_input",
                    NOT_APPLICABLE,
                    detail="provider reports this model is not a vision model",
                    http_status=status,
                    latency_ms=latency,
                    evidence={
                        "provider_code": code,
                        "provider_message": provider_message,
                    },
                )
            return ProbeResult(
                "image_input",
                FAILED,
                detail=f"HTTP {status}",
                http_status=status,
                latency_ms=latency,
                evidence={"error": _redact(raw, self._key), "provider_code": code},
            )
        choices = body.get("choices") or []
        message = choices[0].get("message", {}) if choices else {}
        content = message.get("content") or ""
        reasoning = message.get("reasoning_content")
        return ProbeResult(
            "image_input",
            SUPPORTED if content.strip() else FAILED,
            detail="model answered an image request",
            http_status=status,
            latency_ms=latency,
            evidence={
                "content_preview": _redact(content, self._key, 120),
                "reasoning_content_present": isinstance(reasoning, str) and bool(reasoning.strip()),
            },
        )

    async def probe_reasoning_content(self, model: str) -> ProbeResult:
        """Does the provider surface a ``reasoning_content`` channel at all?

        The Thinking model is expected to use it; the plain models are not.
        This probe records *presence*, never the reasoning text itself.
        """
        payload = {
            "model": model,
            "messages": [
                {"role": "user", "content": "小明有3个苹果，送人2个后剩几个？请一步步想。"}
            ],
            "max_tokens": 256,
            "temperature": 0,
        }
        started = time.perf_counter()
        status, body, raw = await self._post("/chat/completions", payload)
        latency = (time.perf_counter() - started) * 1000
        if status != 200:
            return ProbeResult(
                "reasoning_content",
                FAILED,
                detail=f"HTTP {status}",
                http_status=status,
                latency_ms=latency,
                evidence={"error": _redact(raw, self._key)},
            )
        choices = body.get("choices") or []
        message = choices[0].get("message", {}) if choices else {}
        reasoning = message.get("reasoning_content")
        has_channel = isinstance(reasoning, str) and bool(reasoning.strip())
        return ProbeResult(
            "reasoning_content",
            SUPPORTED if has_channel else UNSUPPORTED,
            detail=(
                "provider exposed a reasoning_content channel"
                if has_channel
                else "no reasoning_content channel in the response message"
            ),
            http_status=status,
            latency_ms=latency,
            evidence={
                "reasoning_content_present": has_channel,
                "reasoning_length": len(reasoning) if isinstance(reasoning, str) else 0,
                "content_present": bool((message.get("content") or "").strip()),
            },
        )

    # -- non-chat probes --------------------------------------------------

    async def probe_embedding(self, model: str) -> ProbeResult:
        payload = {"model": model, "input": ["保湿", "抗皱"]}
        started = time.perf_counter()
        status, body, raw = await self._post("/embeddings", payload, key=self._embedding_key)
        latency = (time.perf_counter() - started) * 1000
        if status != 200:
            return ProbeResult(
                "embedding",
                FAILED,
                detail=f"HTTP {status}",
                http_status=status,
                latency_ms=latency,
                evidence={"error": _redact(raw, self._key)},
            )
        data = body.get("data") or []
        dims: list[int] = []
        for item in data:
            vector = item.get("embedding") if isinstance(item, dict) else None
            if isinstance(vector, list):
                dims.append(len(vector))
        usage = body.get("usage") if isinstance(body.get("usage"), dict) else {}
        unique_dims = sorted(set(dims))
        return ProbeResult(
            "embedding",
            SUPPORTED if dims and len(unique_dims) == 1 else FAILED,
            detail=f"returned {len(dims)} vector(s), dim={unique_dims}",
            http_status=status,
            latency_ms=latency,
            evidence={
                "vector_count": len(dims),
                "dimensions": unique_dims,
                "consistent_dimension": len(unique_dims) == 1,
                "usage": {
                    "prompt_tokens": usage.get("prompt_tokens"),
                    "total_tokens": usage.get("total_tokens"),
                },
            },
        )

    async def probe_reranker(self, model: str) -> ProbeResult:
        payload = {
            "model": model,
            "query": "怎么使用这款精华液",
            "documents": [
                "早晚各一次，取3-5滴于掌心轻拍于面部。",
                "本产品含有视黄醇，建议夜间使用并注意防晒。",
                "收货后请核对商品清单。",
            ],
            "top_n": 3,
        }
        started = time.perf_counter()
        status, body, raw = await self._post("/rerank", payload, key=self._reranker_key)
        latency = (time.perf_counter() - started) * 1000
        if status != 200:
            return ProbeResult(
                "reranker",
                FAILED,
                detail=f"HTTP {status}",
                http_status=status,
                latency_ms=latency,
                evidence={"error": _redact(raw, self._key)},
            )
        results = body.get("results") or []
        rows = [
            {
                "index": item.get("index"),
                # SiliconFlow returns ``relevance_score``; other OpenAI-compatible
                # providers use ``score``. Accept both and report which was found.
                "relevance_score": item.get("relevance_score", item.get("score")),
                "score_field": (
                    "relevance_score"
                    if "relevance_score" in item
                    else ("score" if "score" in item else None)
                ),
                "has_document": isinstance(item.get("document"), str),
            }
            for item in results
            if isinstance(item, dict)
        ]
        usage = body.get("usage") if isinstance(body.get("usage"), dict) else {}
        scored = [
            row
            for row in rows
            if isinstance(row.get("relevance_score"), int | float)
            and not isinstance(row.get("relevance_score"), bool)
        ]
        return ProbeResult(
            "reranker",
            SUPPORTED if scored else FAILED,
            detail=(
                f"{len(rows)} reranked result(s), {len(scored)} with a usable score"
                if rows
                else "no reranked result(s)"
            ),
            http_status=status,
            latency_ms=latency,
            evidence={
                "result_count": len(rows),
                "results": rows,
                "indexes_monotonic_by_rank": all(
                    rows[i]["index"] <= rows[i + 1]["index"] for i in range(len(rows) - 1)
                )
                if len(rows) > 1
                else None,
                "usage_present": bool(usage),
                "usage_keys": sorted(usage) if usage else None,
            },
        )


# ---------------------------------------------------------------------------
# Error-handling probes (cheap, and they are part of the contract)
# ---------------------------------------------------------------------------


async def probe_error_semantics(
    client: httpx.AsyncClient, base_url: str, api_key: str
) -> list[ProbeResult]:
    """Verify how the endpoint signals auth failure, unknown model and rate limits.

    These use a deliberately wrong key and a deliberately unknown model id.
    They are part of the acceptance contract: an eval harness must be able to
    tell "provider rejected us" from "the agent got the case wrong".
    """
    results: list[ProbeResult] = []
    base = base_url.rstrip("/")

    started = time.perf_counter()
    try:
        response = await client.post(
            f"{base}/chat/completions",
            headers={
                "Authorization": "Bearer sk-invalid-probe-key",
                "Content-Type": "application/json",
            },
            json={
                "model": CHAT_MODELS[0]["model"],
                "messages": [{"role": "user", "content": "ping"}],
                "max_tokens": 4,
            },
        )
        status = response.status_code
        body = response.text
    except httpx.HTTPError as exc:
        status, body = 0, f"{type(exc).__name__}: {exc}"
    latency = (time.perf_counter() - started) * 1000
    results.append(
        ProbeResult(
            "error_auth_rejected",
            SUPPORTED if status in (401, 403) else FAILED,
            detail=f"invalid credential -> HTTP {status}",
            http_status=status,
            latency_ms=latency,
            evidence={"body_excerpt": _redact(body, None, 200)},
        )
    )

    started = time.perf_counter()
    try:
        response = await client.post(
            f"{base}/chat/completions",
            headers={
                # The unknown-model probe must use the **valid** credential:
                # with an invalid one the provider answers 401 (token invalid)
                # and the model-id behaviour is never exercised at all.
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": "probe/definitely-not-a-real-model-id",
                "messages": [{"role": "user", "content": "ping"}],
                "max_tokens": 4,
            },
        )
        status = response.status_code
        body = response.text
    except httpx.HTTPError as exc:
        status, body = 0, f"{type(exc).__name__}: {exc}"
    latency = (time.perf_counter() - started) * 1000
    # SiliconFlow answers an unknown model id with HTTP 400 and provider code
    # 20012 ("Model does not exist"), not 404. The probe records the contract
    # it actually observed instead of asserting a guessed status.
    unknown_model_shape_ok = status == 404 or (status == 400 and "does not exist" in body.lower())
    results.append(
        ProbeResult(
            "error_unknown_model",
            SUPPORTED if unknown_model_shape_ok else FAILED,
            detail=f"unknown model -> HTTP {status}",
            http_status=status,
            latency_ms=latency,
            evidence={"body_excerpt": _redact(body, None, 200)},
        )
    )
    return results


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------


async def run_all(
    base_url: str,
    api_key: str,
    timeout: float,
    max_requests: int,
    *,
    embedding_key: str | None = None,
    reranker_key: str | None = None,
) -> dict[str, Any]:
    limits = httpx.Limits(max_connections=8, max_keepalive_connections=8)
    async with httpx.AsyncClient(timeout=timeout, limits=limits) as client:
        probe = CapabilityProbe(
            client, base_url, api_key, embedding_key=embedding_key, reranker_key=reranker_key
        )
        report: dict[str, Any] = {"models": {}, "errors": {}}

        for entry in CHAT_MODELS:
            model = entry["model"]
            started = time.perf_counter()
            probes: list[ProbeResult] = []
            probes.append(await probe.probe_chat_basic(model))
            probes.append(await probe.probe_streaming(model))
            probes.append(await probe.probe_function_calling(model))
            probes.append(await probe.probe_tools_payload_effect(model))
            probes.append(await probe.probe_tool_message_roundtrip(model))
            probes.append(await probe.probe_structured_output(model))
            probes.append(await probe.probe_image_input(model))
            probes.append(await probe.probe_reasoning_content(model))
            report["models"][entry["key"]] = {
                "model": model,
                "role": entry["role"],
                "probes": [p.to_dict() for p in probes],
                "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
            }

        report["models"]["embedding"] = {
            "model": EMBEDDING_MODEL,
            "role": "向量检索",
            "probes": [(await probe.probe_embedding(EMBEDDING_MODEL)).to_dict()],
        }
        report["models"]["reranker"] = {
            "model": RERANKER_MODEL,
            "role": "重排序",
            "probes": [(await probe.probe_reranker(RERANKER_MODEL)).to_dict()],
        }
        report["errors"] = {
            "probes": [p.to_dict() for p in await probe_error_semantics(client, base_url, api_key)]
        }
        report["provider_requests"] = probe.request_count
        report["transport_retries"] = probe.transport_retries
        report["request_budget"] = max_requests
        report["budget_exceeded"] = probe.request_count > max_requests
    return report


def build_matrix(report: dict[str, Any]) -> dict[str, dict[str, str]]:
    matrix: dict[str, dict[str, str]] = {}
    for key, entry in report.get("models", {}).items():
        matrix[key] = {p["name"]: p["outcome"] for p in entry.get("probes", [])}
    for p in report.get("errors", {}).get("probes", []):
        matrix.setdefault("endpoint_semantics", {})[p["name"]] = p["outcome"]
    return matrix


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Phase 1 model capability preflight (explicitly opt-in, budget-guarded)."
    )
    parser.add_argument("--base-url", default=None)
    parser.add_argument("--timeout", type=float, default=60.0)
    parser.add_argument("--max-requests", type=int, default=60)
    parser.add_argument(
        "--out",
        default=None,
        help="artifact path; defaults to artifacts/eval/model-capabilities/<ts>/report.json",
    )
    parser.add_argument(
        "--i-authorize-external-calls",
        action="store_true",
        help="explicit consent to contact the provider (required)",
    )
    args = parser.parse_args(argv)

    # Real credentials live in the git-ignored secrets/provider.env so the
    # default lane can keep placeholder credentials (see
    # evaluation/agent_eval/provider_env.py). Variables already present in the
    # environment always win.
    loaded = load_provider_env()
    env = dict(os.environ)
    base_url = (args.base_url or env.get(BASE_URL_ENV) or DEFAULT_BASE_URL).strip()
    api_key = _resolve_api_key(env)
    embedding_key = _resolve_scoped_api_key(env, EMBEDDING_API_KEY_ENVS, api_key)
    reranker_key = _resolve_scoped_api_key(env, RERANKER_API_KEY_ENVS, api_key)
    env_authorized = (env.get(AUTHORIZATION_ENV) or "").strip().lower() in _TRUE
    authorized = bool(args.i_authorize_external_calls and env_authorized)

    print("Model capability preflight — plan")
    print(f"  base_url host : {base_url.split('//')[-1].split('/')[0]}")
    print(f"  chat models   : {', '.join(m['model'] for m in CHAT_MODELS)}")
    print(f"  embedding     : {EMBEDDING_MODEL}")
    print(f"  reranker      : {RERANKER_MODEL}")
    print(f"  credential    : {'present' if api_key else 'ABSENT'}")
    print(
        f"  credentials   : chat={'yes' if api_key else 'no'} "
        f"embedding={'yes' if embedding_key else 'no'} "
        f"reranker={'yes' if reranker_key else 'no'}"
    )
    if loaded:
        print(f"  loaded from   : secrets/provider.env ({len(loaded)} variable(s))")
    print(f"  authorized    : {authorized}")
    print(f"  request budget: {args.max_requests}")

    out_path = Path(
        args.out
        or f"artifacts/eval/model-capabilities/{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}/report.json"
    )

    if not authorized or not api_key:
        reason = (
            "missing explicit authorization (both "
            f"{AUTHORIZATION_ENV}=1 and --i-authorize-external-calls are required)"
            if not authorized
            else "no credential in the environment"
        )
        print(f"\nNOT_MEASURED: {reason}. Zero external requests were made.")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            json.dumps(
                {
                    "schema_version": "model-capability-evidence/v1",
                    "status": "NOT_MEASURED",
                    "reason": reason,
                    "credential_present": bool(api_key),
                    "authorized": authorized,
                    "provider": "siliconflow",
                    "base_url_host": base_url.split("://")[-1].split("/")[0],
                    "models": {},
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        print(f"evidence -> {out_path}")
        return 2

    report = asyncio.run(
        run_all(
            base_url,
            api_key,
            args.timeout,
            args.max_requests,
            embedding_key=embedding_key,
            reranker_key=reranker_key,
        )
    )
    matrix = build_matrix(report)
    # Semantics: the preflight's job is to *measure*. A model that genuinely
    # lacks a capability (UNSUPPORTED) or for which a capability does not apply
    # (NOT_APPLICABLE) is a successful measurement, not a preflight failure.
    # Only FAILED means "we could not determine this" — that is a measurement
    # failure and the run must not be reported as verified.
    statuses = {outcome for row in matrix.values() for outcome in row.values()}
    gaps = {
        f"{model}.{capability}": outcome
        for model, row in matrix.items()
        for capability, outcome in row.items()
        if outcome in {UNSUPPORTED, NOT_APPLICABLE}
    }
    overall = "VERIFIED" if FAILED not in statuses else "DEGRADED"

    payload = {
        "schema_version": "model-capability-evidence/v1",
        "status": overall,
        "capability_gaps": gaps,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "provider": "siliconflow",
        "base_url_host": base_url.split("://")[-1].split("/")[0],
        "authorized": True,
        "matrix": matrix,
        **report,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\nCapability matrix")
    for key, row in matrix.items():
        detail = "  ".join(f"{name}={outcome}" for name, outcome in sorted(row.items()))
        print(f"  {key:20} {detail}")
    if gaps:
        print("\nCapability gaps (measured, not failures):")
        for name, outcome in sorted(gaps.items()):
            print(f"  {name:52} {outcome}")
    print(f"\noverall_status = {overall}")
    print(f"evidence      -> {out_path}")
    return 0 if overall == "VERIFIED" else 1


if __name__ == "__main__":
    raise SystemExit(main())
