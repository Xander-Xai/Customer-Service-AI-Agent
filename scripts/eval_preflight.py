#!/usr/bin/env python3
"""Lightweight preflight for Agent Eval V2 / RAG Eval.

This is deliberately small: it answers "is the environment able to run the
formal evaluation *now*?" before any long batch starts. It does not benchmark
model quality and does not replace the capability matrix
(``scripts/probe_model_capabilities.py``).

Checks
------
- Python and required imports.
- Git SHA / dirty state.
- Provider, model, base URL and credential **presence** (never the value).
- Proxy reachability when ``LLM_HTTPX_TRUST_ENV`` is enabled.
- One real chat completion and one real function-calling completion.
- Embedding / reranker credential separation (presence + host match).
- Optional PostgreSQL / Redis / Qdrant reachability.
- Dataset hash, frozen manifest, selected count and annotation status.

Exit codes: 0 = ready, 1 = blocking failure, 2 = usage/configuration error.
No credential value is ever printed or written to the report.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import importlib.util
import json
import os
import socket
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from evaluation.agent_eval.provider_env import (  # noqa: E402
    credential_presence,
    load_provider_env,
)
from evaluation.agent_eval.v2_cases import load_v2_dataset  # noqa: E402

DEFAULT_MANIFEST = _PROJECT_ROOT / "docs" / "evaluation" / "agent-eval-v2-phase1-review-60.csv"
AUTHORIZATION_ENV = "AGENT_EVAL_REAL_PROVIDER_AUTHORIZED"
PROFILE_DEFAULT_BASE_URL = {"D_minimax": "https://api.minimaxi.com/v1"}
_FROZEN_GROUPS = {"frozen", "frozen_test"}

PASS = "PASS"
FAIL = "FAIL"
WARN = "WARN"
SKIP = "SKIP"


def _env_flag(value: str | None) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def _host(url: str) -> str:
    try:
        return (urlparse(url).hostname or "").lower()
    except Exception:
        return ""


def _git_sha() -> str | None:
    try:
        from core.code_provenance import commit_sha

        return commit_sha()
    except Exception:
        return None


def _git_dirty() -> bool | None:
    try:
        from core.code_provenance import is_dirty

        return bool(is_dirty())
    except Exception:
        return None


def _profile_models(profile: str) -> dict[str, str]:
    """Load MODEL_PROFILES from the eval entry point (single source of truth)."""
    path = _PROJECT_ROOT / "scripts" / "evaluate_agent_v2.py"
    spec = importlib.util.spec_from_file_location("_eval_v2_profiles", path)
    if spec is None or spec.loader is None:
        raise SystemExit(f"cannot load profiles from {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return dict(module.MODEL_PROFILES[profile])


def _credential_for(profile: str, env: dict[str, str]) -> tuple[str, str | None]:
    if profile == "D_minimax":
        return "MINIMAX_API_KEY", env.get("MINIMAX_API_KEY")
    for name in (
        "SILICONFLOW_API_KEY",
        "AGENT_EVAL_REAL_PROVIDER_API_KEY",
        "OPENAI_API_KEY",
    ):
        if env.get(name):
            return name, env[name]
    return "SILICONFLOW_API_KEY", None


def _manifest_ids(path: Path) -> list[str]:
    import csv

    if not path.exists():
        raise SystemExit(f"manifest not found: {path}")
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    ids = [
        str(row.get("case_id") or "").strip()
        for row in rows
        if str(row.get("group") or "").strip() in _FROZEN_GROUPS
    ]
    ids = [case_id for case_id in ids if case_id]
    if not ids:
        raise SystemExit(f"manifest has no frozen cases: {path}")
    return ids


def _tcp_check(url: str | None, default_port: int) -> dict[str, Any]:
    if not url:
        return {"status": SKIP, "detail": "not configured"}
    parsed = urlparse(url if "://" in url else f"//{url}")
    host = parsed.hostname
    port = parsed.port or default_port
    if not host:
        return {"status": SKIP, "detail": "unparseable URL"}
    try:
        with socket.create_connection((host, port), timeout=2.0):
            return {"status": PASS, "detail": f"{host}:{port} reachable"}
    except OSError as exc:
        return {"status": WARN, "detail": f"{host}:{port} unreachable ({type(exc).__name__})"}


def _dataset_checks(args: argparse.Namespace) -> tuple[dict[str, Any], list[str]]:
    dataset = load_v2_dataset(Path(args.dataset))
    cases = [case for case in dataset.cases if case.split == args.split]
    manifest_path = Path(args.manifest)
    ids = _manifest_ids(manifest_path)
    by_id = {case.case_id: case for case in cases}
    missing = [case_id for case_id in ids if case_id not in by_id]
    selected = [by_id[case_id] for case_id in ids if case_id in by_id]
    not_confirmed = [case.case_id for case in selected if not case.is_human_confirmed]
    allow_unreviewed = bool(getattr(args, "allow_unreviewed_diagnostic", False))
    families: dict[str, int] = {}
    for case in selected:
        families[case.scenario] = families.get(case.scenario, 0) + 1
    facts = {
        "path": str(Path(args.dataset)),
        "sha256": dataset.dataset_hash,
        "split": args.split,
        "split_cases": len(cases),
        "manifest_path": str(manifest_path),
        "manifest_sha256": hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
        "manifest_cases": len(ids),
        "selected_cases": len(selected),
        "scenario_families": dict(sorted(families.items())),
        "missing": missing,
        "not_human_confirmed": not_confirmed,
    }
    problems: list[str] = []
    if missing:
        problems.append(f"manifest case(s) missing from dataset: {missing}")
    if not_confirmed and not allow_unreviewed:
        problems.append(f"selected case(s) are not human_confirmed: {not_confirmed}")
    facts["diagnostic_unreviewed_allowed"] = allow_unreviewed
    facts["human_confirmed_selected"] = len(selected) - len(not_confirmed)
    if len(selected) != len(ids):
        problems.append(f"selected {len(selected)} of {len(ids)} manifest case(s)")
    return facts, problems


async def _chat_probe(
    base_url: str,
    api_key: str,
    model: str,
    *,
    trust_env: bool,
    timeout: float,
    extra_body: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    import httpx

    url = base_url.rstrip("/") + "/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    tools = [
        {
            "type": "function",
            "function": {
                "name": "query_order",
                "description": "Look up one order by id.",
                "parameters": {
                    "type": "object",
                    "properties": {"order_id": {"type": "string"}},
                    "required": ["order_id"],
                },
            },
        }
    ]
    chat_body = {
        "model": model,
        "messages": [{"role": "user", "content": "只回复两个字：可用"}],
        "max_tokens": 16,
        "temperature": 0,
        **dict(extra_body or {}),
    }
    tool_body = {
        "model": model,
        "messages": [{"role": "user", "content": "查询订单 ORD20260101001 的状态"}],
        "tools": tools,
        "tool_choice": "auto",
        "max_tokens": 128,
        "temperature": 0,
        **dict(extra_body or {}),
    }
    result: dict[str, Any] = {}
    tool_result: dict[str, Any] = {}
    async with httpx.AsyncClient(trust_env=trust_env, timeout=timeout) as client:
        try:
            response = await client.post(url, headers=headers, json=chat_body)
            content = ""
            if response.status_code == 200:
                payload = response.json()
                content = str(
                    ((payload.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
                )
            result = {
                "status": PASS if response.status_code == 200 and content.strip() else FAIL,
                "http_status": response.status_code,
                "content_present": bool(content.strip()),
            }
        except Exception as exc:  # noqa: BLE001 - failure is the preflight result
            result = {"status": FAIL, "error": type(exc).__name__, "detail": str(exc)[:300]}

        try:
            response = await client.post(url, headers=headers, json=tool_body)
            tool_calls: list[Any] = []
            if response.status_code == 200:
                payload = response.json()
                message = (payload.get("choices") or [{}])[0].get("message") or {}
                tool_calls = list(message.get("tool_calls") or [])
            tool_result = {
                "status": PASS if response.status_code == 200 and tool_calls else FAIL,
                "http_status": response.status_code,
                "tool_calls_present": bool(tool_calls),
            }
        except Exception as exc:  # noqa: BLE001
            tool_result = {
                "status": FAIL,
                "error": type(exc).__name__,
                "detail": str(exc)[:300],
            }
    return result, tool_result


def _check_imports() -> dict[str, Any]:
    missing = []
    for name in ("httpx", "sqlalchemy", "langgraph", "pytest", "redis"):
        try:
            __import__(name)
        except Exception:
            missing.append(name)
    return {
        "status": PASS if not missing else FAIL,
        "detail": "required imports available" if not missing else f"missing: {missing}",
    }


async def _run(args: argparse.Namespace) -> dict[str, Any]:
    loaded = load_provider_env()
    env = dict(os.environ)
    checks: dict[str, Any] = {}

    checks["python"] = {
        "status": PASS if (3, 10) <= sys.version_info[:2] <= (3, 12) else FAIL,
        "detail": f"{sys.version.split()[0]}",
    }
    checks["imports"] = _check_imports()
    checks["code"] = {"sha": _git_sha(), "dirty": _git_dirty()}

    profile = _profile_models(args.profile)
    model = args.model or profile["domain_agent"]
    base_url = (
        args.base_url
        or env.get("AGENT_EVAL_REAL_PROVIDER_BASE_URL")
        or PROFILE_DEFAULT_BASE_URL.get(args.profile)
        or "https://api.siliconflow.cn/v1"
    ).strip()
    key_env, api_key = _credential_for(args.profile, env)
    llm_host = _host(base_url)
    expected_host = "api.minimaxi.com" if args.profile == "D_minimax" else None
    host_ok = expected_host is None or llm_host == expected_host
    checks["provider"] = {
        "status": PASS if api_key and host_ok else FAIL,
        "profile": args.profile,
        "model": model,
        "base_url_host": llm_host,
        "credential_env": key_env,
        "credential_present": bool(api_key),
        "host_matches_profile": host_ok,
    }

    trust_env = _env_flag(env.get("LLM_HTTPX_TRUST_ENV"))
    proxy_url = env.get("HTTPS_PROXY") or env.get("HTTP_PROXY") or env.get("ALL_PROXY")
    proxy_check = {"status": SKIP, "detail": "no proxy configured"}
    if trust_env and proxy_url:
        parsed = urlparse(proxy_url)
        try:
            with socket.create_connection(
                (parsed.hostname or "127.0.0.1", parsed.port or 1080), timeout=2.0
            ):
                proxy_check = {"status": PASS, "detail": "proxy reachable"}
        except OSError as exc:
            proxy_check = {"status": FAIL, "detail": f"proxy unreachable ({type(exc).__name__})"}
    checks["proxy"] = {
        "status": proxy_check["status"],
        "trust_env": trust_env,
        "detail": proxy_check["detail"],
        "proxy_configured": bool(proxy_url),
    }

    embedding_host = _host(env.get("EMBEDDING_BASE_URL", ""))
    reranker_host = _host(env.get("RERANKER_BASE_URL", ""))
    presence = credential_presence()
    checks["rag_credentials"] = {
        "status": WARN
        if not (presence.get("EMBEDDING_API_KEY") and presence.get("RERANKER_API_KEY"))
        else PASS,
        "embedding_present": bool(presence.get("EMBEDDING_API_KEY")),
        "reranker_present": bool(presence.get("RERANKER_API_KEY")),
        "embedding_host": embedding_host or None,
        "reranker_host": reranker_host or None,
        "note": "presence/host only; no RAG document is fetched by this preflight",
    }

    checks["infra"] = {
        "postgres": _tcp_check(env.get("DATABASE_URL"), 5432),
        "redis": _tcp_check(env.get("REDIS_URL"), 6379),
        "qdrant": _tcp_check(env.get("QDRANT_URL"), 6333),
    }

    try:
        dataset_facts, dataset_problems = _dataset_checks(args)
        dataset_status = PASS
        if dataset_problems:
            dataset_status = FAIL
        elif dataset_facts.get("diagnostic_unreviewed_allowed") and dataset_facts.get(
            "not_human_confirmed"
        ):
            dataset_status = WARN
        checks["dataset"] = {
            "status": dataset_status,
            "facts": dataset_facts,
            "problems": dataset_problems,
            "mode": (
                "diagnostic_unreviewed"
                if dataset_facts.get("diagnostic_unreviewed_allowed")
                and dataset_facts.get("not_human_confirmed")
                else "formal_human_confirmed"
            ),
        }
    except SystemExit as exc:
        checks["dataset"] = {"status": FAIL, "problems": [str(exc)]}

    authorized = bool(args.i_authorize_external_calls and _env_flag(env.get(AUTHORIZATION_ENV)))
    if args.offline:
        checks["chat_api"] = {"status": SKIP, "detail": "--offline"}
        checks["function_calling"] = {"status": SKIP, "detail": "--offline"}
    elif not (authorized and api_key):
        checks["chat_api"] = {
            "status": FAIL,
            "detail": "not authorized or no credential; formal eval would be NOT_MEASURED",
        }
        checks["function_calling"] = {"status": SKIP, "detail": "chat preconditions failed"}
    else:
        # MiniMax keeps the answer in ``reasoning_content`` unless requested
        # minimally; an empty ``content`` here is a provider-contract detail,
        # not a dead endpoint. Mirror the runtime client's parameter.
        extra_body = {"reasoning_effort": "minimal"} if args.profile == "D_minimax" else {}
        chat, tools = await _chat_probe(
            base_url,
            api_key,
            model,
            trust_env=trust_env,
            timeout=args.timeout,
            extra_body=extra_body,
        )
        checks["chat_api"] = chat
        checks["function_calling"] = tools

    blocking = []
    for name, value in checks.items():
        if isinstance(value, dict) and value.get("status") == FAIL:
            blocking.append(name)
    if args.require_infra:
        for name, value in checks["infra"].items():
            if value.get("status") != PASS:
                blocking.append(f"infra.{name}")

    ready = not blocking
    return {
        "schema_version": "eval-preflight/v1",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "ready": ready,
        "blocking": sorted(set(blocking)),
        "loaded_provider_env": len(loaded),
        "checks": checks,
        "disclaimer": (
            "preflight proves connectivity/configuration only; it is not a model "
            "quality result and never substitutes for the evaluation run"
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Agent Eval V2 lightweight preflight")
    parser.add_argument("--profile", default="A_baseline")
    parser.add_argument("--model", default=None)
    parser.add_argument("--base-url", default=None)
    parser.add_argument("--dataset", default=str(_PROJECT_ROOT / "tests/eval/agent_cases_v2.jsonl"))
    parser.add_argument("--split", default="frozen_test")
    parser.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
    parser.add_argument("--timeout", type=float, default=30.0)
    parser.add_argument("--require-infra", action="store_true")
    parser.add_argument(
        "--offline",
        action="store_true",
        help="skip the real provider call (report is NOT a formal preflight)",
    )
    parser.add_argument("--out", default=None)
    parser.add_argument(
        "--allow-unreviewed-diagnostic",
        action="store_true",
        help=(
            "allow a diagnostic run on cases whose provenance is not human-confirmed; "
            "the report is explicitly marked diagnostic-only and formal metrics stay NOT_MEASURED"
        ),
    )
    parser.add_argument("--i-authorize-external-calls", action="store_true")
    args = parser.parse_args(argv)

    report = asyncio.run(_run(args))
    out = Path(
        args.out
        or f"artifacts/eval/preflight/{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}/report.json"
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Eval preflight: {'READY' if report['ready'] else 'BLOCKED'}")
    for name, value in report["checks"].items():
        if not isinstance(value, dict):
            continue
        print(f"  {name:18} {str(value.get('status', '')):5} {value.get('detail', '')}")
    if report["blocking"]:
        print(f"  blocking: {report['blocking']}")
    print(f"  evidence: {out}")
    if args.offline and report["ready"]:
        print("  NOTE: --offline skips the required real chat/function-call probes.")
    return 0 if report["ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
