#!/usr/bin/env python3
"""Build a small, committable evidence bundle from local evaluation artifacts.

The raw evaluation artifacts under ``artifacts/`` are git-ignored: a single
stage report is 0.1-2 MB of provider responses, and the full final queue is
tens of megabytes. A public repository cannot carry them, but it still has to
let a reviewer tie a public claim to the *exact* local run that produced it.

This script therefore derives, for every evaluation stage, one compact JSON
file that carries:

* the stage identity and the fingerprints of the run (code SHA, dirty flag,
  dataset hash, manifest hash, effective config probe, provider/profile);
* the full metric table (numerator / denominator / value / status / threshold);
* one line per case: verdict, business completion, terminal state, observed
  route and mode, latency, failed check names, tool-call count and provider
  usage counters;
* usage / latency / mode / terminal-state aggregates;
* the SHA-256 of the raw ``report.json`` the file was derived from.

The bundle is a *derived, hash-anchored index*. It never contains a provider
response, a prompt, a tool argument or any user free text: only case ids,
metric numbers and short machine-generated status strings. The raw reports stay
local under the git-ignored ``artifacts/`` tree.

Usage::

    python3 scripts/build_evidence_bundle.py \
        --root artifacts/eval/final-20261203/17-final-frozen-20261203 \
        --root artifacts/eval/final-20261203/13-retest-20261203 \
        --out-dir docs/evaluation/final-20261203/evidence \
        --index docs/evaluation/final-20261203/EVIDENCE-INDEX.md
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import statistics
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# A stage directory carries its result under one of these file names.
REPORT_CANDIDATES = ("report.json", "evidence.json")

# Free-text keys that must never reach the committable bundle.
TEXT_KEY_BLOCKLIST = frozenset(
    {
        "response",
        "responses",
        "reply",
        "answer",
        "content",
        "text",
        "query",
        "question",
        "user_input",
        "user_message",
        "prompt",
        "system_prompt",
        "arguments",
        "kwargs",
        "params",
        "detail",
        "detail_text",
        "explanation",
        "reason",
        "notes",
        "note",
        "message",
        "body",
        "raw",
        "traceback",
        "error_traceback",
        "sql",
        "sql_evidence",
        "receipt",
        "receipts",
        "execution_receipts",
        "tool_calls",
        "tool_invocations",
        "pending_actions",
        "interrupt_payloads",
        "approval_results",
        "state_after",
        "turns",
        "judge",
        "critical_errors",
        "evidence_refs",
    }
)

MAX_TEXT_LEN = 200

# driver.log lines look like: === [18:46:22] START quality60v2 ===
DRIVER_LINE_RE = re.compile(
    r"^===\s*\[(?P<ts>[\d:]+)\]\s+(?P<kw>START|END)\s+(?P<name>\S+)"
    r"(?:\s+rc=(?P<rc>-?\d+))?\s*==="
)

# run-script lines look like: run quality60v2 $EVAL ... --out "$OUT/01-x/report.json"
RUN_LINE_RE = re.compile(r"(?:^|\s)run\s+(?P<name>[A-Za-z0-9_.-]+)\s+(?P<rest>.*)$")
OUT_ARG_RE = re.compile(r"--out\s+\"?\$OUT/(?P<path>[^\"\s]+)\"?")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def repo_relative(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return path.as_posix()


def percentile(ordered: list[float], fraction: float) -> float:
    index = max(0, min(len(ordered) - 1, int(round(fraction * (len(ordered) - 1)))))
    return round(ordered[index], 1)


def percentiles(values: list[float]) -> dict[str, float | int | None]:
    if not values:
        return {
            "n": 0,
            "min_ms": None,
            "mean_ms": None,
            "p50_ms": None,
            "p90_ms": None,
            "p95_ms": None,
            "p99_ms": None,
            "max_ms": None,
        }
    ordered = sorted(values)
    return {
        "n": len(ordered),
        "min_ms": round(ordered[0], 1),
        "mean_ms": round(statistics.fmean(ordered), 1),
        "p50_ms": percentile(ordered, 0.50),
        "p90_ms": percentile(ordered, 0.90),
        "p95_ms": percentile(ordered, 0.95),
        "p99_ms": percentile(ordered, 0.99),
        "max_ms": round(ordered[-1], 1),
    }


def sanitize(value, key: str = ""):
    """Reduce an arbitrary JSON leaf to a short, text-free machine value."""
    if key and key.lower() in TEXT_KEY_BLOCKLIST:
        return None
    if value is None or isinstance(value, bool | int):
        return value
    if isinstance(value, float):
        return round(value, 6)
    if isinstance(value, str):
        if any(ord(ch) > 126 for ch in value):
            return None
        return value if len(value) <= MAX_TEXT_LEN else value[:MAX_TEXT_LEN] + "..."
    if isinstance(value, dict):
        out = {}
        for child_key, child_value in value.items():
            if str(child_key).lower() in TEXT_KEY_BLOCKLIST:
                continue
            sanitized = sanitize(child_value, str(child_key))
            if sanitized is not None:
                out[str(child_key)] = sanitized
        return out
    if isinstance(value, list):
        items = [sanitize(item, key) for item in value]
        return [item for item in items if item is not None]
    return None


def sanitize_mapping(mapping) -> dict:
    if not isinstance(mapping, dict):
        return {}
    out = {}
    for key, value in mapping.items():
        sanitized = sanitize(value, str(key))
        if sanitized is not None:
            out[str(key)] = sanitized
    return out


# ---------------------------------------------------------------------------
# driver.log / run-script parsing
# ---------------------------------------------------------------------------


def parse_driver_log(path: Path) -> list[dict]:
    """Return the ordered stage timeline recorded in a sibling ``driver.log``."""
    if not path.is_file():
        return []
    stages: dict[str, dict] = {}
    order: list[str] = []
    for raw_line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        match = DRIVER_LINE_RE.match(raw_line.strip())
        if not match:
            continue
        name = match.group("name")
        entry = stages.get(name)
        if entry is None:
            entry = {
                "stage": name,
                "starts": [],
                "ends": [],
                "last_start": None,
                "last_end": None,
                "last_rc": None,
                "in_flight": False,
            }
            stages[name] = entry
            order.append(name)
        timestamp = match.group("ts")
        if match.group("kw") == "START":
            entry["starts"].append(timestamp)
            entry["last_start"] = timestamp
        else:
            entry["ends"].append(timestamp)
            entry["last_end"] = timestamp
            entry["last_rc"] = match.group("rc")
    for entry in stages.values():
        entry["in_flight"] = entry["last_start"] is not None and (
            entry["last_end"] is None or entry["last_start"] > entry["last_end"]
        )
        entry["attempts"] = len(entry["starts"])
    return [stages[name] for name in order]


def parse_run_script_mapping(root: Path) -> dict[str, str]:
    """Map a driver stage name to its expected report path from the run script."""
    mapping: dict[str, str] = {}
    for script in sorted(root.glob("*.sh")):
        text = script.read_text(encoding="utf-8", errors="replace")
        logical: list[str] = []
        buffer = ""
        for raw_line in text.splitlines():
            stripped = raw_line.rstrip()
            if stripped.endswith("\\"):
                buffer += stripped[:-1] + " "
                continue
            logical.append(buffer + stripped)
            buffer = ""
        if buffer:
            logical.append(buffer)
        for line in logical:
            match = RUN_LINE_RE.search(line)
            if not match:
                continue
            out_match = OUT_ARG_RE.search(match.group("rest"))
            if not out_match:
                continue
            mapping[match.group("name")] = out_match.group("path")
    return mapping


def discover_pending_stages(root: Path) -> list[dict]:
    """Stages the sibling driver.log announced but that have no report yet."""
    timeline = parse_driver_log(root / "driver.log")
    if not timeline:
        return []
    mapping = parse_run_script_mapping(root)
    pending: list[dict] = []
    for entry in timeline:
        expected = mapping.get(entry["stage"])
        report_exists = None
        if expected:
            report_exists = (root / expected).is_file()
        if entry["in_flight"]:
            pending.append(
                {
                    "stage": entry["stage"],
                    "reason": "in_flight",
                    "expected_report": expected,
                    "report_exists": report_exists,
                    "last_start": entry["last_start"],
                    "last_end": entry["last_end"],
                    "last_rc": entry["last_rc"],
                    "attempts": entry["attempts"],
                }
            )
        elif expected and not report_exists:
            pending.append(
                {
                    "stage": entry["stage"],
                    "reason": "report_missing",
                    "expected_report": expected,
                    "report_exists": False,
                    "last_start": entry["last_start"],
                    "last_end": entry["last_end"],
                    "last_rc": entry["last_rc"],
                    "attempts": entry["attempts"],
                }
            )
    # Stage directories that exist but never produced a report.
    known = {stage["expected_report"] for stage in pending if stage.get("expected_report")}
    for directory in sorted(root.iterdir()):
        if not directory.is_dir():
            continue
        if any((directory / name).is_file() for name in REPORT_CANDIDATES):
            continue
        relative = f"{directory.name}/report.json"
        if relative in known:
            continue
        pending.append(
            {
                "stage": directory.name,
                "reason": "stage_dir_without_report",
                "expected_report": relative,
                "report_exists": False,
                "last_start": None,
                "last_end": None,
                "last_rc": None,
                "attempts": 0,
            }
        )
    return pending


# ---------------------------------------------------------------------------
# stage discovery
# ---------------------------------------------------------------------------


def find_report(stage_dir: Path) -> Path | None:
    for name in REPORT_CANDIDATES:
        candidate = stage_dir / name
        if candidate.is_file():
            return candidate
    return None


def discover_stages(root: Path) -> list[tuple[Path, Path]]:
    """Return ``(stage_dir, report_path)`` pairs for one retest root."""
    direct = find_report(root)
    if direct is not None:
        return [(root, direct)]
    stages: list[tuple[Path, Path]] = []
    for directory in sorted(root.iterdir()):
        if not directory.is_dir():
            continue
        report = find_report(directory)
        if report is not None:
            stages.append((directory, report))
    return stages


# ---------------------------------------------------------------------------
# agent-eval-v2 style reports
# ---------------------------------------------------------------------------


def extract_metrics(report: dict) -> list[dict]:
    metrics: list[dict] = []
    for item in report.get("metrics") or []:
        if not isinstance(item, dict):
            continue
        metrics.append(
            {
                "name": item.get("name") or item.get("check"),
                "numerator": item.get("numerator"),
                "denominator": item.get("denominator"),
                "value": item.get("value"),
                "status": item.get("status"),
                "threshold": item.get("threshold"),
                "excluded": item.get("excluded"),
                "direction": item.get("direction"),
                "applicable": item.get("applicable"),
            }
        )
    return metrics


def extract_usage(trajectory: dict) -> dict:
    usage = trajectory.get("provider_usage") or {}
    if not isinstance(usage, dict):
        usage = {}
    return {
        "attempts": usage.get("chat_http_attempts"),
        "attempts_with_usage": usage.get("attempts_with_usage"),
        "usage_complete": usage.get("usage_complete"),
        "input_tokens": usage.get("input_tokens"),
        "output_tokens": usage.get("output_tokens"),
        "unknown_usage_attempts": usage.get("unknown_usage_attempts"),
    }


def extract_case_rows(results: list) -> list[dict]:
    rows: list[dict] = []
    for item in results:
        if not isinstance(item, dict):
            continue
        trajectory = item.get("trajectory") or {}
        verdict = item.get("verdict") or {}
        if not isinstance(trajectory, dict):
            trajectory = {}
        if not isinstance(verdict, dict):
            verdict = {}
        failed_checks = [
            str(check.get("check"))
            for check in (verdict.get("checks") or [])
            if isinstance(check, dict) and check.get("passed") is False and check.get("check")
        ]
        tool_calls = trajectory.get("tool_calls") or []
        tool_call_count = len(tool_calls) if isinstance(tool_calls, list) else 0
        rows.append(
            {
                "case_id": item.get("case_id"),
                "trial": item.get("trial"),
                "passed": verdict.get("passed"),
                "business_completed": verdict.get("business_completed"),
                "terminal_state": trajectory.get("terminal_state"),
                "observed_route": trajectory.get("observed_route"),
                "observed_mode": trajectory.get("observed_mode"),
                "elapsed_ms": trajectory.get("elapsed_ms"),
                "failed_checks": failed_checks,
                "tool_call_count": tool_call_count,
                "usage": extract_usage(trajectory),
            }
        )
    return rows


def aggregate_rows(rows: list[dict], trials_per_case: int) -> dict:
    passed = sum(1 for row in rows if row.get("passed") is True)
    failed = sum(1 for row in rows if row.get("passed") is False)
    unknown = len(rows) - passed - failed

    groups: dict[str, list[bool]] = defaultdict(list)
    for row in rows:
        groups[str(row.get("case_id"))].append(row.get("passed") is True)
    complete = {cid: outs for cid, outs in groups.items() if len(outs) == trials_per_case}
    pass_count_distribution = Counter(sum(outs) for outs in complete.values())

    elapsed = [
        float(row["elapsed_ms"]) for row in rows if isinstance(row.get("elapsed_ms"), int | float)
    ]
    modes = Counter(str(row.get("observed_mode") or "UNKNOWN") for row in rows)
    terminals = Counter(str(row.get("terminal_state") or "UNKNOWN") for row in rows)
    routes = Counter(str(row.get("observed_route") or "UNKNOWN") for row in rows)
    failed_check_histogram = Counter(
        name for row in rows for name in (row.get("failed_checks") or [])
    )

    attempts = 0
    attempts_with_usage = 0
    unknown_attempts = 0
    input_tokens = 0
    output_tokens = 0
    usage_complete_trials = 0
    usage_block_trials = 0
    for row in rows:
        usage = row.get("usage") or {}
        if usage.get("attempts") is not None:
            attempts += int(usage["attempts"] or 0)
        if usage.get("attempts_with_usage") is not None:
            attempts_with_usage += int(usage["attempts_with_usage"] or 0)
        if usage.get("unknown_usage_attempts") is not None:
            unknown_attempts += int(usage["unknown_usage_attempts"] or 0)
        if usage.get("input_tokens") is not None:
            input_tokens += int(usage["input_tokens"] or 0)
        if usage.get("output_tokens") is not None:
            output_tokens += int(usage["output_tokens"] or 0)
        if usage.get("usage_complete"):
            usage_complete_trials += 1
        if usage.get("attempts") is not None:
            usage_block_trials += 1

    return {
        "trials": len(rows),
        "pass_counts": {"passed": passed, "failed": failed, "unknown": unknown},
        "pass_rate": (round(passed / len(rows), 4) if rows else None),
        "cases_observed": len(groups),
        "complete_case_groups": len(complete),
        "trials_per_case": trials_per_case,
        "pass_count_distribution": {
            str(key): value for key, value in sorted(pass_count_distribution.items())
        },
        "pass_power_k": sum(all(outs) for outs in complete.values()),
        "pass_at_k": sum(any(outs) for outs in complete.values()),
        "latency": percentiles(elapsed),
        "usage_coverage": {
            "trials": len(rows),
            "trials_with_usage_block": usage_block_trials,
            "trials_with_usage_complete": usage_complete_trials,
            "usage_complete_ratio": (round(usage_complete_trials / len(rows), 4) if rows else None),
            "attempts": attempts,
            "attempts_with_usage": attempts_with_usage,
            "unknown_usage_attempts": unknown_attempts,
            "attempts_with_usage_ratio": (
                round(attempts_with_usage / attempts, 4) if attempts else None
            ),
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
        },
        "mode_histogram": dict(sorted(modes.items())),
        "terminal_state_histogram": dict(sorted(terminals.items())),
        "route_histogram": dict(sorted(routes.items())),
        "failed_check_histogram": dict(sorted(failed_check_histogram.items())),
        "tool_call_count_total": sum(int(row.get("tool_call_count") or 0) for row in rows),
    }


def extract_diagnostics(report: dict) -> dict:
    diagnostics = report.get("diagnostics")
    if not isinstance(diagnostics, dict):
        return {}
    keep: dict = {}
    for key, value in diagnostics.items():
        if key in {"candidate_diagnostic_metrics", "candidate_diagnostic_confusion_matrix"}:
            continue
        if key == "repeatability" and isinstance(value, dict):
            value = {k: v for k, v in value.items() if k != "case_pass_counts"}
        keep[key] = sanitize(value, key)
    return keep


def build_agent_eval_evidence(report: dict) -> tuple[dict, list[dict]]:
    rows = extract_case_rows(report.get("results") or [])
    trials_per_case = report.get("trials_per_case") or 1
    metrics = extract_metrics(report)
    aggregates = aggregate_rows(rows, trials_per_case)
    return {"metrics": metrics, "cases": rows, "aggregates": aggregates}, rows


# ---------------------------------------------------------------------------
# generic (non agent-eval-v2) measurement reports
# ---------------------------------------------------------------------------


def build_generic_evidence(report: dict) -> tuple[dict, list[dict]]:
    payload: dict = {}
    for key, value in report.items():
        if key in {"results", "samples"}:
            continue
        sanitized = sanitize(value, str(key))
        if sanitized is not None:
            payload[str(key)] = sanitized
    rows: list[dict] = []
    samples = report.get("samples")
    if isinstance(samples, list):
        for index, sample in enumerate(samples):
            if not isinstance(sample, dict):
                continue
            row = {k: v for k, v in sample.items() if k not in TEXT_KEY_BLOCKLIST}
            row["index"] = sample.get("index", index)
            rows.append(sanitize_mapping(row))
    return {"report_summary": payload, "samples": rows}, rows


# ---------------------------------------------------------------------------
# bundle assembly
# ---------------------------------------------------------------------------


def stage_filename(root_alias: str, stage_name: str) -> str:
    if stage_name == root_alias:
        return f"{root_alias}.json"
    return f"{root_alias}--{stage_name}.json"


def build_stage_evidence(
    root: Path,
    stage_dir: Path,
    report_path: Path,
    root_alias: str,
    pending: list[dict],
) -> dict:
    report = json.loads(report_path.read_text(encoding="utf-8"))
    is_agent_eval = isinstance(report.get("results"), list) and "metrics" in report
    if is_agent_eval:
        payload, rows = build_agent_eval_evidence(report)
    else:
        payload, rows = build_generic_evidence(report)

    stage_name = stage_dir.name
    evidence = {
        "schema_version": "eval-evidence-bundle/v1",
        "generator": "scripts/build_evidence_bundle.py",
        "stage": stage_name,
        "stage_key": stage_filename(root_alias, stage_name).removesuffix(".json"),
        "root": repo_relative(root),
        "root_alias": root_alias,
        "stage_dir": repo_relative(stage_dir),
        "report_path": repo_relative(report_path),
        "report_file": report_path.name,
        "report_sha256": sha256_file(report_path),
        "report_bytes": report_path.stat().st_size,
        "report_schema_version": report.get("schema_version"),
        "status": report.get("status"),
        "generated_at": report.get("generated_at") or report.get("started_at"),
        "environment": report.get("environment"),
        "split": report.get("split"),
        "profile": report.get("profile"),
        "model_profile": sanitize(report.get("model_profile"), "model_profile"),
        "provider_host": report.get("provider_host"),
        "code_sha": report.get("code_sha"),
        "git_dirty": report.get("git_dirty"),
        "dataset_path": report.get("dataset_path"),
        "dataset_hash": report.get("dataset_hash"),
        "manifest_path": report.get("manifest_path"),
        "manifest_sha256": report.get("manifest_sha256"),
        "manifest_cases": report.get("manifest_cases"),
        "config_probe": sanitize(report.get("config_probe"), "config_probe"),
        "planned_trials": report.get("planned_trials"),
        "cases_selected": report.get("cases_selected"),
        "cases_executed": report.get("cases_executed"),
        "executed_trials": len(rows) if is_agent_eval else None,
        "trials_per_case": report.get("trials_per_case"),
        "is_agent_eval_v2_report": is_agent_eval,
        "pending_stages": pending,
    }
    evidence.update(payload)
    if is_agent_eval:
        evidence["diagnostics"] = extract_diagnostics(report)
    return evidence


def enforce_size_budget(evidence: dict, max_bytes: int) -> dict:
    """Keep the bundle small; case rows and metric rows are never dropped."""
    encoded = json.dumps(evidence, ensure_ascii=True, indent=2) + "\n"
    if len(encoded.encode("utf-8")) <= max_bytes:
        return evidence
    trimmed = dict(evidence)
    trimmed.pop("diagnostics", None)
    trimmed.pop("report_summary", None)
    trimmed.pop("samples", None)
    trimmed["size_budget_trimmed"] = True
    encoded = json.dumps(trimmed, ensure_ascii=True, indent=2) + "\n"
    if len(encoded.encode("utf-8")) <= max_bytes:
        return trimmed
    trimmed["size_budget_exceeded"] = True
    return trimmed


def render_index(
    index_path: Path,
    entries: list[dict],
    roots: list[str],
    out_dir: str,
    max_bytes: int,
    pending_by_root: dict[str, list[dict]],
) -> None:
    command = (
        "python3 scripts/build_evidence_bundle.py "
        + " ".join(f"--root {root}" for root in roots)
        + f" --out-dir {out_dir} --index {repo_relative(index_path)}"
    )
    lines: list[str] = []
    lines.append("# 评测证据索引 / Evidence index（final-20261203）")
    lines.append("")
    lines.append(
        "本目录下的每个 `evidence/*.json` 都是**派生的、带哈希锚定的索引**："
        "它记录某一评测阶段在本地跑出的指标、逐案结论与用量/时延聚合，"
        "并锚定原始 `report.json` 的 SHA-256。"
    )
    lines.append("")
    lines.append(
        "**原始报告不进入版本库**：完整 `report.json` 仍只保留在本地 "
        "`artifacts/` 树下（`artifacts/eval/` 已被 `.gitignore` 忽略，"
        "单阶段原始报告 0.1–2 MB，完整队列数十 MB）。"
    )
    lines.append("")
    lines.append(
        "因此本索引是**派生数据**：审阅者可用下表的 `report_sha256` "
        "在自己的本地跑对应目录，校验 "
        "`sha256sum <report.json>` 是否等于表中值，从而把公开文档里的任何数字"
        "绑定到一次具体的历史执行；反过来，本仓库不携带任何 provider 响应、"
        "提示词、工具参数或用户自由文本。"
    )
    lines.append("")
    lines.append(
        f"生成工具：`scripts/build_evidence_bundle.py`（bundle schema `{evidence_schema()}`）"
    )
    lines.append("")
    lines.append(
        "派生文件**不写入任何本地构建时间戳**：同一份原始报告必然产出字节一致的 "
        "evidence JSON，因此下表中的 `sha256(evidence)` 可直接比对。"
    )
    lines.append("")
    lines.append("## 重新生成 / Regeneration")
    lines.append("")
    lines.append("```bash")
    lines.append(command)
    lines.append("```")
    lines.append("")
    lines.append(
        f"单文件大小上限 `--max-bytes {max_bytes}`（默认 3 MB）。"
        "脚本不写入任何本地构建时间戳：同一份原始报告必然产出字节一致的 evidence JSON。"
    )
    lines.append("")
    lines.append("## 文件清单 / Bundle contents")
    lines.append("")
    lines.append(
        "`sha256(evidence)` 是本仓库里该派生文件自身的哈希；"
        "`report_sha256` 是本地原始 `report.json` 的哈希（原始文件不在版本库内）。"
    )
    lines.append("")
    lines.append(
        "| evidence 文件 | stage | root | stage status | trials | `sha256(evidence)` | `report_sha256` | bytes |"
    )
    lines.append("|---|---|---|---|---:|---|---|---:|")
    for entry in entries:
        lines.append(
            "| `{name}` | `{stage}` | `{root}` | {status} | {trials} | `{own}` | `{sha}` | {size} |".format(
                name=entry["file"],
                stage=entry["stage"],
                root=entry["root"],
                status=entry["status"] if entry["status"] else "—",
                trials=entry["trials"] if entry["trials"] is not None else "—",
                own=entry["evidence_sha256"],
                sha=entry["report_sha256"],
                size=entry["bytes"],
            )
        )
    lines.append("")
    lines.append("## 每个文件包含什么 / What each file carries")
    lines.append("")
    lines.append(
        "- `code_sha` / `git_dirty` / `dataset_hash` / `manifest_sha256` / `config_probe`："
        "该阶段的代码与数据指纹；"
    )
    lines.append(
        "- `metrics`：完整指标表（`numerator` / `denominator` / `value` / `status` / `threshold` / `excluded`）；"
    )
    lines.append(
        "- `cases`：逐案（逐 trial）一行结论——`passed`、`business_completed`、"
        "`terminal_state`、`observed_route`、`observed_mode`、`elapsed_ms`、"
        "`failed_checks`（仅名称）、`tool_call_count`、`usage`；"
    )
    lines.append("- `aggregates`：pass 计数分布、时延分位数、usage 覆盖率、模式/终态/路由直方图；")
    lines.append("- `pending_stages`：由同级 `driver.log` 推导出的尚未产出报告的阶段。")
    lines.append("")
    lines.append("## 未产出报告的阶段 / pending stages")
    lines.append("")
    if any(root_pending for root_pending in pending_by_root.values()):
        lines.append(
            "| root | stage | reason | expected report | report exists | last start | last end |"
        )
        lines.append("|---|---|---|---|---|---|---|")
        for root_name, root_pending in pending_by_root.items():
            for item in root_pending:
                lines.append(
                    "| `{root}` | `{stage}` | {reason} | `{expected}` | {exists} | {start} | {end} |".format(
                        root=root_name,
                        stage=item.get("stage"),
                        reason=item.get("reason"),
                        expected=item.get("expected_report") or "—",
                        exists=item.get("report_exists"),
                        start=item.get("last_start") or "—",
                        end=item.get("last_end") or "—",
                    )
                )
        lines.append("")
        lines.append(
            "`in_flight` = `driver.log` 里最后一次 `START` 没有对应的 `END`；"
            "该阶段的旧报告可能仍然存在，但**不能**当作这次执行的结果引用。"
        )
    else:
        lines.append("本次打包的所有 root 中，driver.log 记录的阶段都已产出报告。")
    lines.append("")
    lines.append("## 边界声明 / Boundary")
    lines.append("")
    lines.append(
        "- 原始报告与 `.partial.jsonl` 保持本地、且被 `.gitignore` 忽略；" "本目录不复制它们。"
    )
    lines.append(
        "- bundle 只含 case id、指标数值与机器生成的状态字符串；"
        "不含 provider 响应、提示词、工具参数、密钥或任何用户自由文本。"
    )
    lines.append(
        "- 提交前请运行 `python3 scripts/check_secrets.py` 与 "
        "`python3 scripts/check_public_repository_boundary.py`。"
    )
    lines.append("")
    index_path.parent.mkdir(parents=True, exist_ok=True)
    index_path.write_text("\n".join(lines), encoding="utf-8")


def evidence_schema() -> str:
    return "eval-evidence-bundle/v1"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        action="append",
        required=True,
        help="retest root directory holding stage directories (repeatable)",
    )
    parser.add_argument(
        "--out-dir",
        default="docs/evaluation/final-20261203/evidence",
        help="directory that receives the generated evidence JSON files",
    )
    parser.add_argument(
        "--index",
        default=None,
        help="optional markdown index file to write (lists every bundle file)",
    )
    parser.add_argument(
        "--max-bytes",
        type=int,
        default=3_000_000,
        help="soft size budget per generated file (default 3 MB)",
    )
    args = parser.parse_args(argv)

    out_dir = Path(args.out_dir)
    if not out_dir.is_absolute():
        out_dir = ROOT / out_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    entries: list[dict] = []
    used_names: dict[str, str] = {}
    pending_by_root: dict[str, list[dict]] = {}

    for raw_root in args.root:
        root = Path(raw_root)
        if not root.is_absolute():
            root = ROOT / root
        if not root.is_dir():
            print(f"SKIP missing root: {raw_root}")
            continue
        root_alias = root.name
        pending = discover_pending_stages(root)
        pending_by_root[repo_relative(root)] = pending
        stages = discover_stages(root)
        if not stages:
            print(f"SKIP root without stages: {raw_root}")
            continue
        for stage_dir, report_path in stages:
            name = stage_filename(root_alias, stage_dir.name)
            if name in used_names:
                name = f"{root_alias}--{stage_dir.parent.name}--{stage_dir.name}.json"
            used_names[name] = f"{root_alias}/{stage_dir.name}"
            evidence = build_stage_evidence(root, stage_dir, report_path, root_alias, pending)
            evidence = enforce_size_budget(evidence, args.max_bytes)
            target = out_dir / name
            payload = json.dumps(evidence, ensure_ascii=True, indent=2) + "\n"
            target.write_text(payload, encoding="utf-8")
            entries.append(
                {
                    "file": repo_relative(target),
                    "stage": evidence["stage"],
                    "root": evidence["root"],
                    "status": evidence.get("status"),
                    "trials": evidence.get("executed_trials"),
                    "report_sha256": evidence["report_sha256"],
                    "evidence_sha256": hashlib.sha256(payload.encode("utf-8")).hexdigest(),
                    "bytes": target.stat().st_size,
                }
            )

    if args.index:
        index_path = Path(args.index)
        if not index_path.is_absolute():
            index_path = ROOT / index_path
        render_index(
            index_path,
            entries,
            roots=[repo_relative(Path(root)) for root in args.root],
            out_dir=repo_relative(out_dir),
            max_bytes=args.max_bytes,
            pending_by_root=pending_by_root,
        )

    print(f"{'evidence file':<58} {'bytes':>9}  report_sha256")
    print("-" * 118)
    for entry in entries:
        print(f"{entry['file']:<58} {entry['bytes']:>9}  {entry['report_sha256'][:16]}…")
    print("-" * 118)
    total = sum(entry["bytes"] for entry in entries)
    print(f"{'total':<58} {total:>9}  ({len(entries)} files)")
    if args.index:
        print(f"index -> {repo_relative(index_path)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
