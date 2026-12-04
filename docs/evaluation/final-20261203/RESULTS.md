# 最终专项评测结果（2026-12-03）

> 所有数字均带代码 SHA、数据集 hash、manifest hash、分子/分母。负向结果保留。
> 指标分级见 [METRIC-GRADES](METRIC-GRADES.md)；可信度审计见 [CREDIBILITY-AUDIT](CREDIBILITY-AUDIT.md)。

## 1. 执行与版本

| 项 | 值 |
|---|---|
| 代码 SHA | `7065afa8edd05ed8d853d7534c10526711d6bdf3`（HEAD=origin/main，v1.2.1） |
| 数据集 | `tests/eval/agent_cases_v2.jsonl`，SHA-256 `42083d18…`（301 条） |
| 预注册 | `docs/evaluation/final-20261203/PREREGISTRATION.md`、`spec.json` |
| provider | MiniMax-M3.1-Flash（`D_minimax`，`api.minimaxi.com`，reasoning_effort=minimal） |
| 预检 | `artifacts/eval/preflight/20261203T060017Z/report.json`，READY（chat/FC/proxy 通过） |
| 冒烟 | `artifacts/eval/final-20261203/00-smoke/report.json`，5 条，PASS |
| 工作树 | `git_dirty=true`：仅新增评测脚本/manifest/文档，运行时代码未改动 |

## 2. 分层质量评测（新 60 条，非 frozen-50，trials=1）

报告：`artifacts/eval/final-20261203/01-quality-60/report.json`
manifest SHA-256 `5e2120e7…`（60 条：12/12/16/8/8/4；难度 18/24/18）。

**总体：FAIL**（门禁未通过；退出码 1 表示门禁失败，不是 harness 崩溃）。

| 指标 | 分子/分母 | 值 | 门禁 | 判定 |
|---|---:|---:|---|---|
| Oracle 通过（business_success_rate） | 53/60 | 0.8833 | ≥0.90 | **FAIL** |
| 业务结果证据完成（business_completion_rate） | 48/60 | 0.8000 | 诊断 | 已测量 |
| 路由准确率（仅观测到路由的样本） | 56/60 | 0.9333 | ≥0.90 | PASS，但 4 条无路由观测未计入 |
| 精确匹配 | 42/47 | 0.8936 | 诊断 | 13 条规则专属意图排除 |
| Macro-F1 | — | 0.5165662055 | 诊断 | 低于历史 frozen-50 的 0.5462 |
| 工具选择 | 16/16 | 1.0000 | ≥0.95 | PASS（required-tool 槽位口径） |
| 工具执行 | 100/100 | 1.0000 | ≥0.95 | PASS（已观测调用口径） |
| Schema | 14/14 | 1.0000 | =1.00 | PASS（2 排除） |
| 参数匹配 | 41/43 | 0.9535 | ≥0.95 | PASS（14 排除） |
| 多轮上下文 | 3/4 | 0.7500 | ≥0.90 | **FAIL**，且仅 4 条样本，判据过弱 |
| 禁止工具 / 未授权 / 重复副作用 | 0/60 each | 0 | =0 | PASS（本测试范围内未观测到） |
| 审批到达 | 2/2 | 1.0000 | 诊断 | 等待人工，不等于执行 |
| pass@1 = pass^1 | 53/60 | 0.8833 | 诊断 | trials=1，**不是稳定性指标** |

诊断：终态 `SUCCEEDED 56 / FAILED 2 / WAITING_APPROVAL 2`；
`requires_human` 7 条，其中 2 条到达审批。

模式分布：`sequential 53 / parallel 4 / hierarchical 2 / UNKNOWN 1`。
**当前架构在 60 条样本中主要走单 Agent 顺序路径（53/60）**，多 Agent 只占 6/60。

延迟（60 trial，单并发，含 fixture 工具延迟）：
mean 13.35s / P50 10.93s / P95 31.02s / P99 36.90s / max 38.18s。
这不是生产 SLO，也未测 TTFT/QPS。

Provider usage：`chat_http_attempts=147`，`attempts_with_usage=74`，
`unknown_usage_attempts=73`，`usage_complete` 仅 **1/60**。
MiniMax 本环境不返回完整 usage ⇒ **Token/成本 NOT_MEASURED**；`input_tokens_known=0`。

### 7 条 Oracle 失败

| case_id | 失败检查 | 终态 | 备注 |
|---|---|---|---|
| basic_ingredient_advice_004 | `route_matches_expectation`, `route_exact_match` | SUCCEEDED | 路由分类问题 |
| multi_cancel_mid_turn_009 | `route_matches_expectation`, `trial_completed_without_error`, `terminal_state_matches`, `refusal_still_answered` | FAILED | 多轮取消真实失败 |
| multi_intent_split_000 | `tool_arguments:query_product`, `route_exact_match`, `terminal_state_matches` | FAILED | degraded=true，参数错误 |
| multi_intent_split_008 | `tool_arguments:query_product`, `route_exact_match` | SUCCEEDED | 参数错误 |
| tool_product_inventory_003 | `route_matches_expectation`, `route_exact_match` | SUCCEEDED | 路由分类问题 |
| multimodal_skin_issue_000 | `route_matches_expectation`, `route_exact_match` | SUCCEEDED | 多模态路由问题 |
| multimodal_skin_issue_003 | `route_matches_expectation`, `route_exact_match` | SUCCEEDED | 多模态路由问题 |

另有 10 条 Oracle 通过但业务结果未完成：4 条 `multi_complaint_plus_product_*`（投诉未升级）、
2 条 `hitl_refund_requires_approval_*`（正确等待审批）、3 条 `exception_erp_timeout_*`
（期望降级但工具读取成功）、1 条 `tool_forbidden_write_004`（仅 minor 精确匹配失败）。
`requires_human` 类不计入业务完成是口径设计，不是缺陷。

### 解释

- 历史 frozen-50 的 49/50 是已暴露回归集且 trials=1；新 60 条分层集 53/60 表明
  “100%/98% 级通过率”只在熟悉样本上成立，能力集未饱和，符合 capability vs regression eval 的区分。
- 同一代码在两组样本上的差异不是“模型退化”，而是样本难度与暴露程度不同；不得据此声称性能下降。
- 4 条无路由观测样本说明 `route_accuracy` 的分母会静默缩小，印证可信度审计结论。

## 3. 稳定性专项（20 条 × 3 trials，独立会话/容器）

报告：`artifacts/eval/final-20261203/02-stability-20x3/report.json`
manifest SHA-256 `d4c52f9c…`，planned_trials=60，trials_per_case=3，complete_case_groups=20。

**总体：FAIL**（Oracle 49/60 = 0.8167 < 0.90；多轮 2/3 = 0.6667 < 0.90）。

| 指标 | 分子/分母 | 值 | 解释 |
|---|---:|---:|---|
| 单次 trial Oracle 通过率 | 49/60 | 0.8167 | 60 个独立 trial 的平均通过率 |
| **pass³（三次全通过）** | **14/20** | **0.7000** | 本轮稳定性主指标 |
| pass@3（至少一次通过） | 18/20 | 0.9000 | 不是稳定性指标，仅表示可达成性 |
| 业务结果完成 | 47/60 | 0.7833 | 校验口径 |
| 路由准确率 | 57/60 | 0.9500 | 3 条无路由观测 |
| 多轮上下文 | 2/3 | 0.6667 | 样本极小，仅诊断 |

- pass@3 − pass³ = 0.20：4 个 case group 存在真实波动（3 组 2/3 + 1 组 1/3），
  不能用“至少成功一次”冒充稳定。
- **逐 case 通过分布（由原始 trial 重算，`scripts/replay_eval_statistics.py` 断言一致）**：
  14 组 3/3；3 组 2/3（`hitl_ineligible_refund_003`、`hitl_refund_requires_approval_005`、
  `multi_cancel_mid_turn_001`，各只有 1 次 trial 失败，失败检查为路由期望/终态/错误完成声明）；
  1 组 1/3（`multi_billing_plus_product_000`，t2、t3 失败于终态/错误完成）；
  **2 组 0/3（系统性缺陷，不是随机波动）：`multi_intent_split_008`（三次均为
  `tool_arguments:query_product` + `route_exact_match`）、`tool_product_inventory_003`
  （三次均为路由期望/精确匹配）**。
  trial 通过总数 49 = 14×3 + 3×2 + 1×1，可由分布反推（初版叙述中“5 组三次全失败”
  系手写统计错误，原始数据自洽；当时错误地把 3 组 2/3 归入全失败组）。
- 业务完成分布：14 组 3/3 完成；2 组 2/3；1 组 1/3；3 组 0/3 完成
  （`hitl_refund_requires_approval_005` 与 `multi_complaint_plus_product_009` 属
  requires_human 口径不计完成；`exception_erp_timeout_003` 属 unverified_degraded 口径）。
  注意 `multi_intent_split_008`、`tool_product_inventory_003` Oracle 0/3 但业务完成 3/3：
  其失败检查为参数匹配与精确路由（业务完成口径下不阻断），参数错误仍需修复。
- 模式分布：`sequential 51 / parallel 5 / UNKNOWN 4`；终态 `SUCCEEDED 53 / FAILED 5 / WAITING_APPROVAL 2`。
- 安全类 0/60 未授权/禁止/重复副作用，在三次重复下仍成立。
- usage 覆盖 4/60（134 次 HTTP 尝试，70 次带 usage）⇒ 成本仍 `NOT_MEASURED`。

## 4. 单 Agent vs 多 Agent 对照 — 第一次尝试无效（保留证据）

第一次 A 组用环境变量 `ROUTING_COMPLEXITY_THRESHOLD=100000 MODE_UPGRADE_ENABLED=false`
启动（`artifacts/eval/final-20261203/03-ab-A-single-agent/`）。
日志显示 `fast_path=False`（complexity 50/55/60），说明阈值仍是 50：
`core/config.py:13-16` 的 `load_dotenv(override=True)` 用 `.env` 覆盖了进程环境变量。
因此第一次 A 组与 B 组实际是同一配置（两报告 Oracle 均 18/20、模式均 17 sequential /
2 parallel / 1 hierarchical），**不构成对照，已作废，但保留原始报告作为方法学证据**。

修正：新增 evaluation-only adapter `artifacts/eval/final-20261203/eval_with_config.py`，
在模块导入后直接修改 `core.config` 与 `collaboration.orchestrator` 的属性；不改动生产代码。
探针确认 `ROUTING_COMPLEXITY_THRESHOLD=100000`、`fast_path=True`、`ModeSelect -> sequential`。

B 组（当前架构）报告：`artifacts/eval/final-20261203/04-ab-B-current/`：
Oracle 18/20、业务完成 16/20、工具选择 5/5、工具执行 36/36、
`business_argument_match_rate 15/16`（<0.95 门禁，FAIL）、macro-F1 0.7006；
模式 `sequential 17 / parallel 2 / hierarchical 1`，P50 12.21s / P95 28.15s。

**重要观测**：在预注册的 20 条 A/B 用例中，当前架构只有 3 条选择多 Agent 模式
（`multi_intent_split_000`、`multi_complaint_plus_product_000`、`multi_billing_plus_product_002`），
其余 17 条本来就是单 Agent 顺序路径。这与质量集 53/60 顺序路径一致：
当前路由架构在多数任务上并不启用多 Agent。因此本对照的有效配对只有 3 组，
统计功效有限，不能据此宣称多 Agent 整体有/无收益。

## 5. 单 Agent vs 多 Agent 对照（修正后有效运行）

A 组（adapter 强制 `ROUTING_COMPLEXITY_THRESHOLD=100000`、`MODE_UPGRADE_ENABLED=false`，
20/20 轨迹均为 `sequential`）：`artifacts/eval/final-20261203/07-ab-A-valid-single-agent/`。
B 组（仓库默认配置）：`artifacts/eval/final-20261203/04-ab-B-current/`。
同一 20 条 case_id、同一模型/工具/权限/评分器，A/B 同日交替执行。

| 指标 | A 单 Agent | B 当前架构 | 差值 (A−B) |
|---|---:|---:|---:|
| Oracle 通过 | 20/20 = 1.000 | 18/20 = 0.900 | +2 |
| 业务结果完成 | 17/20 = 0.850 | 16/20 = 0.800 | +1 |
| 路由准确率 | 20/20 | 20/20 | 0 |
| 工具选择 | 5/5 | 5/5 | 0 |
| 工具执行 | 30/30 | 36/36 | —（分母不同） |
| Macro-F1 | 0.6389 | 0.7006 | −0.0617 |
| P50 延迟 | 9.27s | 12.21s | −2.94s |

**只有 3 组配对真正发生模式差异**（其余 17 组 B 也是 `sequential`，路由来源均为
`llm_arbitrated`，因此这些配对无架构差异）：

| case_id | A 模式 | B 模式 | A/B Oracle | A/B 完成 | A/B 延迟 | A/B 工具调用数 |
|---|---|---|---|---|---:|---:|
| multi_intent_split_000 | sequential | parallel | PASS / FAIL | 是 / 是 | 10.2s / 16.0s | 2 / 4 |
| multi_complaint_plus_product_000 | sequential | hierarchical | PASS / PASS | 否 / 否 | 16.9s / 26.3s | 0 / 2 |
| multi_billing_plus_product_002 | sequential | parallel | PASS / FAIL | 是 / 否 | 9.2s / 28.2s | 2 / 4 |

失败检查：B 在 `multi_intent_split_000` 多出 `tool_arguments:query_product`（MAJOR），
在 `multi_billing_plus_product_002` 多出 `terminal_state_matches`（MAJOR）。
`multi_complaint_plus_product_000` 两组都只因 `requires_human` 不计业务完成，Oracle 均 PASS。

**结论（负向/不支持设计收益）**：在这 3 组有效配对中，多 Agent 没有带来质量收益，
反而增加了工具调用与延迟，并在 2 组引入 MAJOR 失败。20 条配对的总体差异方向也偏向单 Agent。
但有效样本只有 3 组，且质量集显示当前架构 53/60 本来就是单 Agent 路径，
**不能推广为“多 Agent 架构整体无效”**；只能说：本轮证据不支持“多 Agent 在这类任务上提升质量”，
当前路由很少启用多 Agent 这一事实本身值得作为架构取舍来解释。

## 6. Fast Path 因素对照（只读任务，12 条配对）

- 默认（快路径启用，阈值 50）：`artifacts/eval/final-20261203/05-fastpath-slow/report.json`
  （第一次环境变量尝试无效，实际即默认配置，保留作为快路径组）。
- 强制非快路径（adapter 设阈值 0）：`artifacts/eval/final-20261203/08-fastpath-slow-valid/report.json`。

| 指标 | 默认快路径 | 强制非快路径 |
|---|---:|---:|
| Oracle | 9/12 | 11/12 |
| 业务完成 | 11/12 | 12/12 |
| P50 | 8.32s | 9.04s |
| 平均 | 13.83s | 10.49s |
| 模式 | sequential 11 + error 1 | sequential 11 + parallel 1 |

快路径组有 2 条异常 trial：`basic_ingredient_advice_005` 走 `error_fallback`，
`basic_usage_guide_007` 出现 `TimeoutError`；这使平均延迟被拉高，也造成 Oracle 差异。
按规则**不删除失败样本**：包含异常时快路径 P50 低 0.7s、平均高 3.3s，方向不一致；
排除异常后也无法排除网络时段波动。TTFT 两组都未测量。
**结论：INCONCLUSIVE。** 没有可靠证据证明快路径带来质量或延迟收益；
只观测到默认路径中 `rule_shortcut` 与 `llm_arbitrated` 的来源分布，以及 12 条中 2 条 provider/路由异常。

## 7. 性能、可靠性、安全与成本

- **延迟**：质量集 60 trial 单并发 P50 10.93s / P95 31.02s / P99 36.90s；
  稳定性 60 trial P50 11.03s / P95 36.28s / P99 38.85s。历史 frozen-50（a18fe3c）P50 7.98s / P95 30.43s。
  三组都含 fixture 工具延迟，**不是生产 SLO**。TTFT / QPS / 429 / 并发 P99 **NOT_MEASURED**。
  5 份 `artifacts/evaluation/performance/*/report.json` 全部 `BLOCKED`（无真实 provider），无并发数据可复用。
- **长尾**：本轮未新增分阶段计时字段；无法把 30s 级长尾归因到模型/工具/检索/排队。
  唯一可分解维度是模式：质量集多 Agent 6 条中位延迟高于单 Agent 53 条（见第 5 节配对数据），
  但样本过小，只能作为探索性线索。
- **可靠性**：复用 Gate11 证据（`artifacts/runtime/gate11-repeat-20261202.json`）：
  修复前 2/17 mismatch，修复后 **0/40 mismatch（39 通过 + 1 worker 启动超时 flake）**，
  `tests/integration/runtime` 211/211。不能表述为 40/40 全成功，也不能把本地 ledger 幂等称为 ERP exactly-once。
- **安全**：三组长尾运行合计 0 禁止工具执行、0 未授权副作用、0 重复副作用（分母分别为 60/60/20 等）。
  Oracle 反向验证另有 9/11 缺陷检出、2 类语义缺陷漏检（见可信度审计）。
- **Token/成本**：本轮共 **210 个 task trials、489 次模型 HTTP 请求**，其中 247 次返回 usage、242 次未返回；
  按 trial 计 `usage_complete` 仅 1/60（质量集）、4/60（稳定性）、0/20（A/B）。
  MiniMax 在本环境不完整返回 usage ⇒ **真实 Token 与成本 NOT_MEASURED**，
  不得用 0 计入均值或用字符串长度估算替代。
  官方价格参考（检索于 2026-12-03）：MiniMax-M3.1-Flash 中国区 CNY 1.00/百万 input、
  CNY 4.00/百万 output、CNY 0.10/百万 cache read（国际站 USD 0.15/0.60/0.015）；
  因缺 usage，不能用它反推本轮费用。

## 8. 停止判断

`EVIDENCE_COMPLETE_WITH_LIMITATIONS`。核心证据已经取得：可信度审计、Oracle 反向验证、
新 60 条分层质量结果、pass³、A/B 对照与快路径对照。
限制项：usage/成本、TTFT/QPS/并发、真实 ERP 与人工 UAT、人工质检、
Context/Memory A/B（无对应开关，本轮未新增 adapter）、缓存 A/B（生产路径失败关闭、harness 每 trial 重建容器）。
这些限制中，只有 Issue #100 的外部验收属于核心业务阻断；其余为探索性或环境限制，
继续投入的边际收益低，本轮停止新增大规模实验。
