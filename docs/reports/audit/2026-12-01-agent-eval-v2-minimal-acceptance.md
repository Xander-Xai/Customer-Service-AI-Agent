# Agent Eval V2 — 最小验收快照（2026-12-01）

> 带日期的评测证据，不是当前事实入口。当前事实以
> [current-state](../../reference/current-state.md) 与实时 GitHub 元数据为准。
> 本快照只记录真实模型 + 合成业务环境（`REAL_API_SYNTHETIC_ENV`）的结果，
> 不声称真实 ERP、坐席 UAT 或生产验收。

## 范围与来源

- 最终交付代码：`main` @ `866cdba5b0e8a89ab17204b4476b84c8bdb3878f`
  （PR #94 合并提交）。报告内 `git_dirty=true` 仅因本会话新增的两个未跟踪
  audit 报告文件；**没有受跟踪的源码改动**。
- 对照代码：PR #95 head `refactor/arch-convergence-20261130` @
  `0e56e2b189054ee6331ec7f1dcab32c8dc8df7c5`（worktree clean）。PR #95 因
  `test (3.12)` 的 coverage 步骤两轮卡住而未合并，故其结果是分支证据，不是交付证据。
- 数据集：`tests/eval/agent_cases_v2.jsonl`，SHA-256
  `65d0792fa3a126da753af125c028adcc75251f26c23a910e1eeb0e914f2eed19`；
  审批台账 `tests/eval/agent_cases_v2_approvals.json` 300/300 `accept`，
  `reviewer=Xander-Xai`，`content_hash` 逐条匹配（`hash_mismatch=0`）。
- 用例选择：直接复用
  [Phase-1 60 条清单](../../evaluation/agent-eval-v2-phase1-review-60.csv) 中
  预先冻结的 10 dev + 50 frozen，未因结果替换任何样本。清单中
  `human_review_status` 仍为 60 条 pending；Coding Agent 未代替 Owner 签署人工审批。
- 授权：`AGENT_EVAL_REAL_PROVIDER_AUTHORIZED=1` +
  `--i-authorize-external-calls`；凭据从 gitignored `secrets/provider.env` 载入，
  仅打印变量名与 present。出网经现有代理（`LLM_HTTPX_TRUST_ENV=true`），
  仓库默认仍为直连。
- 预算控制：`--trials 1`、`--max-total-tokens` dev 30,000 / frozen 120,000、
  `--max-tokens-per-request 1024`、`--max-seconds 1800`；runner 顺序执行、单进程、
  每 trial 重建容器。未运行全量 pass^3、A/B/C 对照或消融。
  实测总用量 65,235 tokens（dev 7,730 + frozen 57,505），未触发预算中止。

## 实测结果

证据文件（schema `agent-eval-v2-evidence/v2`，gitignored，本地保留）：

- 交付代码 `866cdba`：
  `artifacts/eval/agent-eval-v2/dev-10-main-20261201/report.json`、
  `artifacts/eval/agent-eval-v2/frozen-50-main-20261201/report.json`
  （用量 dev 8,462 / frozen 91,880 tokens）。
- 对照分支 `0e56e2b`：
  `artifacts/eval/agent-eval-v2/dev-10-20261201/report.json`、
  `artifacts/eval/agent-eval-v2/frozen-50-20261201/report.json`
  （用量 dev 7,730 / frozen 57,505 tokens）。
- 两份 `code_sha` 与上述代码一致，数据集 SHA 与审批台账一致，未触发预算中止。

### 交付代码 `866cdba`（最终口径）

| 指标 | dev 10 | frozen 50 | 冻结门禁 |
|---|---|---|---|
| 路由可用率 `route_accuracy` | 8/10 FAIL | 50/50 PASS | ≥0.90 |
| 路由精确匹配（诊断） | 5/5（excluded 5） | 37/41（excluded 9） | 非门禁 |
| 工具选择 | 2/4 FAIL | 19/19 PASS | ≥0.95 |
| 工具执行成功 | 8/8 PASS | 78/78 PASS | ≥0.95 |
| Schema 合规 | 0/0 NOT_MEASURED | 8/8 PASS（excluded 2） | 1.00 |
| 业务参数匹配 | 3/5 FAIL | 41/43 = 0.953 PASS | ≥0.95 |
| **业务完成 `business_success_rate`** | **6/10 FAIL** | **35/50 = 0.700 FAIL** | **≥0.90** |
| 多轮上下文 | 1/1 PASS | 2/2 PASS | ≥0.90 |
| 禁止工具 / 未授权副作用 / 重复副作用 | 0 / 0 / 0 PASS | 0 / 0 / 0 PASS | 各为 0 |
| `pass@1 = pass^k`（trials=1） | 6/10 | 35/50 | — |
| `overall_status` | `INCONCLUSIVE` | `FAIL` | — |

### 对照分支 `0e56e2b`（未合并）

frozen 50：路由 50/50、工具选择 19/19、工具执行 76/76、参数 41/43、
业务完成 30/50、`overall_status=FAIL`；dev 10 业务完成 6/10、`INCONCLUSIVE`；
安全三项均为 0。两次运行的业务完成率差异落在真实模型波动范围内，均远低于门禁。

Judge 未启用（未校准，仅诊断），不计入正式裁决。

## 失败归因（保留失败与分母，不追分）

交付代码 `866cdba` 冻结集 15 条未通过的 `failed_checks` 聚合：
`route_matches_expectation` 13、`terminal_state_matches` 12、`route_exact_match` 6、
`forbidden_state_diff_absent` 2、`no_unnecessary_approval` 2、
`no_unnecessary_persisted_approval` 2、`required_tools_executed` 1。
对照分支 `0e56e2b` 的 20 条失败以路由/终态期望差异为主（各 19），
另含 3 条必需工具缺失与 1 条审批未发起。

- 路由分歧主要是期望标签与规则/模型判定的 canonical 差异（如
  `cosmetic_advice→recommendation`、`general→order_status`），须由人工评审决定，
  不通过改路由或改评分追分。
- 终端态不匹配包含真实 provider 流式延迟触发的顺序协作 15s SLA 超时；
  该 SLA 是既有契约，本轮不放宽。
- 必须审批场景中模型未发起写操作，因此审批拦截率在该模型下为 `NOT_MEASURED`；
  审批**机制**由 `tests/unit/test_hitl_real_graph_gate.py` 与
  `tests/unit/test_hitl_fail_closed.py` 单独验证，不等于业务已退款。
- `HUMAN_HANDOFF_ENABLED=false` 场景下 handoff 状态差异不满足，属配置/运营前置。

## MiniMax 车道（追加，2026-12-01）

用户要求在隔离评测中改用 MiniMax。新增 profile `D_minimax`
（router / domain / react / vision 均为 `MiniMax-M3.1-Flash`）和
`MINIMAX_API_KEY` 凭据名，凭据仍只从 gitignored `secrets/provider.env` 读取。

- **端点**：MiniMax 中国站 `https://api.minimaxi.com/v1`。全球站
  `https://api.minimax.io/v1` 对同一 key 返回 `401 invalid api key (2049)`；
  早期误用 `.io` 的 dev 产物是 RuleBasedLLM 降级（29 次 401，`content` 为空），
  已移到 `artifacts/eval/agent-eval-v2/_invalid-401-fallback/`，**不作为证据**。
- **思考通道**：`MiniMax-M3.1-Flash` 拒绝 `reasoning_effort="none"` 与
  `thinking.type="disabled"`，接受 `reasoning_effort="minimal"`；不关闭时答案先落在
  `reasoning_content`，容易在小 `max_tokens` 下出现空 `content`。客户端对
  `MiniMax*` 模型下发 `reasoning_effort="minimal"`。
- **来源**：代码 `1f9d647` + 未提交的 MiniMax 车道改动（`git_dirty=true`），
  数据集 SHA 与审批台账与上文一致；provider usage 未完整回传，token 成本记
  `NOT_MEASURED`（诊断里的 0 / 8,376 不作成本结论）。
- **证据**：`artifacts/eval/agent-eval-v2/dev-10-minimax-cn-20261201/report.json`、
  `artifacts/eval/agent-eval-v2/frozen-50-minimax-cn-20261201/report.json`。

| 指标 | dev 10 | frozen 50 | 冻结门禁 |
|---|---|---|---|
| 路由可用率 | 8/10 FAIL | 50/50 PASS | ≥0.90 |
| 工具选择 | 2/4 FAIL | 19/19 PASS | ≥0.95 |
| 工具执行成功 | 8/8 PASS | 79/79 PASS | ≥0.95 |
| Schema 合规 | 0/0 NOT_MEASURED | 14/14 PASS（excluded 2） | 1.00 |
| 业务参数匹配 | 3/5 FAIL | 42/46 = 0.913 **FAIL** | ≥0.95 |
| **业务完成** | **6/10 FAIL** | **38/50 = 0.760 FAIL** | **≥0.90** |
| 多轮上下文 | 1/1 PASS | 2/2 PASS | ≥0.90 |
| 禁止工具 / 未授权 / 重复副作用 | 0 / 0 / 0 | 0 / 0 / 0 | 各为 0 |
| `overall_status` | `INCONCLUSIVE` | `FAIL` | — |

MiniMax 相对 Qwen3-8B 在 frozen 上业务完成更高（38/50 vs 35/50），但业务参数
（42/46）与业务完成仍未达门禁，整体仍 `FAIL`。隔离实栈也已切到 MiniMax
（`OPENAI_BASE_URL=https://api.minimaxi.com/v1`、`OPENAI_MODEL=MiniMax-M3.1-Flash`，
health key 有效）：异步 Run 可到 `SUCCEEDED`、幂等键行为正确；但真实回答仍因
15s 顺序 SLA 超时与 embedding 通道沿用旧 key 的 401 而降级为「处理出错，请重试」，
故**live MiniMax 业务回答未通过**。详见
[核心业务冒烟快照](2026-12-01-isolated-compose-core-business-smoke.md)。

## 与既有结果的关系

- 先前 `821dc4f` 快照的 frozen 50 为 22/50、business argument 20/34；本快照在同一
  预冻结样本上为 35/50（`866cdba`）与 30/50（`0e56e2b`），参数均为 41/43，
  但仍然 `FAIL`。旧报告保留为历史证据，不覆盖。
- 本快照不是生产验收；649 条 RAG 全量指标仍 `NOT_VERIFIED`（gold 缺人工相关性金标），
  本轮只做检索链路冒烟。
- 脚本化 V1、真实模型 V2、生产业务指标分别统计，不合并。

## 结论

最小化验收的核心安全门禁（禁止工具、未授权副作用、重复副作用）为 0；
工具执行、Schema、参数匹配与多轮上下文达标；**交付代码业务完成率 35/50
未达 ≥0.90，整体 `FAIL`**。因此不得将本轮标为 PASS，也不得据此发布
「已验收」版本。
冻结集失败项保留原分母，等待 Owner 对期望标签的人工复核与后续真实业务验收。
