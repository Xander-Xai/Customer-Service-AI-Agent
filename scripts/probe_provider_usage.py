#!/usr/bin/env python3
"""Probe whether the configured provider reports usage on streamed calls.

Verifies the ``stream_options: {"include_usage": true}`` protocol against the
real provider (MiniMax OpenAI-compatible endpoint) with and without the
option, and records both raw outcomes as evidence. This is the probe that
justified adding ``stream_options`` to ``llm/client.py`` (the 2026-12-03
audit found 242/489 unmetered streaming calls).

Requires ``AGENT_EVAL_REAL_PROVIDER_AUTHORIZED=1`` and
``--i-authorize-external-calls`` (explicit external-call authorization).
Credentials come from ``secrets/provider.env`` (``MINIMAX_API_KEY``).
Set ``LLM_HTTPX_TRUST_ENV=true`` when the environment needs a proxy.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

import httpx  # noqa: E402

from evaluation.agent_eval.provider_env import load_provider_env  # noqa: E402

BASE_URL = "https://api.minimaxi.com/v1"
MODEL = "MiniMax-M3.1-Flash"
OUT = _PROJECT_ROOT / "artifacts/eval/final-20261203/09-usage-probe/evidence.json"


async def probe(base_url: str, api_key: str, model: str, with_stream_options: bool) -> dict:
    payload: dict = {
        "model": model,
        "messages": [{"role": "user", "content": "回复一个字：好"}],
        "stream": True,
        "max_tokens": 16,
        "reasoning_effort": "minimal",
    }
    if with_stream_options:
        payload["stream_options"] = {"include_usage": True}
    started = time.perf_counter()
    status = None
    usage = None
    chunk_count = 0
    error = None
    try:
        async with (
            httpx.AsyncClient(timeout=90) as client,
            client.stream(
                "POST",
                f"{base_url}/chat/completions",
                json=payload,
                headers={"Authorization": f"Bearer {api_key}"},
            ) as resp,
        ):
            status = resp.status_code
            async for line in resp.aiter_lines():
                if not line.startswith("data: ") or line[6:].strip() == "[DONE]":
                    continue
                chunk = json.loads(line[6:])
                chunk_count += 1
                if chunk.get("usage"):
                    usage = chunk["usage"]
    except Exception as exc:  # noqa: BLE001 - probe records failures as evidence
        error = f"{type(exc).__name__}: {exc}"
    return {
        "with_stream_options": with_stream_options,
        "status": status,
        "chunk_count": chunk_count,
        "usage": usage,
        "elapsed_s": round(time.perf_counter() - started, 2),
        "error": error,
    }


async def client_probe(base_url: str, api_key: str, model: str) -> dict:
    """End-to-end check through the production client (post-fix path)."""
    from llm.client import OpenAICompatibleClient
    from llm.usage_scope import collect_usage

    client = OpenAICompatibleClient(api_key=api_key, base_url=base_url, model=model)
    message = type("M", (), {"content": "回复一个字：好", "role": "user"})()
    with collect_usage() as usage:
        async for _part in client.async_invoke_stream([message], timeout=60):
            pass
    return usage.snapshot()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--i-authorize-external-calls", action="store_true")
    parser.add_argument("--base-url", default=BASE_URL)
    parser.add_argument("--model", default=MODEL)
    args = parser.parse_args()

    authorized = os.environ.get("AGENT_EVAL_REAL_PROVIDER_AUTHORIZED") == "1" and (
        args.i_authorize_external_calls
    )
    if not authorized:
        print(
            "BLOCKED: set AGENT_EVAL_REAL_PROVIDER_AUTHORIZED=1 and pass "
            "--i-authorize-external-calls"
        )
        return 2

    load_provider_env()
    api_key = os.environ.get("MINIMAX_API_KEY")
    if not api_key:
        print("BLOCKED: MINIMAX_API_KEY missing from secrets/provider.env")
        return 2

    without = asyncio.run(probe(args.base_url, api_key, args.model, with_stream_options=False))
    with_opt = asyncio.run(probe(args.base_url, api_key, args.model, with_stream_options=True))
    client_snapshot = asyncio.run(client_probe(args.base_url, api_key, args.model))

    payload = {
        "schema_version": "provider-usage-probe/v1",
        "base_url": args.base_url,
        "model": args.model,
        "without_stream_options": without,
        "with_stream_options": with_opt,
        "production_client_stream_usage_snapshot": client_snapshot,
        "conclusion": (
            "provider reports a usage chunk only when stream_options.include_usage is sent; "
            "llm/client.py now sends it, so streamed answers are metered"
            if with_opt["usage"] and not without["usage"]
            else "check the raw outcomes above"
        ),
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
