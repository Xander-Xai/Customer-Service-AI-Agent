#!/usr/bin/env python3
"""Minimal, test-level fair single-vs-multi-agent baseline (2026-12-07).

The production graph chooses the collaboration mode from routing complexity.
There is no product switch that holds model/tools/permissions constant while
toggling single vs multi. Changing production orchestration is out of scope, so
this script does the **minimal test-level** thing: it monkeypatches the
orchestrator's private mode selector so the *same* task, model, tools and
fixtures run once as a single routed specialist (``sequential``) and once as a
supervisor/worker decomposition (``hierarchical``). It changes no production
code and rebuilds the container per trial as the eval harness already does.

Quality is the real ``BusinessOracle`` verdict; tokens and latency come from the
recorded trajectory. Model: SiliconFlow Qwen3-8B (MiniMax was out of balance at
measurement time). This is a small diagnostic, not a powered experiment.
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
import os
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from evaluation.agent_eval.provider_env import load_provider_env  # noqa: E402
from evaluation.agent_eval.v2_cases import load_v2_dataset  # noqa: E402
from evaluation.agent_eval.v2_env import EvaluationEnvironment  # noqa: E402
from evaluation.agent_eval.v2_oracle import BusinessOracle  # noqa: E402

DEFAULT_DATASET = REPO_ROOT / "tests/eval/agent_cases_independent_20261206.corrected-v2.jsonl"
DEFAULT_OUTPUT = (
    REPO_ROOT
    / "artifacts"
    / "final-governance-20261205"
    / "recheck"
    / "multi-agent-baseline"
    / "report.json"
)
DEFAULT_CASES = [
    "indep_cross_domain_069",
    "indep_cross_domain_071",
    "indep_cross_domain_073",
    "indep_cross_domain_074",
]


def _load_eval_module():
    path = REPO_ROOT / "scripts" / "evaluate_agent_v2.py"
    spec = importlib.util.spec_from_file_location("_eval_v2_for_multi_agent", path)
    if spec is None or spec.loader is None:
        raise SystemExit(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _make_forced_selector(force: str):
    import collaboration.orchestrator as orch

    original = orch.CollaborationOrchestrator._select_mode

    def patched(self, routing_result, state):
        mode, ctx = original(self, routing_result, state)
        query = str(state.get("customer_query") or "")
        if force == "single":
            # One tool-capable agent (ReAct) handles the whole task. This is the
            # strongest single-agent baseline the current architecture offers.
            return "react", {"primary_agent": routing_result.agent_name}
        if force == "multi":
            sub_tasks: dict[str, str] = {}
            primary = routing_result.agent_name
            if orch._has_keywords(query, orch._PRODUCT_KEYWORDS):
                sub_tasks["product_agent"] = query
            if orch._has_keywords(query, orch._BILLING_KEYWORDS):
                sub_tasks["billing_agent"] = f"[辅助] 核对订单/金额：{query}"
            if orch._has_keywords(query, orch._TECH_KEYWORDS):
                sub_tasks["tech_agent"] = f"[辅助] 使用/安全：{query}"
            if primary not in sub_tasks:
                sub_tasks[primary] = query
            if len(sub_tasks) < 2:
                sub_tasks["general_agent"] = f"[辅助] {query}"
            return "hierarchical", {"coordinator": "general_agent", "sub_tasks": sub_tasks}
        return mode, ctx

    return original, patched, orch


async def main_async(args) -> dict:
    load_provider_env()
    os.environ.setdefault("LLM_HTTPX_TRUST_ENV", "true")

    ev = _load_eval_module()
    profile_name = args.profile
    profile = ev.MODEL_PROFILES[profile_name]
    api_key = os.environ.get("SILICONFLOW_API_KEY") or os.environ.get("OPENAI_API_KEY") or ""
    base_url = args.base_url

    dataset = load_v2_dataset(str(Path(args.dataset)))
    by_id = {case.case_id: case for case in dataset.cases}
    cases = [by_id[cid] for cid in args.cases if cid in by_id]
    missing = [cid for cid in args.cases if cid not in by_id]
    if missing:
        raise SystemExit(f"missing case ids: {missing}")

    environment = EvaluationEnvironment(mode="REAL_API_SYNTHETIC_ENV")
    oracle = BusinessOracle(environment)
    rows: list[dict] = []

    original_selector = None
    orch_module = None
    try:
        for force in ("single", "multi"):
            original_selector, patched, orch_module = _make_forced_selector(force)
            orch_module.CollaborationOrchestrator._select_mode = patched
            harness = ev.V2Harness(
                api_key=api_key,
                base_url=base_url,
                profile=profile,
                environment=environment,
                thread_prefix=f"ma-baseline-{force}",
            )
            for case in cases:
                trajectory = await harness.run_case(case, trial=1)
                verdict = oracle.score(case, trajectory)
                usage = trajectory.provider_usage or {}
                rows.append(
                    {
                        "mode": force,
                        "case_id": case.case_id,
                        "passed": bool(verdict.passed),
                        "business_completed": bool(verdict.business_completed),
                        "failed_checks": [c.check for c in verdict.failed_checks],
                        "agents_used": list(trajectory.agents_used),
                        "agent_count": len(trajectory.agents_used),
                        "input_tokens": int(usage.get("input_tokens") or 0),
                        "output_tokens": int(usage.get("output_tokens") or 0),
                        "elapsed_ms": round(float(trajectory.elapsed_ms or 0.0), 1),
                        "terminal_state": trajectory.terminal_state,
                        "response_chars": len(trajectory.response or ""),
                        "response_excerpt": (trajectory.response or "")[:300],
                        "provider_usage": usage,
                        "error": trajectory.error,
                    }
                )
    finally:
        if original_selector is not None and orch_module is not None:
            orch_module.CollaborationOrchestrator._select_mode = original_selector

    def _agg(mode: str) -> dict:
        subset = [r for r in rows if r["mode"] == mode]
        n = len(subset)
        return {
            "cases": n,
            "passed": sum(1 for r in subset if r["passed"]),
            "business_completed": sum(1 for r in subset if r["business_completed"]),
            "mean_agents_used": round(sum(r["agent_count"] for r in subset) / n, 2) if n else 0,
            "total_input_tokens": sum(r["input_tokens"] for r in subset),
            "total_output_tokens": sum(r["output_tokens"] for r in subset),
            "mean_input_tokens": round(sum(r["input_tokens"] for r in subset) / n, 1) if n else 0,
            "mean_latency_ms": round(sum(r["elapsed_ms"] for r in subset) / n, 1) if n else 0,
        }

    return {
        "schema_version": "multi-agent-baseline/v1",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "model": profile["domain_agent"],
        "provider": "siliconflow",
        "environment": "REAL_API_SYNTHETIC_ENV / fixture ERP / local host",
        "scope": "minimal test-level fair baseline; production orchestration unchanged",
        "note": "MiniMax was unavailable (402 insufficient balance); Qwen3-8B used instead",
        "cases": [c.case_id for c in cases],
        "aggregate": {"single": _agg("single"), "multi": _agg("multi")},
        "rows": rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", default=str(DEFAULT_DATASET))
    parser.add_argument("--cases", nargs="*", default=DEFAULT_CASES)
    parser.add_argument("--profile", default="A_baseline")
    parser.add_argument("--base-url", default="https://api.siliconflow.cn/v1")
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT))
    args = parser.parse_args()
    report = asyncio.run(main_async(args))
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["aggregate"], ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
