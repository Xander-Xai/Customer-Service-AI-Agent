"""
OpenAI 兼容 LLM 异步客户端

从 core/monitoring.py 迁移，职责独立：
- CustomResponse: LLM 响应包装（支持 Function Calling tool_calls）
- OpenAICompatibleClient: HTTP 客户端（指数退避 + 熔断器 + 连接池）

v3.4: 熔断器 async 调用 + 实例级连接池隔离
v3.5: Function Calling 支持 + 不支持 tools 时自动降级
v3.7: 不向调用方泄露内部错误细节
v4.1: 多模态消息格式 + max_tokens 配置
v4.2: 真流式调用（SSE 逐 chunk）
"""

import asyncio
import contextlib
import json
import random
import time
from typing import Any

import httpx
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from core.config import (
    HTTP_HEADERS,
    HTTP_TIMEOUT,
    HTTPX_KEEPALIVE_CONNECTIONS,
    HTTPX_MAX_CONNECTIONS,
    LLM_HTTPX_TRUST_ENV,
    LLM_MAX_TOKENS,
    LLM_THINKING_DISABLED_MODELS,
    RETRY_BACKOFF_FACTOR,
    RETRY_BASE_DELAY,
    RETRY_MAX_ATTEMPTS,
    RETRY_MAX_DELAY,
)
from core.logger import get_logger, get_trace_id
from llm.usage_scope import begin_attempt

logger = get_logger("llm_client")


class LLMServiceError(Exception):
    """LLM 服务调用异常（区分于内部错误，不向调用方泄露细节）"""

    pass


class _EmptyStreamError(Exception):
    """Internal signal: the stream ended with no usable channel; safe to retry."""


class CustomResponse:
    """LLM 响应包装（v3.5: 支持 Function Calling tool_calls）"""

    def __init__(self, content: str, tool_calls: list[Any] | None = None):
        self.content = content
        self.tool_calls = tool_calls  # [{"id", "name", "arguments"}] or None


class OpenAICompatibleClient:
    """OpenAI 兼容异步客户端（指数退避 + 熔断器 + 连接池）"""

    _client_pools: dict = {}  # 按 base_url 隔离连接池
    _pool_lock: asyncio.Lock = asyncio.Lock()

    def __init__(self, api_key: str, base_url: str, model: str, circuit_breaker=None):
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = HTTP_TIMEOUT
        self.max_retries = RETRY_MAX_ATTEMPTS
        self.base_delay = RETRY_BASE_DELAY
        self.max_delay = RETRY_MAX_DELAY
        self.backoff_factor = RETRY_BACKOFF_FACTOR
        self.headers = HTTP_HEADERS.copy()
        self.headers["Authorization"] = f"Bearer {api_key}"
        self.circuit_breaker = circuit_breaker

    @staticmethod
    def _format_messages(messages) -> list:
        """统一消息格式化（支持 ToolMessage、AIMessage.tool_calls、多模态）"""
        formatted = []
        for msg in messages:
            if hasattr(msg, "type") and msg.type == "tool":
                formatted.append(
                    {
                        "role": "tool",
                        "content": msg.content,
                        "tool_call_id": getattr(msg, "tool_call_id", ""),
                    }
                )
            elif hasattr(msg, "tool_calls") and msg.tool_calls:
                # LangChain's AIMessage.tool_calls are ``{id, name, args}``;
                # the OpenAI-compatible wire format requires
                # ``{id, type: "function", function: {name, arguments}}``.
                # Sending the LangChain form back to the provider is rejected
                # with HTTP 400 ("Input should be 'function'") on the second
                # tool round, so normalise it here.
                normalized_tool_calls = []
                for tool_call in msg.tool_calls:
                    if (
                        isinstance(tool_call, dict)
                        and tool_call.get("type") == "function"
                        and isinstance(tool_call.get("function"), dict)
                    ):
                        normalized_tool_calls.append(tool_call)
                        continue
                    arguments = tool_call.get("args", tool_call.get("arguments", "{}"))
                    if not isinstance(arguments, str):
                        arguments = json.dumps(arguments, ensure_ascii=False)
                    normalized_tool_calls.append(
                        {
                            "id": tool_call.get("id"),
                            "type": "function",
                            "function": {
                                "name": tool_call.get("name")
                                or (tool_call.get("function") or {}).get("name", ""),
                                "arguments": arguments,
                            },
                        }
                    )
                formatted.append(
                    {
                        "role": "assistant",
                        "content": msg.content or "",
                        "tool_calls": normalized_tool_calls,
                    }
                )
            elif isinstance(msg, SystemMessage):
                formatted.append({"role": "system", "content": msg.content})
            elif isinstance(msg, HumanMessage):
                if isinstance(msg.content, list):
                    formatted.append({"role": "user", "content": msg.content})
                else:
                    formatted.append({"role": "user", "content": msg.content})
            elif isinstance(msg, AIMessage):
                formatted.append({"role": "assistant", "content": msg.content})
            else:
                formatted.append({"role": "user", "content": str(msg.content)})
        return formatted

    def _thinking_params(self) -> dict[str, Any]:
        """Provider parameters that control the hybrid-thinking channel.

        SiliconFlow turns thinking ON by default for several models. The
        switch is **per model id**: the provider rejects it with HTTP 400 for
        Qwen3-VL-8B-Instruct and for the Thinking family, so it is sent only to
        the ids listed in ``LLM_THINKING_DISABLED_MODELS``.

        MiniMax (M3.1-Flash) uses a different contract: it rejects
        ``reasoning_effort="none"`` and ``thinking.type="disabled"`` but accepts
        ``reasoning_effort="minimal"``, which keeps answers in ``content``
        instead of the ``reasoning_content`` channel. Probe on 2026-12-01
        returned content with ``minimal`` and empty ``content`` with default
        max_tokens during the thinking phase.
        """
        if self.model.lower().startswith("minimax"):
            return {"reasoning_effort": "minimal"}
        if self.model in LLM_THINKING_DISABLED_MODELS:
            return {"enable_thinking": False}
        return {}

    async def _get_async_client(self) -> httpx.AsyncClient:
        """连接池并发安全（v6.3: 读写分离，读操作无需加锁）

        优化：连接池在启动后几乎不变（按 base_url 最多 1-2 个池），
        用乐观读路径避免每次请求都竞争锁。仅在需要创建新池时加写锁。
        """
        pool_key = self.base_url
        client = OpenAICompatibleClient._client_pools.get(pool_key)
        if client is not None and not client.is_closed:
            return client  # 乐观读路径：池已存在，无需加锁

        # 写路径：需要创建新池，加锁
        async with OpenAICompatibleClient._pool_lock:
            # double-check：其他协程可能已在锁内创建了
            client = OpenAICompatibleClient._client_pools.get(pool_key)
            if client is not None and not client.is_closed:
                return client
            client = httpx.AsyncClient(
                timeout=httpx.Timeout(self.timeout),
                limits=httpx.Limits(
                    max_connections=HTTPX_MAX_CONNECTIONS,
                    max_keepalive_connections=HTTPX_KEEPALIVE_CONNECTIONS,
                ),
                # 默认直连：不读取系统代理，避免机器级 HTTP_PROXY 静默截获
                # provider 流量。需要代理的部署环境显式打开 LLM_HTTPX_TRUST_ENV。
                trust_env=LLM_HTTPX_TRUST_ENV,
            )
            OpenAICompatibleClient._client_pools[pool_key] = client
            return client

    @classmethod
    async def close_all_clients(cls):
        """关闭所有连接池中的客户端"""
        for client in cls._client_pools.values():
            if not client.is_closed:
                await client.aclose()
        cls._client_pools.clear()
        try:
            from llm.admission import close_admission_client

            await close_admission_client()
        except Exception:  # noqa: BLE001 - shutdown must not mask the real error
            pass

    async def _finalize_usage(
        self,
        *,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        total_tokens: int = 0,
        model: str | None = None,
        user_id: str | None = None,
        agent: str | None = None,
        latency_ms: float = 0.0,
    ) -> None:
        """Record TokenTracker usage and consume TokenQuota once per completed call."""
        resolved_agent = agent or ""
        try:
            from core.token_tracker import TokenUsage, get_current_agent, get_token_tracker

            if not resolved_agent:
                resolved_agent = get_current_agent()
            tracker = get_token_tracker()
            if tracker:
                await tracker.record(
                    TokenUsage(
                        prompt_tokens=prompt_tokens,
                        completion_tokens=completion_tokens,
                        total_tokens=total_tokens,
                        agent=resolved_agent,
                        model=model or self.model,
                        latency_ms=latency_ms,
                    )
                )
        except Exception:
            pass  # 追踪失败不影响主流程
        if total_tokens > 0 and user_id:
            try:
                from core.token_quota import get_quota_manager

                get_quota_manager().consume_tokens(str(user_id), total_tokens)
            except Exception:
                pass  # Quota 记录失败不影响主流程

    async def _record_token_usage(
        self,
        result: dict,
        latency_ms: float,
        user_id: str | None = None,
        agent: str | None = None,
    ):
        """v5.1: 记录 Token 用量到全局追踪器，并扣除 Token Quota。"""
        usage = result.get("usage", {}) or {}
        if not isinstance(usage, dict) or not usage:
            return
        await self._finalize_usage(
            prompt_tokens=int(usage.get("prompt_tokens", 0) or 0),
            completion_tokens=int(usage.get("completion_tokens", 0) or 0),
            total_tokens=int(usage.get("total_tokens", 0) or 0),
            model=result.get("model", self.model),
            user_id=user_id,
            agent=agent,
            latency_ms=latency_ms,
        )

    @staticmethod
    def _retry_delay(
        attempt: int, base_delay: float = 1.0, backoff_factor: int = 2, max_delay: float = 30.0
    ) -> float:
        """指数退避 + 全抖动（Full Jitter）"""

        delay = min(base_delay * (backoff_factor**attempt), max_delay)
        return random.uniform(0, delay)

    async def async_invoke(self, messages, timeout: float | None = None, tools: list | None = None):
        """异步调用（支持 Function Calling，不支持 tools 时自动降级）"""
        if self.circuit_breaker and not await self.circuit_breaker.should_allow():
            raise LLMServiceError("CircuitBreaker OPEN: LLM 调用已熔断，走降级路径")

        # Quota/admission identity comes from the authenticated server context,
        # never from caller-controlled message metadata.
        from runtime.context import get_current_user_id

        user_id = get_current_user_id()

        payload: dict[str, Any] = {
            "model": self.model,
            "messages": self._format_messages(messages),
        }
        if "max_tokens" not in payload:
            payload["max_tokens"] = LLM_MAX_TOKENS
        if tools:
            payload["tools"] = tools
        payload.update(self._thinking_params())
        client = await self._get_async_client()
        call_timeout = httpx.Timeout(timeout or self.timeout)
        _call_start = time.time()

        # Lightweight tracing: one span per logical LLM call (retries included),
        # recording model, token usage and outcome only. The prompt and completion
        # text are NEVER recorded — `self._format_messages(messages)` is exactly the
        # kind of content that must not reach a trace backend.
        #
        # Two-level resolution: the full implementation first, then a no-op fallback
        # that imports nothing. A diagnostic-only dependency failing to import must
        # not be able to fail a business run. See core/tracing.py::safe_span for the
        # concrete failure that motivated this.
        try:
            from core.telemetry import span as _telemetry_span
        except Exception:  # noqa: BLE001 - diagnostics must never break the runtime
            from core.tracing import safe_span as _telemetry_span

        with _telemetry_span(
            "csai.llm.chat_completion",
            attributes={"csai.model_name": self.model},
        ) as _llm_span:
            return await self._invoke_with_retries(
                messages=messages,
                payload=payload,
                tools=tools,
                client=client,
                call_timeout=call_timeout,
                span_ctx=_llm_span,
                user_id=user_id,
                call_start=_call_start,
            )

    async def _invoke_with_retries(
        self,
        *,
        messages,
        payload: dict,
        tools: list | None,
        client,
        call_timeout,
        span_ctx,
        user_id: str | None,
        call_start: float,
    ):
        """The retry loop of ``async_invoke``; the span is already open by the caller."""
        for attempt in range(self.max_retries):
            await self._admit_attempt(payload, user_id)
            usage_attempt = begin_attempt()
            try:
                resp = await client.post(
                    f"{self.base_url}/chat/completions",
                    json=payload,
                    headers=self.headers,
                    timeout=call_timeout,
                )
                resp.raise_for_status()
                result = resp.json()
                if usage_attempt is not None:
                    usage_attempt.observe(result)
                if "choices" in result and result["choices"]:
                    message = result["choices"][0].get("message", {})
                    content = message.get("content", "") or ""
                    tool_calls_raw = message.get("tool_calls")
                    parsed_tool_calls = None
                    if tool_calls_raw:
                        parsed_tool_calls = []
                        for tc in tool_calls_raw:
                            fn = tc.get("function", {})
                            parsed_tool_calls.append(
                                {
                                    "id": tc.get("id", ""),
                                    "name": fn.get("name", ""),
                                    "arguments": fn.get("arguments", "{}"),
                                }
                            )
                    if self.circuit_breaker:
                        await self.circuit_breaker.record_success()
                    # v5.1: Token 用量追踪
                    _latency_ms = (time.time() - call_start) * 1000
                    await self._record_token_usage(result, _latency_ms, user_id=user_id)
                    # tracing: usage counts and duration only, never the text.
                    with contextlib.suppress(Exception):
                        _usage = result.get("usage", {}) or {}
                        _usage = _usage if isinstance(_usage, dict) else {}
                        span_ctx.set_attribute(
                            "csai.token_prompt", int(_usage.get("prompt_tokens", 0) or 0)
                        )
                        span_ctx.set_attribute(
                            "csai.token_completion",
                            int(_usage.get("completion_tokens", 0) or 0),
                        )
                        span_ctx.set_attribute(
                            "csai.token_total", int(_usage.get("total_tokens", 0) or 0)
                        )
                        span_ctx.set_attribute("csai.duration_ms", round(_latency_ms, 2))
                    if not content.strip() and not parsed_tool_calls:
                        # A non-stream response with no user-visible content and no
                        # tool call is an empty terminal, not a successful answer.
                        # Retry within the bounded attempt budget; never return an
                        # empty success that the agent would silently replace with a
                        # fallback string while the run is marked SUCCEEDED.
                        if attempt < self.max_retries - 1:
                            delay = self._retry_delay(
                                attempt, self.base_delay, self.backoff_factor, self.max_delay
                            )
                            logger.warning(
                                f"[LLM-async] [{get_trace_id()}] empty terminal content "
                                f"(no tool_calls); retry in {delay:.1f}s"
                            )
                            await asyncio.sleep(delay)
                            continue
                        if self.circuit_breaker:
                            await self.circuit_breaker.record_failure()
                        raise LLMServiceError(
                            "LLM 响应为空（无 content / tool_calls），不得当作成功"
                        )
                    return CustomResponse(content, parsed_tool_calls)
                return CustomResponse("API response format error")
            except (httpx.HTTPStatusError, httpx.RequestError) as e:
                if (
                    isinstance(e, httpx.HTTPStatusError)
                    and tools
                    and e.response.status_code in (400, 422)
                ):
                    logger.warning(
                        f"[LLM] [{get_trace_id()}] 模型不支持 tools 参数，降级为普通调用: {e}"
                    )
                    del payload["tools"]
                    tools = None
                    continue
                if attempt == self.max_retries - 1:
                    break
                delay = self._retry_delay(
                    attempt, self.base_delay, self.backoff_factor, self.max_delay
                )
                logger.warning(
                    f"[LLM-async] [{get_trace_id()}] retry {attempt + 1}/{self.max_retries}: {e}, wait {delay:.1f}s"
                )
                await asyncio.sleep(delay)

        if self.circuit_breaker:
            await self.circuit_breaker.record_failure()
        with contextlib.suppress(Exception):
            span_ctx.set_attribute("csai.error_type", "llm_unavailable")
            span_ctx.set_attribute("csai.error_code", "LLMServiceError")
        raise LLMServiceError(f"LLM API 调用失败（已重试 {self.max_retries} 次），请稍后重试")

    async def async_invoke_raw(
        self, messages: list, timeout: float | None = None, agent: str | None = None
    ):
        """使用预格式化的消息列表直接调用（适用于多模态等需要原始 content 格式的场景）
        messages: 已格式化的 OpenAI 格式消息列表 [{"role": "user", "content": [...]}]
        跳过 _format_messages，直接传递。
        """
        if self.circuit_breaker and not await self.circuit_breaker.should_allow():
            raise LLMServiceError("CircuitBreaker OPEN: LLM 调用已熔断")

        payload: dict[str, Any] = {"model": self.model, "messages": messages}
        if "max_tokens" not in payload:
            payload["max_tokens"] = LLM_MAX_TOKENS
        client = await self._get_async_client()
        call_timeout = httpx.Timeout(timeout or self.timeout)
        _call_start = time.time()

        from runtime.context import get_current_user_id

        user_id = get_current_user_id()

        for attempt in range(self.max_retries):
            await self._admit_attempt(payload, user_id)
            usage_attempt = begin_attempt()
            try:
                resp = await client.post(
                    f"{self.base_url}/chat/completions",
                    json=payload,
                    headers=self.headers,
                    timeout=call_timeout,
                )
                resp.raise_for_status()
                result = resp.json()
                if usage_attempt is not None:
                    usage_attempt.observe(result)
                if self.circuit_breaker:
                    await self.circuit_breaker.record_success()
                # v5.1: Token 用量追踪
                _latency_ms = (time.time() - _call_start) * 1000
                await self._record_token_usage(result, _latency_ms, user_id=user_id, agent=agent)
                if "choices" in result and result["choices"]:
                    message = result["choices"][0].get("message", {})
                    return CustomResponse(message.get("content", "") or "")
                return CustomResponse("API response format error")
            except _EmptyStreamError:
                if attempt == self.max_retries - 1:
                    raise LLMServiceError(
                        "LLM 流式响应为空（无 content / tool_call / reasoning 通道）"
                    ) from None
            except (httpx.HTTPStatusError, httpx.RequestError) as e:
                if attempt == self.max_retries - 1:
                    break
                delay = self._retry_delay(
                    attempt, self.base_delay, self.backoff_factor, self.max_delay
                )
                logger.warning(
                    f"[LLM-raw] retry {attempt + 1}/{self.max_retries}: {e}, wait {delay:.1f}s"
                )
                await asyncio.sleep(delay)

        if self.circuit_breaker:
            await self.circuit_breaker.record_failure()
        raise LLMServiceError(f"LLM API 调用失败（已重试 {self.max_retries} 次），请稍后重试")

    async def async_invoke_stream(
        self, messages, timeout: float | None = None, agent: str | None = None
    ):
        """流式调用（SSE 逐 chunk 接收）"""
        if self.circuit_breaker and not await self.circuit_breaker.should_allow():
            raise LLMServiceError("CircuitBreaker OPEN: LLM 流式调用已熔断")

        payload = {
            "model": self.model,
            "messages": self._format_messages(messages),
            "stream": True,
            "max_tokens": LLM_MAX_TOKENS,
        }
        # Providers that implement the OpenAI-compatible stream protocol only
        # report usage on the *final* chunk when explicitly asked (the eval
        # provider adapter has used this since 2026-11). Without it, every
        # streamed answer is unmetered and task-level token/cost coverage
        # collapses (the 2026-12-03 audit measured 242/489 unmetered calls).
        # `usage_attempt.observe` picks the usage block up from that chunk.
        payload["stream_options"] = {"include_usage": True}
        payload.update(self._thinking_params())
        client = await self._get_async_client()
        call_timeout = httpx.Timeout(timeout or self.timeout)
        _call_start = time.time()

        from runtime.context import get_current_user_id

        user_id = get_current_user_id()

        for attempt in range(self.max_retries):
            await self._admit_attempt(payload, user_id)
            usage_attempt = begin_attempt()
            yielded_any = False
            stream_usage: dict | None = None
            stream_model = self.model
            try:
                async with client.stream(
                    "POST",
                    f"{self.base_url}/chat/completions",
                    json=payload,
                    headers=self.headers,
                    timeout=call_timeout,
                ) as resp:
                    resp.raise_for_status()
                    if self.circuit_breaker:
                        await self.circuit_breaker.record_success()

                    saw_content = False
                    saw_tool_or_reasoning = False
                    finish_reason = None
                    async for line in resp.aiter_lines():
                        if not line:
                            continue
                        if line.startswith("data: "):
                            data = line[6:]
                            if data.strip() == "[DONE]":
                                break
                            try:
                                chunk = json.loads(data)
                                if usage_attempt is not None:
                                    usage_attempt.observe(chunk)
                                if chunk.get("model"):
                                    stream_model = chunk["model"]
                                chunk_usage = chunk.get("usage")
                                if isinstance(chunk_usage, dict) and chunk_usage:
                                    stream_usage = chunk_usage
                                choices = chunk.get("choices", [])
                                if choices:
                                    if choices[0].get("finish_reason"):
                                        finish_reason = choices[0].get("finish_reason")
                                    if finish_reason == "length":
                                        logger.warning(
                                            f"[LLM-stream] [{get_trace_id()}] "
                                            f"输出被截断 (finish_reason=length, max_tokens={LLM_MAX_TOKENS})"
                                        )
                                    delta = choices[0].get("delta", {})
                                    if delta.get("tool_calls") or delta.get("function_call"):
                                        saw_tool_or_reasoning = True
                                    if delta.get("reasoning_content") or delta.get("reasoning"):
                                        saw_tool_or_reasoning = True
                                    content = delta.get("content", "")
                                    if content:
                                        saw_content = True
                                        yielded_any = True
                                        yield content
                            except json.JSONDecodeError:
                                continue
                    if not saw_content and not saw_tool_or_reasoning:
                        # An empty terminal is a provider failure, not an answer.
                        # Nothing has been yielded, so a bounded retry cannot
                        # duplicate user-visible output or a side effect.
                        last_empty_error = "EMPTY_CONTENT_CHANNEL"
                        if attempt < self.max_retries - 1:
                            logger.warning(
                                f"[LLM-stream] [{get_trace_id()}] empty terminal "
                                f"(finish_reason={finish_reason}); retrying"
                            )
                            raise _EmptyStreamError(last_empty_error)
                        raise LLMServiceError(
                            "LLM 流式响应为空（无 content / tool_call / reasoning 通道）"
                        )
                    if stream_usage:
                        await self._finalize_usage(
                            prompt_tokens=int(stream_usage.get("prompt_tokens", 0) or 0),
                            completion_tokens=int(stream_usage.get("completion_tokens", 0) or 0),
                            total_tokens=int(stream_usage.get("total_tokens", 0) or 0),
                            model=stream_model,
                            user_id=user_id,
                            agent=agent,
                            latency_ms=(time.time() - _call_start) * 1000,
                        )
                return
            except _EmptyStreamError:
                if attempt == self.max_retries - 1:
                    raise LLMServiceError(
                        "LLM 流式响应为空（无 content / tool_call / reasoning 通道）"
                    ) from None
            except (httpx.HTTPStatusError, httpx.RequestError) as e:
                if yielded_any:
                    logger.warning(
                        f"[LLM-stream] [{get_trace_id()}] stream interrupted after partial "
                        f"output; refusing retry to avoid duplicated text: {e}"
                    )
                    if self.circuit_breaker:
                        await self.circuit_breaker.record_failure()
                    raise LLMServiceError(
                        "LLM 流式响应已输出部分内容后中断，已停止重试以避免重复输出"
                    ) from e
                if attempt == self.max_retries - 1:
                    break
                delay = self._retry_delay(
                    attempt, self.base_delay, self.backoff_factor, self.max_delay
                )
                logger.warning(
                    f"[LLM-stream] [{get_trace_id()}] retry {attempt + 1}/{self.max_retries}: {e}, "
                    f"wait {delay:.1f}s"
                )
                await asyncio.sleep(delay)

        if self.circuit_breaker:
            await self.circuit_breaker.record_failure()
        raise LLMServiceError(f"LLM 流式调用失败（已重试 {self.max_retries} 次），请稍后重试")

    async def _admit_attempt(self, payload: dict, user_id: str | None) -> None:
        """Quota + shared provider token-bucket admission before every HTTP attempt.

        Outside industrial mode admission is a no-op. In industrial mode every
        failure is fail-closed: no identity, no quota backend, or no shared
        bucket means the provider request is not sent.
        """
        from core.industrial import industrial_enabled

        if user_id:

            def _check_quota() -> dict[str, Any]:
                from core.token_quota import get_quota_manager

                return get_quota_manager().check_quota(user_id)

            try:
                quota = await asyncio.to_thread(_check_quota)
            except Exception as exc:
                if industrial_enabled():
                    raise LLMServiceError("Token Quota 不可用，已拒绝 Provider 请求") from exc
            else:
                if not quota.get("allowed", False):
                    raise LLMServiceError(
                        f"Token Quota 超限: {quota.get('reason', 'quota unavailable')}"
                    )

        if not industrial_enabled():
            return

        from llm.admission import (
            LLMAdmissionRejected,
            LLMAdmissionUnavailable,
            admit_provider_attempt,
            estimate_request_tokens,
        )

        try:
            await admit_provider_attempt(
                base_url=self.base_url,
                model=self.model,
                user_id=user_id,
                estimated_tokens=estimate_request_tokens(
                    payload.get("messages", []), int(payload.get("max_tokens", LLM_MAX_TOKENS))
                ),
            )
        except LLMAdmissionRejected as exc:
            retry = f"，Retry-After={exc.retry_after}s" if exc.retry_after is not None else ""
            raise LLMServiceError(f"LLM 请求被限流（{exc.reason}{retry}）") from exc
        except LLMAdmissionUnavailable as exc:
            raise LLMServiceError("LLM 准入服务不可用，已拒绝 Provider 请求") from exc
