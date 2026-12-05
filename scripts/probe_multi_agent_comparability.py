#!/usr/bin/env python3
"""Probe whether a fair Single-vs-Multi-Agent baseline exists in this codebase.

It records the actual mechanism: ``AGENT_EXECUTION_MODE`` selects inline vs
queued dispatch, not single vs multi agent; collaboration mode is chosen by the
orchestrator from routing complexity/domain. No paired switch exists.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def _mode_resolution() -> dict:
    probe = (
        "import dotenv;dotenv.load_dotenv=lambda *a,**k:False;"
        "from core.config import AGENT_EXECUTION_MODE as M, AGENT_RUN_DISPATCH as D;"
        "print(M, D)"
    )
    proc = subprocess.run(
        [sys.executable, "-W", "ignore", "-c", probe],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )
    return {"stdout": proc.stdout.strip(), "stderr_tail": proc.stderr.strip().splitlines()[-3:]}


def _select(query: str, complexity: int, query_type: str, fast_path: bool, agent: str) -> str:
    from collaboration.orchestrator import CollaborationOrchestrator
    from core.message_bus import MessageBus
    from core.shared_blackboard import SharedBlackboard

    orchestrator = CollaborationOrchestrator(MessageBus(), SharedBlackboard())
    routing = SimpleNamespace(
        complexity=complexity,
        query_type=query_type,
        agent_name=agent,
        fast_path=fast_path,
    )
    return orchestrator.select_mode_name(routing, {"customer_query": query})


def main() -> int:
    samples = [
        {
            "query": "你好",
            "complexity": 5,
            "query_type": "greeting",
            "fast_path": True,
            "agent": "general_agent",
        },
        {
            "query": "查一下订单状态",
            "complexity": 30,
            "query_type": "order_status",
            "fast_path": False,
            "agent": "billing_agent",
        },
        {
            "query": "订单退款问题，产品成分也要看，还要技术支持",
            "complexity": 85,
            "query_type": "complaint",
            "fast_path": False,
            "agent": "complaint_agent",
        },
        {
            "query": "投诉你们的产品，退款也不处理，使用还出问题",
            "complexity": 90,
            "query_type": "complaint",
            "fast_path": False,
            "agent": "complaint_agent",
        },
    ]
    selected = [
        {
            "query": sample["query"],
            "complexity": sample["complexity"],
            "query_type": sample["query_type"],
            "fast_path": sample["fast_path"],
            "selected_mode": _select(**sample),
        }
        for sample in samples
    ]
    report = {
        "schema": "multi-agent-comparability-probe/v1",
        "execution_mode_resolution": _mode_resolution(),
        "mode_selection_samples": selected,
        "distinct_modes_observed": sorted({row["selected_mode"] for row in selected}),
        "conclusion": (
            "AGENT_EXECUTION_MODE is inline|queued (dispatch), not single|multi. "
            "Collaboration mode is selected from routing complexity/domain. "
            "There is no existing paired single/multi switch, so a fair paired "
            "ablation would require monkeypatching select_mode_name, which changes "
            "the orchestration under test. Recorded as not comparable with the "
            "current mechanism."
        ),
        "evidence": {
            "execution_mode_contract": "tests/unit/test_execution_mode_contract.py",
            "orchestrator": "collaboration/orchestrator.py::select_mode_name",
            "graph_edge": "core/graph_builder.py:628",
        },
    }
    out = (
        PROJECT_ROOT / "artifacts/final-governance-20261205/recheck/ablation/multi-agent-probe.json"
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
