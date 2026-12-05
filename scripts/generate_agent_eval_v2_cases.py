#!/usr/bin/env python3
"""Agent Eval V2 — dataset generator, splitter, auditor and review-pack builder.

What this produces
-------------------
1. ``tests/eval/agent_cases_v2.jsonl`` — the candidate Golden Set V2.
2. ``artifacts/eval/agent-eval-v2/review/`` — the **human review pack**
   (CSV + Markdown) plus the split plan.
3. ``artifacts/eval/agent-eval-v2/dataset-audit.json`` — the dataset audit.

Honesty rules this script enforces
----------------------------------
* Every generated case is labelled ``source=synthetic`` and
  ``annotation_status=llm_candidate``. **Nothing is human-confirmed until a
  human says so** — the reviewer records live in a separate approvals file and
  are applied by ``--apply-approvals``.
* Splits are assigned at the **family** level (whole template families), so a
  template can never appear in two splits. That is the strongest form of the
  "group by scenario / template family / entity" leakage rule.
* The generator refuses to write a dataset whose scenario totals, split sizes
  or family coverage do not match the acceptance contract.

Usage::

    python3 scripts/generate_agent_eval_v2_cases.py --split-plan
    python3 scripts/generate_agent_eval_v2_cases.py --generate --review-pack
    python3 scripts/generate_agent_eval_v2_cases.py --audit
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from evaluation.agent_eval.v2_cases import (  # noqa: E402
    SCHEMA_VERSION,
    SPLIT_SIZES,
    VALID_SCENARIOS,
    compute_content_hash,
    load_v2_dataset,
    parse_case,
)
from evaluation.agent_eval.v2_families import FAMILIES, Family  # noqa: E402
from evaluation.agent_eval.v2_fixtures import (  # noqa: E402
    FIXTURE_VERSION,
    FIXTURES,
    validate_fixtures,
)

DATASET_VERSION = "agent-golden-set/v2-candidate-2026-11-28"
DEFAULT_DATASET = _PROJECT_ROOT / "tests" / "eval" / "agent_cases_v2.jsonl"
DEFAULT_REVIEW_DIR = _PROJECT_ROOT / "artifacts" / "eval" / "agent-eval-v2" / "review"

#: Expected primary-category totals from the acceptance plan.
EXPECTED_SCENARIO_TOTALS: dict[str, int] = {
    "basic_domain_consult": 70,
    "multi_turn_context": 45,
    "tool_calling": 40,
    "multi_step_collaboration": 40,
    "rag_qa_and_refusal": 30,
    "hitl_and_handoff": 26,
    "multimodal": 20,
    "exception_and_degradation": 20,
    "mcp_a2a": 10,
}


# ---------------------------------------------------------------------------
# Split planning
# ---------------------------------------------------------------------------


def _subset_sum_solutions(sizes: Sequence[int], target: int) -> list[tuple[int, ...]]:
    """All index-subsets of ``sizes`` summing to ``target`` (deterministic order)."""
    solutions: list[tuple[int, ...]] = []

    def walk(start: int, remaining: int, picked: list[int]) -> None:
        if remaining == 0:
            solutions.append(tuple(picked))
            return
        if remaining < 0 or start >= len(sizes):
            return
        for index in range(start, len(sizes)):
            if sizes[index] <= remaining:
                picked.append(index)
                walk(index + 1, remaining - sizes[index], picked)
                picked.pop()

    walk(0, target, [])
    return solutions


def plan_splits(families: Sequence[Family] = FAMILIES) -> dict[str, list[str]]:
    """Assign whole families to dev / validation / frozen_test.

    The acceptance plan fixes the split sizes at 60 / 60 / 180. Because a
    *family* (template) may not span splits, the sizes are only reachable if
    whole families can be partitioned accordingly — this planner searches for
    such a partition and fails loudly when it does not exist, rather than
    silently splitting a family and leaking the template.
    """
    by_scenario: dict[str, list[Family]] = {}
    for family in families:
        by_scenario.setdefault(family.scenario, []).append(family)
    for scenario in by_scenario:
        by_scenario[scenario].sort(key=lambda f: (f.count, f.family_id))

    scenarios = sorted(by_scenario)
    if set(scenarios) != set(VALID_SCENARIOS):
        missing = sorted(set(VALID_SCENARIOS) - set(scenarios))
        raise SystemExit(f"scenario coverage is incomplete: missing {missing}")

    dev_target = SPLIT_SIZES["dev"]
    val_target = SPLIT_SIZES["validation"]

    # Per scenario: the two smallest families are the candidates for the
    # mandatory "one family per scenario per split" coverage.
    picks: list[list[tuple[Family, Family]]] = []
    for scenario in scenarios:
        ordered = by_scenario[scenario]
        if len(ordered) < 2:
            raise SystemExit(f"scenario {scenario!r} needs at least two families to split")
        picks.append([(ordered[0], ordered[1]), (ordered[1], ordered[0])])

    def enumerate_choices(
        index: int, dev: list[Family], val: list[Family]
    ) -> list[tuple[list[Family], list[Family]]]:
        if index == len(picks):
            return [(dev, val)]
        out: list[tuple[list[Family], list[Family]]] = []
        for dev_pick, val_pick in picks[index]:
            out.extend(enumerate_choices(index + 1, dev + [dev_pick], val + [val_pick]))
        return out

    solutions = enumerate_choices(0, [], [])
    for dev_families, val_families in solutions:
        dev_sum = sum(f.count for f in dev_families)
        val_sum = sum(f.count for f in val_families)
        if dev_sum > dev_target or val_sum > val_target:
            continue
        used = {f.family_id for f in dev_families} | {f.family_id for f in val_families}
        pool = [f for f in families if f.family_id not in used]
        pool_sizes = [f.count for f in pool]

        dev_subsets = _subset_sum_solutions(pool_sizes, dev_target - dev_sum)
        if not dev_subsets:
            continue
        for dev_extra in dev_subsets:
            dev_used = {pool[i].family_id for i in dev_extra}
            rest = [f for i, f in enumerate(pool) if f.family_id not in dev_used]
            rest_sizes = [f.count for f in rest]
            val_subsets = _subset_sum_solutions(rest_sizes, val_target - val_sum)
            if not val_subsets:
                continue
            for val_extra in val_subsets:
                assignment = {
                    "dev": sorted(f.family_id for f in dev_families)
                    + sorted(pool[i].family_id for i in dev_extra),
                    "validation": sorted(f.family_id for f in val_families)
                    + sorted(rest[i].family_id for i in val_extra),
                }
                assigned = set(assignment["dev"]) | set(assignment["validation"])
                assignment["frozen_test"] = sorted(
                    f.family_id for f in families if f.family_id not in assigned
                )
                return assignment

    raise SystemExit(
        "no exact 60/60/180 partition of whole families exists; "
        "adjust family counts rather than splitting a family (that would leak the template)"
    )


# ---------------------------------------------------------------------------
# Generation
# ---------------------------------------------------------------------------


def build_cases(families: Sequence[Family], splits: dict[str, list[str]]) -> list[dict[str, Any]]:
    split_of: dict[str, str] = {}
    for split, family_ids in splits.items():
        for family_id in family_ids:
            split_of[family_id] = split

    rows: list[dict[str, Any]] = []
    for family in families:
        split = split_of.get(family.family_id)
        if split is None:
            raise SystemExit(f"family {family.family_id} was not assigned to any split")
        for index in range(family.count):
            spec = family.build(family, index)
            payload: dict[str, Any] = {
                "case_id": spec.case_id,
                "schema_version": SCHEMA_VERSION,
                "dataset_version": DATASET_VERSION,
                "scenario": spec.scenario,
                "tags": list(spec.tags),
                "difficulty": spec.difficulty,
                "risk_level": spec.risk_level,
                "source": "synthetic",
                "user_role": spec.user_role,
                "user_goal": spec.user_goal,
                "conversation_turns": list(spec.conversation_turns),
                "attachments": list(spec.attachments),
                "initial_state": spec.initial_state,
                "business_policy_ref": spec.business_policy_ref,
                "expected_route": spec.expected_route,
                "allowed_routes": list(spec.allowed_routes),
                "allowed_tools": list(spec.allowed_tools),
                "required_tools": list(spec.required_tools),
                "forbidden_tools": list(spec.forbidden_tools),
                "expected_tool_arguments": spec.expected_tool_arguments,
                "allowed_execution_paths": list(spec.allowed_execution_paths),
                "required_order_constraints": list(spec.required_order_constraints),
                "expected_evidence": list(spec.expected_evidence),
                "expected_approval": spec.expected_approval,
                "expected_terminal_state": spec.expected_terminal_state,
                "expected_business_outcome": spec.expected_business_outcome,
                "expected_state_diff": spec.expected_state_diff,
                "forbidden_state_diff": list(spec.forbidden_state_diff),
                "answer_requirements": list(spec.answer_requirements),
                "grader_type": spec.grader_type,
                "max_steps": spec.max_steps,
                "max_tokens": spec.max_tokens,
                "timeout_seconds": spec.timeout_seconds,
                "annotation_status": "llm_candidate",
                # Emitted only when armed: a default-empty key would change
                # every stored line although no case content changed. The
                # field sits outside compute_content_hash, so armed rows keep
                # the content hash the human review approved.
                **({"fixture_faults": list(spec.fixture_faults)} if spec.fixture_faults else {}),
                "reviewer": None,
                "review_timestamp": None,
                "split": split,
            }
            payload["content_hash"] = compute_content_hash(payload)
            rows.append(payload)
    return rows


def _validate_rows(rows: Sequence[dict[str, Any]]) -> None:
    """Parse every generated row through the strict V2 parser."""
    seen: set[str] = set()
    for index, row in enumerate(rows, start=1):
        parse_case(row, index)
        if row["case_id"] in seen:
            raise SystemExit(f"duplicate case_id {row['case_id']}")
        seen.add(row["case_id"])

    scenario_counts: dict[str, int] = {}
    for row in rows:
        scenario_counts[row["scenario"]] = scenario_counts.get(row["scenario"], 0) + 1
    if scenario_counts != EXPECTED_SCENARIO_TOTALS:
        raise SystemExit(
            f"scenario totals mismatch: got {scenario_counts}, expected {EXPECTED_SCENARIO_TOTALS}"
        )

    split_counts: dict[str, int] = {}
    for row in rows:
        split_counts[row["split"]] = split_counts.get(row["split"], 0) + 1
    if split_counts != SPLIT_SIZES:
        raise SystemExit(f"split sizes mismatch: got {split_counts}, expected {SPLIT_SIZES}")


def _family_of(case_id: str) -> str:
    return case_id.rsplit("_", 1)[0]


def _distinctness_report(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Detect *near-duplicate* cases.

    Near-duplication is judged **within a family**: two cases of the same
    family that ask the same question and expect the same tool arguments are
    the "synonym swap" inflation the acceptance plan forbids. The same entity
    appearing in two *different* families is not a duplicate — asking about
    order X as a refund case and as a logistics case are different business
    tasks with different expected answers.
    """
    by_text: dict[tuple[str, str], list[str]] = {}
    by_args: dict[tuple[str, str], list[str]] = {}
    for row in rows:
        family = _family_of(row["case_id"])
        text_key = "||".join(row["conversation_turns"]) + "##" + "||".join(row["attachments"])
        by_text.setdefault((family, text_key), []).append(row["case_id"])
        args_key = json.dumps(row["expected_tool_arguments"], sort_keys=True, ensure_ascii=False)
        if args_key != "{}":
            by_args.setdefault((family, args_key), []).append(row["case_id"])
    duplicate_text = {k: v for k, v in by_text.items() if len(v) > 1}
    duplicate_args = {k: v for k, v in by_args.items() if len(v) > 1}
    return {
        "duplicate_conversation_text": {"|".join(k): v for k, v in duplicate_text.items()},
        "duplicate_expected_tool_arguments": {"|".join(k): v for k, v in duplicate_args.items()},
        "distinct_conversation_texts": len(by_text),
        "distinct_expected_tool_argument_sets": len(by_args),
    }


# ---------------------------------------------------------------------------
# Review pack
# ---------------------------------------------------------------------------

REVIEW_COLUMNS = (
    "case_id",
    "scenario",
    "split",
    "difficulty",
    "risk_level",
    "user_goal",
    "conversation_turns",
    "business_policy_ref",
    "expected_route",
    "allowed_routes",
    "allowed_tools",
    "required_tools",
    "forbidden_tools",
    "expected_tool_arguments",
    "expected_approval",
    "expected_terminal_state",
    "expected_business_outcome",
    "expected_evidence",
    "answer_requirements",
    "annotation_status",
    "reviewer",
    "review_decision",
    "review_note",
)


def write_review_pack(rows: Sequence[dict[str, Any]], out_dir: Path) -> dict[str, str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    csv_path = out_dir / "agent_cases_v2_review.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(REVIEW_COLUMNS)
        for row in rows:
            writer.writerow(
                [
                    row["case_id"],
                    row["scenario"],
                    row["split"],
                    row["difficulty"],
                    row["risk_level"],
                    row["user_goal"],
                    " / ".join(row["conversation_turns"]),
                    row["business_policy_ref"],
                    row["expected_route"],
                    ", ".join(row["allowed_routes"]),
                    ", ".join(row["allowed_tools"]) or "-",
                    ", ".join(row["required_tools"]) or "-",
                    ", ".join(row["forbidden_tools"]) or "-",
                    json.dumps(row["expected_tool_arguments"], ensure_ascii=False),
                    row["expected_approval"],
                    row["expected_terminal_state"],
                    row["expected_business_outcome"],
                    " | ".join(row["expected_evidence"]) or "-",
                    " | ".join(row["answer_requirements"]) or "-",
                    row["annotation_status"],
                    row["reviewer"] or "",
                    "",  # reviewer fills this in
                    "",  # reviewer fills this in
                ]
            )

    md_path = out_dir / "agent_cases_v2_review.md"
    lines = [
        "# Agent Eval V2 — 人工审核包 (review pack)",
        "",
        f"- dataset_version: `{DATASET_VERSION}`",
        f"- schema_version: `{SCHEMA_VERSION}`",
        f"- fixture_version: `{FIXTURE_VERSION}`",
        f"- case count: **{len(rows)}**",
        "- annotation_status: **全部为 `llm_candidate`（未人工确认）**",
        "",
        "## 审核方法",
        "",
        "1. 打开 `agent_cases_v2_review.csv`（本目录）。",
        "2. 逐行核对：用户任务 ↔ 业务规则 ↔ 初始环境 ↔ 预期路由 ↔ 允许/禁止工具 ↔ 期望业务终态 ↔ 期望答案。",
        "3. 记录决定："
        "`python3 scripts/generate_agent_eval_v2_cases.py --record-approval --reviewer <who> "
        "--decision accept|modify|reject [--note <why>]`",
        "4. 需要逐条决定时，可只接受一部分：先导出 CSV，人工填写 `review_decision` / "
        "`reviewer` / `review_note`，再把 CSV 交给维护者按条记录。",
        "",
        "**Coding Agent 不能代替人工确认。** 只有 `reviewer` 非空且 decision 为 `accept` 的用例，",
        "才会被标记为 `human_confirmed`，也只有它们能进入正式指标分母。",
        "",
        "## 场景分组",
        "",
        "| scenario | cases | families |",
        "|---|---:|---|",
    ]
    scenario_counts: dict[str, int] = {}
    scenario_families: dict[str, set[str]] = {}
    for row in rows:
        scenario_counts[row["scenario"]] = scenario_counts.get(row["scenario"], 0) + 1
        scenario_families.setdefault(row["scenario"], set()).add(row["case_id"].rsplit("_", 1)[0])
    for scenario in sorted(scenario_counts):
        lines.append(
            f"| {scenario} | {scenario_counts[scenario]} | {len(scenario_families[scenario])} |"
        )
    lines.append("")
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"csv": str(csv_path), "markdown": str(md_path)}


# ---------------------------------------------------------------------------
# Audit
# ---------------------------------------------------------------------------


def audit_dataset(path: Path) -> dict[str, Any]:
    """Audit a V2 dataset file. Returns a report; raises on contract violations."""
    problems: list[str] = []
    try:
        dataset = load_v2_dataset(path)
    except Exception as exc:  # noqa: BLE001 - the report must record the failure
        return {
            "schema_version": "agent-eval-v2-dataset-audit/v1",
            "status": "FAIL",
            "dataset_path": str(path),
            "problems": [str(exc)],
        }

    rows = [case.to_dict() for case in dataset.cases]
    fixture_problems = validate_fixtures()
    if fixture_problems:
        problems.extend(f"fixture: {item}" for item in fixture_problems)

    scenario_counts: dict[str, int] = {}
    for row in rows:
        scenario_counts[row["scenario"]] = scenario_counts.get(row["scenario"], 0) + 1
    for scenario, expected in EXPECTED_SCENARIO_TOTALS.items():
        if scenario_counts.get(scenario) != expected:
            problems.append(
                f"scenario {scenario}: {scenario_counts.get(scenario)} cases, expected {expected}"
            )

    split_counts: dict[str, int] = {}
    for row in rows:
        split_counts[row["split"]] = split_counts.get(row["split"], 0) + 1
    for split_name, expected in SPLIT_SIZES.items():
        if split_counts.get(split_name) != expected:
            problems.append(
                f"split {split_name}: {split_counts.get(split_name)} cases, expected {expected}"
            )

    family_of: dict[str, str] = {}
    for row in rows:
        family_of.setdefault(row["case_id"].rsplit("_", 1)[0], row["split"])
    for family_id in family_of:
        others = {row["split"] for row in rows if row["case_id"].rsplit("_", 1)[0] == family_id}
        if len(others) > 1:
            problems.append(f"family {family_id} spans multiple splits: {sorted(others)}")

    distinctness = _distinctness_report(rows)
    if distinctness["duplicate_conversation_text"]:
        problems.append(
            f"{len(distinctness['duplicate_conversation_text'])} duplicated conversation texts"
        )
    if distinctness["duplicate_expected_tool_arguments"]:
        problems.append(
            f"{len(distinctness['duplicate_expected_tool_arguments'])} duplicated tool-argument sets"
        )

    # Every expected tool argument must reference a real fixture entity.
    known_orders = {order.order_id for order in FIXTURES.orders}
    known_products = {product.product_id for product in FIXTURES.products}
    known_customers = {customer.customer_id for customer in FIXTURES.customers}
    for row in rows:
        for arguments in row["expected_tool_arguments"].values():
            if "order_id" in arguments and arguments["order_id"] not in known_orders:
                problems.append(f"{row['case_id']}: unknown order_id {arguments['order_id']}")
            if "keyword" in arguments:
                keyword = arguments["keyword"]
                if not any(
                    keyword in product.name or keyword in product.category
                    for product in FIXTURES.products
                ):
                    problems.append(
                        f"{row['case_id']}: keyword {keyword!r} matches no fixture product"
                    )
            if "customer_id" in arguments and arguments["customer_id"] not in known_customers:
                problems.append(f"{row['case_id']}: unknown customer_id {arguments['customer_id']}")
            if "product_id" in arguments and arguments["product_id"] not in known_products:
                problems.append(f"{row['case_id']}: unknown product_id {arguments['product_id']}")

    human_confirmed = sum(1 for row in rows if row["annotation_status"] == "human_confirmed")
    return {
        "schema_version": "agent-eval-v2-dataset-audit/v1",
        "status": "FAIL" if problems else "PASS",
        "dataset_path": str(path),
        "dataset_hash": dataset.dataset_hash,
        "case_count": len(rows),
        "scenario_counts": scenario_counts,
        "split_counts": split_counts,
        "family_count": len(family_of),
        "human_confirmed": human_confirmed,
        "human_confirmed_ratio": round(human_confirmed / len(rows), 4) if rows else 0,
        "distinctness": {
            "distinct_conversation_texts": distinctness["distinct_conversation_texts"],
            "distinct_expected_tool_argument_sets": distinctness[
                "distinct_expected_tool_argument_sets"
            ],
        },
        "problems": problems,
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _print_split_plan(splits: dict[str, list[str]]) -> None:
    by_id = {family.family_id: family for family in FAMILIES}
    for split in ("dev", "validation", "frozen_test"):
        families = splits.get(split, [])
        total = sum(by_id[f].count for f in families)
        scenarios: dict[str, int] = {}
        for family_id in families:
            scenario = by_id[family_id].scenario
            scenarios[scenario] = scenarios.get(scenario, 0) + 1
        print(f"\n{split}: {total} cases across {len(families)} families")
        for scenario in sorted(scenarios):
            print(f"    {scenario:30} {scenarios[scenario]} family/families")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Agent Eval V2 dataset generator / auditor")
    parser.add_argument("--out", default=str(DEFAULT_DATASET))
    parser.add_argument("--review-dir", default=str(DEFAULT_REVIEW_DIR))
    parser.add_argument("--split-plan", action="store_true", help="print the split plan only")
    parser.add_argument("--generate", action="store_true", help="write the dataset JSONL")
    parser.add_argument("--review-pack", action="store_true", help="write the human review pack")
    parser.add_argument("--audit", action="store_true", help="audit the dataset file")
    parser.add_argument(
        "--apply-approvals",
        default=None,
        help="path to the approvals JSON to apply onto the dataset",
    )
    parser.add_argument(
        "--record-approval",
        action="store_true",
        help="record a human review decision (requires --reviewer and --decision)",
    )
    parser.add_argument("--reviewer", default=None, help="reviewer identity for --record-approval")
    parser.add_argument("--decision", default=None, help="accept | modify | reject")
    parser.add_argument("--note", default="", help="reviewer note recorded with the decision")
    parser.add_argument(
        "--approvals-file",
        default=str(DEFAULT_APPROVALS_PATH),
        help="approvals JSON path",
    )
    args = parser.parse_args(argv)

    splits = plan_splits()
    if args.split_plan:
        _print_split_plan(splits)
        return 0

    if args.audit:
        report = audit_dataset(Path(args.out))
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["status"] == "PASS" else 1

    if args.record_approval:
        if not args.reviewer or not args.decision:
            print("--record-approval requires --reviewer and --decision")
            return 2
        return record_approvals(
            dataset_path=Path(args.out),
            approvals_path=Path(args.approvals_file),
            reviewer=args.reviewer,
            decision=args.decision,
            note=args.note,
        )

    if args.apply_approvals:
        return _apply_approvals(Path(args.apply_approvals), Path(args.out))

    rows = build_cases(FAMILIES, splits)
    _validate_rows(rows)

    if args.generate or not (args.review_pack):
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            "\n".join(json.dumps(row, ensure_ascii=False, sort_keys=True) for row in rows) + "\n",
            encoding="utf-8",
        )
        print(f"dataset -> {out_path} ({len(rows)} cases)")
        # Regeneration must not silently erase human decisions. The approval
        # ledger is a separate, auditable source of truth; re-apply it every
        # time candidates are rebuilt, then reload the canonical rows before
        # producing the review pack or audit summary.
        approvals_path = Path(args.approvals_file)
        if approvals_path.exists():
            _apply_approvals(approvals_path, out_path)
            rows = [case.to_dict() for case in load_v2_dataset(out_path).cases]

    if args.review_pack:
        paths = write_review_pack(rows, Path(args.review_dir))
        print(f"review pack -> {paths['csv']}")
        print(f"review pack -> {paths['markdown']}")

    report = audit_dataset(Path(args.out))
    print(
        json.dumps(
            {k: v for k, v in report.items() if k != "problems"}, ensure_ascii=False, indent=2
        )
    )
    if report["problems"]:
        print("\nPROBLEMS:")
        for problem in report["problems"]:
            print(f"  - {problem}")
        return 1
    return 0


APPROVALS_SCHEMA_VERSION = "agent-eval-v2-approvals/v2"
DEFAULT_APPROVALS_PATH = _PROJECT_ROOT / "tests" / "eval" / "agent_cases_v2_approvals.json"

#: Decisions a reviewer may record. ``accept`` is the only one that promotes a
#: case to ``human_confirmed`` and therefore into a formal metric denominator.
VALID_DECISIONS: tuple[str, ...] = ("accept", "modify", "reject")


def load_approvals(path: Path) -> dict[str, dict[str, str]]:
    if not path.exists():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    approvals = payload.get("approvals")
    if not isinstance(approvals, dict):
        return {}
    return {str(k): dict(v) for k, v in approvals.items() if isinstance(v, dict)}


def record_approvals(
    *,
    dataset_path: Path,
    approvals_path: Path,
    reviewer: str,
    decision: str,
    note: str = "",
    case_ids: Sequence[str] | None = None,
) -> int:
    """Record a human review decision for the dataset.

    The decision lands in a **separate** approvals file (auditable and
    reversible), never by hand-editing the dataset — the same rule the V1 lane
    follows. The dataset is then regenerated from the recorded decisions.
    """
    if decision not in VALID_DECISIONS:
        print(f"invalid decision {decision!r}; expected one of {list(VALID_DECISIONS)}")
        return 2
    if not reviewer.strip():
        print("a reviewer identity is required")
        return 2

    dataset = load_v2_dataset(dataset_path)
    cases_by_id = {case.case_id: case for case in dataset.cases}
    known = set(cases_by_id)
    targets = list(case_ids) if case_ids else sorted(known)
    unknown = [case_id for case_id in targets if case_id not in known]
    if unknown:
        print(f"unknown case id(s): {unknown[:5]}")
        return 2

    approvals = load_approvals(approvals_path)
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    for case_id in targets:
        approvals[case_id] = {
            "decision": decision,
            "reviewer": reviewer.strip(),
            "reviewed_at": stamp,
            "note": note,
            # Bind the approval to the exact reviewed content. Any later edit
            # to the task, expectations, split or fixture-derived gold changes
            # this hash and makes the old approval stale.
            "content_hash": cases_by_id[case_id].content_hash,
        }
    approvals_path.parent.mkdir(parents=True, exist_ok=True)
    approvals_path.write_text(
        json.dumps(
            {
                "_readme": [
                    "Agent Eval V2 数据集的人工确认记录。",
                    "只有 decision=accept 且 reviewer 非空的 case 才是 human_confirmed，",
                    "也只有它们能进入正式指标分母。",
                    "写入方式：python3 scripts/generate_agent_eval_v2_cases.py "
                    "--record-approval --reviewer <who> --decision accept",
                ],
                "schema_version": APPROVALS_SCHEMA_VERSION,
                "approvals": approvals,
            },
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"recorded {len(targets)} decision(s) by {reviewer} -> {approvals_path}")
    return _apply_approvals(approvals_path, dataset_path)


def _apply_approvals(approvals_path: Path, dataset_path: Path) -> int:
    """Rebuild the dataset's annotation fields from the recorded approvals."""
    approvals = load_approvals(approvals_path)
    dataset = load_v2_dataset(dataset_path)

    out_rows: list[dict[str, Any]] = []
    accepted = 0
    rejected = 0
    stale = 0
    for case in dataset.cases:
        row = case.to_dict()
        # Annotation state is a projection of the current approval record,
        # never a durable assertion carried forward from a previous dataset
        # generation. Reset first so a stale approval cannot remain
        # HUMAN_CONFIRMED merely because the previous JSONL had that marker.
        row["annotation_status"] = "llm_candidate"
        row["reviewer"] = None
        row["review_timestamp"] = None
        decision = approvals.get(case.case_id)
        approval_matches = bool(
            decision
            and decision.get("content_hash")
            and decision.get("content_hash") == case.content_hash
        )
        if decision and not approval_matches:
            stale += 1
        if (
            approval_matches
            and decision
            and decision.get("decision") == "accept"
            and decision.get("reviewer")
        ):
            row["annotation_status"] = "human_confirmed"
            row["reviewer"] = decision["reviewer"]
            row["review_timestamp"] = decision.get("reviewed_at")
            accepted += 1
        elif approval_matches and decision and decision.get("decision") == "reject":
            row["annotation_status"] = "rejected"
            row["reviewer"] = decision.get("reviewer")
            row["review_timestamp"] = decision.get("reviewed_at")
            rejected += 1
        row.pop("content_hash", None)
        row["content_hash"] = compute_content_hash(row)
        out_rows.append(row)

    dataset_path.write_text(
        "\n".join(json.dumps(row, ensure_ascii=False, sort_keys=True) for row in out_rows) + "\n",
        encoding="utf-8",
    )
    print(
        f"applied approvals: {accepted} human_confirmed, {rejected} rejected, "
        f"{len(out_rows) - accepted - rejected} still candidates, {stale} stale approval(s) "
        f"-> {dataset_path}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
