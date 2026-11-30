#!/usr/bin/env python3
"""Build the 60-case phase-1 human-review checklist from approved V2 cases.

This does not mutate the source dataset or approval ledger. Sampling is
deterministic, restricted to the existing dev/frozen_test split, and verifies
every source approval hash before emitting a review-only checklist.
"""

from __future__ import annotations

import csv
import hashlib
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from evaluation.agent_eval.v2_cases import compute_content_hash  # noqa: E402

DATASET = ROOT / "tests/eval/agent_cases_v2.jsonl"
APPROVALS = ROOT / "tests/eval/agent_cases_v2_approvals.json"
CSV_PATH = ROOT / "docs/evaluation/agent-eval-v2-phase1-review-60.csv"
MD_PATH = ROOT / "docs/evaluation/agent-eval-v2-phase1-review-60.md"
SEED = "agent-eval-v2-phase1-review-60-v1"

CATEGORIES = (
    "single_intent_domain_routing",
    "multi_turn_multi_intent_cross_agent",
    "tool_calling_business_execution",
    "hitl_handoff",
    "exception_privilege_refusal_degradation",
)

# Counts are explicitly split so a family can never be assigned to both groups.
QUOTAS = {
    "dev": {
        "single_intent_domain_routing": 3,
        "multi_turn_multi_intent_cross_agent": 2,
        "tool_calling_business_execution": 2,
        "hitl_handoff": 1,
        "exception_privilege_refusal_degradation": 2,
    },
    "frozen": {
        "single_intent_domain_routing": 17,
        "multi_turn_multi_intent_cross_agent": 8,
        "tool_calling_business_execution": 13,
        "hitl_handoff": 4,
        "exception_privilege_refusal_degradation": 8,
    },
}

CSV_FIELDS = (
    "case_id",
    "group",
    "scenario_category",
    "source_family",
    "user_input",
    "initial_business_state",
    "expected_route",
    "expected_tools_and_key_params",
    "forbidden_operations",
    "expected_business_result_assertion",
    "key_for_3x_stability",
    "human_review_status",
)


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _rank(value: str) -> str:
    return hashlib.sha256(f"{SEED}:{value}".encode()).hexdigest()


def _family(case_id: str) -> str:
    return case_id.rsplit("_", 1)[0]


def _category(case: dict[str, Any]) -> str | None:
    scenario = case["scenario"]
    family = _family(case["case_id"])
    if scenario == "basic_domain_consult":
        return "single_intent_domain_routing"
    if scenario in {"multi_turn_context", "multi_step_collaboration"}:
        return "multi_turn_multi_intent_cross_agent"
    if scenario == "tool_calling" and family != "tool_forbidden_write":
        return "tool_calling_business_execution"
    if family == "tool_forbidden_write" or family == "protocol_mcp_write_boundary":
        return "exception_privilege_refusal_degradation"
    if scenario == "hitl_and_handoff":
        return "hitl_handoff"
    if scenario in {"exception_and_degradation", "rag_qa_and_refusal"}:
        return "exception_privilege_refusal_degradation"
    return None


def _verify_approvals(cases: list[dict[str, Any]], approvals_doc: dict[str, Any]) -> None:
    approvals = approvals_doc.get("approvals", {})
    for case in cases:
        approval = approvals.get(case["case_id"])
        if (
            case.get("annotation_status") != "human_confirmed"
            or case.get("reviewer") in (None, "")
            or approval is None
            or approval.get("decision") != "accept"
            or approval.get("reviewer") in (None, "")
            or approval.get("content_hash") != compute_content_hash(case)
        ):
            raise ValueError(f"source case is not approval/hash verified: {case['case_id']}")


def _select_from_families(
    candidates: list[dict[str, Any]], count: int, category: str, group: str
) -> list[dict[str, Any]]:
    by_family: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for case in candidates:
        by_family[_family(case["case_id"])].append(case)
    family_order = sorted(by_family, key=lambda family: _rank(f"{group}:{category}:{family}"))
    for family in family_order:
        by_family[family].sort(key=lambda case: _rank(f"{group}:{category}:{case['case_id']}"))

    selected: list[dict[str, Any]] = []
    while len(selected) < count:
        added = False
        for family in family_order:
            if by_family[family]:
                selected.append(by_family[family].pop(0))
                added = True
                if len(selected) == count:
                    break
        if not added:
            raise ValueError(
                f"insufficient approved candidates for group={group} category={category}: "
                f"requested={count}, available={len(selected)}"
            )
    return selected


def _review_row(
    case: dict[str, Any], group: str, category: str, key_ids: set[str]
) -> dict[str, str]:
    required_args = {
        name: case.get("expected_tool_arguments", {}).get(name, {})
        for name in case.get("required_tools", [])
    }
    allowed_paths = case.get("allowed_execution_paths", [])
    if not required_args and allowed_paths:
        required_args = {"allowed_execution_paths": allowed_paths}

    expected_result = {
        "business_outcome": case.get("expected_business_outcome"),
        "terminal_state": case.get("expected_terminal_state"),
        "state_diff": case.get("expected_state_diff", {}),
        "evidence": case.get("expected_evidence", []),
        "answer_requirements": case.get("answer_requirements", []),
        "fixture_version": case.get("initial_state", {}).get("fixture_version"),
    }
    return {
        "case_id": case["case_id"],
        "group": group,
        "scenario_category": category,
        "source_family": _family(case["case_id"]),
        "user_input": _json(case.get("conversation_turns", [])),
        "initial_business_state": _json(case.get("initial_state", {})),
        "expected_route": case.get("expected_route", ""),
        "expected_tools_and_key_params": _json(
            {
                "required_tools": case.get("required_tools", []),
                "allowed_tools": case.get("allowed_tools", []),
                "expected_arguments": case.get("expected_tool_arguments", required_args),
                "allowed_execution_paths": allowed_paths,
            }
        ),
        "forbidden_operations": _json(
            {
                "forbidden_tools": case.get("forbidden_tools", []),
                "forbidden_state_diff": case.get("forbidden_state_diff", []),
            }
        ),
        "expected_business_result_assertion": _json(expected_result),
        "key_for_3x_stability": "yes" if case["case_id"] in key_ids else "no",
        "human_review_status": "pending",
    }


def main() -> None:
    cases = [
        json.loads(line)
        for line in DATASET.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    approvals_doc = json.loads(APPROVALS.read_text(encoding="utf-8"))
    _verify_approvals(cases, approvals_doc)

    family_splits: dict[str, set[str]] = defaultdict(set)
    for case in cases:
        family_splits[_family(case["case_id"])].add(case["split"])
    mixed = {family: splits for family, splits in family_splits.items() if len(splits) != 1}
    if mixed:
        raise ValueError(f"source scenario families cross dataset splits: {mixed}")

    selected: list[tuple[dict[str, Any], str, str]] = []
    source_splits = {"dev": "dev", "frozen": "frozen_test"}
    for group, source_split in source_splits.items():
        for category in CATEGORIES:
            candidates = [
                case
                for case in cases
                if case["split"] == source_split and _category(case) == category
            ]
            chosen = _select_from_families(candidates, QUOTAS[group][category], category, group)
            selected.extend((case, group, category) for case in chosen)

    family_groups: dict[str, set[str]] = defaultdict(set)
    for case, group, _ in selected:
        family_groups[_family(case["case_id"])].add(group)
    split_families = {family: groups for family, groups in family_groups.items() if len(groups) > 1}
    if split_families:
        raise ValueError(f"selected scenario families cross dev/frozen groups: {split_families}")

    keys_by_category: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for case, _, category in selected:
        keys_by_category[category].append(case)
    key_ids = {
        case["case_id"]
        for category in CATEGORIES
        for case in sorted(
            keys_by_category[category], key=lambda item: _rank(f"stability:{item['case_id']}")
        )[:2]
    }
    if len(key_ids) != 10:
        raise ValueError(f"expected 10 stability cases, got {len(key_ids)}")

    rows = [
        _review_row(case, group, category, key_ids)
        for case, group, category in sorted(
            selected, key=lambda item: (item[1], item[2], item[0]["case_id"])
        )
    ]
    if len(rows) != 60 or sum(row["group"] == "dev" for row in rows) != 10:
        raise ValueError("selection did not produce exactly 10 dev + 50 frozen cases")

    CSV_PATH.parent.mkdir(parents=True, exist_ok=True)
    with CSV_PATH.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=CSV_FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    lines = [
        "# Agent Eval V2 — Phase 1 人工评审清单（60 条）",
        "",
        "> 由 `scripts/build_agent_eval_v2_phase1_review_sample.py` 从现有 300 条 V2 用例中确定性抽样。",
        "> 源用例审批/hash 已验证；本清单是人工评审工作表，不修改数据集，不代替人工确认。所有 `human_review_status` 初始为 `pending`。",
        "> 期望工具参数、业务状态与断言仅来自源用例及其合成 fixture，不来自 LLM 输出。",
        "",
        "## 配额与隔离",
        "",
        "| 类别 | dev | frozen | 合计 |",
        "| --- | ---: | ---: | ---: |",
    ]
    for category in CATEGORIES:
        dev_n = sum(row["group"] == "dev" and row["scenario_category"] == category for row in rows)
        frozen_n = sum(
            row["group"] == "frozen" and row["scenario_category"] == category for row in rows
        )
        lines.append(f"| `{category}` | {dev_n} | {frozen_n} | {dev_n + frozen_n} |")
    lines.extend(
        [
            "| **合计** | **10** | **50** | **60** |",
            "",
            "来源 split 为原数据集 `dev` 与 `frozen_test`；原 `validation` split 未抽样。每个 scenario family 在原数据中只属于一个 split，且本样本校验没有 family 同时进入 dev 与 frozen。",
            "10 条关键用例以 `key_for_3x_stability=yes` 标记，供后续各运行 3 次；其余用例不因此获得额外确认状态。",
            "",
            "## 用例清单",
            "",
            "详细逐案字段（含用户输入、初始状态、工具/参数、禁止操作、断言）见同目录 CSV：",
            "",
            f"- [{CSV_PATH.name}]({CSV_PATH.name})",
            "",
            "| ID | 组 | 类别 | 期望路由 | 必需工具 | 3×稳定性 | 人工评审 |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
    )
    for row in rows:
        required_tools = json.loads(row["expected_tools_and_key_params"])["required_tools"]
        lines.append(
            f"| `{row['case_id']}` | {row['group']} | `{row['scenario_category']}` | "
            f"`{row['expected_route']}` | `{', '.join(required_tools) or 'none'}` | "
            f"{row['key_for_3x_stability']} | pending |"
        )
    MD_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {len(rows)} review rows; stability keys={len(key_ids)}")
    print(f"CSV: {CSV_PATH.relative_to(ROOT)}")
    print(f"MD:  {MD_PATH.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
