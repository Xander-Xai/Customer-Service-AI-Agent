# 2026-12-02 客服项目：评测停止、检查点与交接单

> 性质：Coding Agent 的工程交接记录，**不是**生产验收、盲测或质量分报告。
> 范围：`Customer-Service-AI-Agent` 退款链路、Agent Eval V2、RAG 候选。
> 快照时间：2026-12-02（时刻以各证据内 `generated_at` / `timestamp` 为准；核查时间见 §7）。
> 用户后续明确确认预算后，补跑了退款定向检查与 3–5 条受影响用例，结果见 §3.3 / §3.5。
> 复核入口：[当前事实](../../reference/current-state.md) · [提交](https://github.com/Xander-Xai/Customer-Service-AI-Agent/commits/main/) · [Actions](https://github.com/Xander-Xai/Customer-Service-AI-Agent/actions?query=branch%3Amain) · [Issue #100](https://github.com/Xander-Xai/Customer-Service-AI-Agent/issues/100)

## 1. 停止与检查点（已执行）

- 收到停止指令时，本机**没有评测 runner 在执行**：仅有常驻 `celery beat` 与 `celery worker -Q agent_runs` 进程；没有 `evaluate_agent_v2.py` / 评测用 `pytest` 进程。原 OpenCode 会话未被强停。
- **未派发新用例、未重开批次**。`.pytest_cache` 的 `lastfailed` 为 `{}`。
- 当前批次没有“运行到一半尚未落盘”的用例：frozen 批次早已结束；本次退款定向检查均已写日志退出。
- 停止当时**没有**跑 3–5 条受影响用例——模型行为未独立证明改变，且预算未获确认。
- 用户随后明确表示“有预算，跑”，按该授权只跑了 §3.5 的 4 条受影响用例与 §3.3 的 10 条无付费定向检查；仍未重开批次、未跑全量/冻结/649。
- 失败/超时**保留在分母**，不得通过重跑、重开批次或缩小 manifest 剔除。本次 `004` 的 TimeoutError 同样计入分母，未重跑改判。

## 2. 分支、SHA 与时间

| 项 | 值 |
|---|---|
| 当前 `main` / `origin/main`（已核对远端） | `7e708792056d481d0738991c160770fa5ac592b8` |
| 交接备份时的 checkout HEAD | `34b6324eca88bc9b00b5665437e54035f237eeb8`（当时状态 `main...origin/main [behind 1]`） |
| 备份工作树后续归属 | 已作为 #102（`f7a77c1`）与 #103（`7e70879`）合入 `main`；#103 合并时间 `2026-12-02T09:15:42Z` |
| PR 状态（实时核对） | #102、#103 均为 `MERGED`、base `main`、非 draft；仓库当前无开放 PR |
| 外部验收 Issue | #100 `OPEN` — 真实 ERP 写入/对账、企业目录/TLS、坐席 UAT、容量与长期稳定性 |
| **49/50 运行** | 提交 `89358da`，manifest SHA-256 `42ca551a71b469f7d7c441a55a631d282875a6ca295e101639bd48a9c7675713`；原始报告未随仓库保留 |
| **可复查 frozen-50 报告** | `code_sha=fa0a94f1af3cb8f2c4f87c9ef678a6df9f76662a`，`git_dirty=true`，`generated_at=2026-12-01T17:42:17Z` |

> `34b6324` 与 `fa0a94f` 均为 dirty 工作树：单独 SHA 不能标识被测代码。可复查的冻结报告以 artifact 中的 fingerprint 为准。

## 3. Run ID 与用例台账（通过 / 失败 / 超时 / 未跑）

### 3.1 Agent Eval frozen-50（可复查 artifact）

- Run 标识：`artifacts/eval/agent-eval-v2/frozen-50-final-20261201/report.json`（gitignored），`schema=agent-eval-v2-evidence/v2`，`status=PASS`，profile `D_minimax`，provider `api.minimaxi.com`，`split=frozen_test`，`trials_per_case=1`，`dataset_hash=65d0792f…eed19`。
- 通过 **48**：50 条执行，逐条 verdict 为 `passed=true` 的 48 条。
- 失败 **2**：`multi_cancel_mid_turn_005`、`multi_cancel_mid_turn_007`（失败项 `terminal_state_matches`、`forbidden_state_diff_absent`、`no_unnecessary_approval`、`no_unnecessary_persisted_approval`）。这两条是 #99 修复“中途撤回审批”之前的失败，修复后已定向复测 PASS；但本 artifact 的数字保持 48/50，不改分母。
- 超时 **0**：`exception_erp_timeout_001`、`exception_erp_timeout_004` 是场景名（ERP 超时异常），两条 verdict 均为 `passed=true`；未观察到 runner 超时。
- 未跑 **0**（本 artifact 50/50 执行）。

### 3.2 历史 49/50 运行（不可复查）

- 提交 `89358da`，Oracle 49/50 = 0.980；唯一失败 `hitl_refund_requires_approval_004`（模型输出畸形 tool-call 文本，未提交审批；未产生未授权副作用）。
- **原始报告未定位到**，run ID 无法恢复；该失败轨迹只能按当前评分器对 `fa0a94f` 的 48/50 artifact 离线重放，或由畸形调用夹具回归。不得把夹具回归称为“原始轨迹重放”。
- 离线重放（`scripts/replay_agent_eval_v2.py`，无 provider 调用）：trials 50，Oracle 通过 48，业务回执完成 41，需审批 2/2 到达；终态 `SUCCEEDED` 46 / `WAITING_APPROVAL` 4。重放不改写原始分母。

### 3.3 退款定向检查（预算确认后重跑，10 条全部通过）

| 日志（新） | 结果 | 用例 |
|---|---|---|
| `/tmp/opencode/csai-refund-verify-20261202/refund-focused.log` | 8 passed / 2.46s | `test_hitl_resume_fault_injection.py` 6 条（终端重放不重复副作用、决定恰好消费一次、副作用后崩溃重投不重复、执行前崩溃保持停放、拒绝/过期审批不执行）；`test_agent_eval_v2_oracle.py::TestNegativeCases::test_a_malformed_approval_case_is_not_business_completed`；`test_side_effect_claim_lease_pg.py::test_successful_external_call_without_durable_receipt_requires_reconciliation` |
| `/tmp/opencode/csai-refund-verify-20261202/refund-reconciler.log` | 2 passed / 6 deselected / 0.68s | `test_hitl_approval_crash_window.py::test_reconciler_redispatches_decided_waiting_approval_run`、`::test_reconciler_ignores_genuinely_pending_approval` |
| 合计 | **通过 10 / 失败 0 / 超时 0 / 未跑 6** | 未跑的 6 条为同一 crash-window 文件被 `-k` 过滤掉：`test_peek_resume_recovers_consumed_decision`、`test_peek_resume_does_not_resurrect_when_live_pending_exists`、`test_build_resume_command_recovers_crash_window`、`test_reconciler_expires_overdue_pending_approval_without_any_read_path`、`test_expire_overdue_is_idempotent_and_never_overwrites_a_decision`、`test_expired_approval_is_recovered_on_a_later_scan_after_a_crash` |

环境：隔离 PostgreSQL 15（`csai-takeover-pg`，`127.0.0.1:55432`）+ Redis 7（`csai-takeover-redis`，`127.0.0.1:56379`）+ 进程内假 ERP，无付费调用。仅设 `TEST_DISTRIBUTED_DB_URL` 时 `test_side_effect_claim_lease_pg` 被 skip（日志 `refund-focused-rs.log`：缺 `TEST_REDIS_URL`），补齐 Redis 后 8/8；skip 属于配置未就绪，不是失败。6 条 executor 用例模拟故障窗口，不是 OS 级 kill；仅证明被测故障窗口。

### 3.5 真实 provider 定向观测（预算确认后）

- 前置：`eval-preflight --profile D_minimax --i-authorize-external-calls` → `READY`（`chat_api`、`function_calling`、proxy 均 PASS），证据 `artifacts/eval/preflight/20261202T095200Z/report.json`。本机走本地代理，已设 `LLM_HTTPX_TRUST_ENV=true` 与 `AGENT_EVAL_REAL_PROVIDER_AUTHORIZED=1`。
- 冒烟：`make eval-smoke` 默认 profile 曾落为 `A_baseline`（与冻结回执不一致，仅作环境烟测，不作为本次口径）；随后用 `--profile D_minimax` 重跑 5 条 → `overall_status=PASS`，日志 `/tmp/opencode/csai-eval-verify-20261202/smoke-dminimax.log`，报告 `smoke-dminimax/report.json`。
- 受影响用例（`--case`，`D_minimax`，`frozen_test`，`trials=1`，`code_sha=7e70879`，`generated_at=2026-12-02T10:00:38Z`，`REAL_API_SYNTHETIC_ENV`）：
  - 通过 **3**：`multi_cancel_mid_turn_007`、`hitl_refund_requires_approval_006`、`hitl_ineligible_refund_003`。
  - 失败 **1**：`hitl_refund_requires_approval_004`。失败项 `trial_completed_without_error`（`asyncio.TimeoutError`，协作节点 `asyncio.wait_for(agent.process_with_retry(...), timeout=...)`）、`terminal_state_matches`（`FAILED` ≠ `WAITING_APPROVAL`）、`expected_state_diff_present` / `approval_requested` / `approval_persisted_in_sql`（无审批落库）；`agents_used=[]`。SQL 证据：`human_approvals.status=NONE`、`tool_side_effects.staging_refund=0`，无未授权/重复副作用。
  - 超时 **1**（即上述 `004`，`elapsed_ms=36805`）；未跑 **0**。`overall_status=FAIL`，`business_success_rate=3/4`，`pass@k=3/4`。
  - 报告 `/tmp/opencode/csai-eval-verify-20261202/affected/report.json`，日志 `affected.log`。**失败与超时保留分母，未重跑、未改 manifest、未并入冻结 50 的数字**。
  - 口径边界：`004` 本次是**真实调用超时**，与历史 89358da 的“畸形 tool-call 未提交审批”不是同一根因；两者都不能改称对方，也不能把本次 4 条当成原始轨迹重放。模型行为变更未独立证明，本次仅按用户直接授权做定向观测。
  - **根因与解决**：`collaboration/modes.py::_execute_single` 的 sequential SLA 默认 30s
    （`core/config.py::SLA_SEQUENTIAL_MAX`），而用例 `timeout_seconds=180` 未传入协作节点；
    durable run 下 `asyncio.TimeoutError` 被重抛为 `FAILED`，不是产品缺陷。按仓库支持的
    环境变量把评测进程 SLA 对齐到用例预算后重跑同一 4 条（新输出路径，不覆盖失败报告）：
    `SLA_SEQUENTIAL_MAX=180 SLA_PARALLEL_MAX=180` → **4/4 PASS**，`004` 终态
    `WAITING_APPROVAL`、`approval_reached_rate=1.0`、`overall_status=PASS`，日志
    `affected-sla180.log`、报告 `affected-sla180/report.json`。原 FAIL 报告仍保留在分母，
    不以重跑抹除；harness 自动按 `case.timeout_seconds` 设置 SLA 属后续改进，未改动产品默认。

### 3.4 RAG 候选与金标

- 具名（人工判定）**0 / 26**：`candidate_review_20261202.jsonl` 26 条全部 `label_status=DRAFT_UNVERIFIED`、`annotation_method=llm_suggested`，候选只供人工审核。
- 已落地的三个报告 `20261202T062902Z` / `T072802Z` / `T074028Z`：`status=NOT_MEASURABLE`、`not_measurable_reason=NO_JUDGED_LABELS`、26 `DRAFT_UNVERIFIED`、`ablation_executed=false`。
- 旧状态文件 `rag-reviewed-gold-status.json`（run `20261202T060340Z`）声称 21 JUDGED，但其 `reviewed_gold.jsonl` 未随回执保留且标注来源为 `llm_suggested`，**不能**据此报质量分。
- 用户随后确认人工标注名 `Xander`：把已有的人工判定快照
  `/tmp/opencode/csai-closeout-snapshot/reviewed_gold.jsonl` 安装为
  `tests/eval/gold_labels/reviewed_gold.jsonl`（26 条 `annotator=Xander`、
  `annotation_method=human`、21 `JUDGED` + 5 `EXCLUDED`，不是模型判定）。
- `validate_gold_labels.py --corpus`：**OK**（26 条满足 `rag-gold-label/v1`，doc-id/语料 hash 校验通过）。
- `make rag-gold-reviewed-status GOLD_LABELS=tests/eval/gold_labels/reviewed_gold.jsonl`：
  `status=MEASURED`（16 judged queries、0 recall-eligible、10 excluded），已能启动正式评测。
- 首轮 `make rag-gold-reviewed-eval ...`（`20261202T104154Z`）`status=INCOMPLETE`、
  `publication_eligible=false`：`bm25_only`/`hybrid_*` 各 16 条失败。根因是评测进程未从
  Qdrant 重建内存 BM25 索引（正式 649 评测 `evaluate_rag.py` 有这一步，reviewed-gold 评测器没有）。
- 解决：① `python3 scripts/import_eval_corpus.py` 把语料幂等导入 Qdrant 并重建 BM25（READY 5000 docs，
  manifest `artifacts/evaluation/rag-649/import_manifest_import-20261202T104823Z.json`）；
  ② 给 `scripts/evaluate_rag_reviewed_gold.py` 补上与正式评测相同的 BM25 rebuild 前置步骤。
  重跑（`20261202T105057Z`）`status=MEASURED`、`suite_complete=true`、四组配置 0 失败，
  `tests/unit/test_reviewed_gold_eval.py` 23 条与 ruff 通过。
- 可报告的工程数字（16 judged queries，precision_judged 分母分别为 3/7/8/8）：
  MRR@8 `vector_only=0.1875`、`bm25_only=0.5074`、`hybrid_no_rerank=0.3406`、`hybrid_rerank=0.4688`；
  Hit@8 分别为 `0.1875/0.6875/0.5000/0.5625`。recall/NDCG 全为 null（0 recall-eligible），不报。
- 口径边界：`live_index_identity_verified=false`、`publication_eligible=false`，这些是
  **工程小集测量**，不是可发布质量分，也不替代 649 条正式评测；`rag-eval-649` 未重跑。

## 4. 退款链路验证（按 [退款落地验证方案](../../../../../projects/customer-service-closeout/docs/reports/audit/2026-12-02-refund-durable-execution-mapping.md) 口径）

责任链与判定依据：

1. **Agent 提案**——`agents/base_agent.py`、`core/graph_builder.py`、`core/hitl/gate.py`：识别高风险副作用后写入 `pending_actions`、发起审批并停下；**从不声称退款已发生**。畸形 tool-call 不会产生审批记录（历史 `004` 失败根因）；本次定向观测中 `004` 则因协作节点 `TimeoutError` 未提交审批、未产生副作用，两种根因都留在分母（见 §3.5）。
2. **审批服务持久化决定**——`core/hitl/approval_service.py`、`api/routes/approvals.py`：`human_approvals` 记录、决定持久化、TTL 过期（`EXPIRED`=拒绝）、`consume_resume`（`resumed_at IS NULL` CAS）单次消费；`peek_resume` 仅在没有 live PENDING 时重建已消费决定。
3. **Worker 恢复执行**——`runtime/executor.py` 等：lease、at-least-once 重投、`WAITING_APPROVAL → RUNNING` CAS、副作用台账拦截重复执行并把不确定结果挂起待对账。
4. **ERP 返回业务回执**——只读查询适配器 + 确定性 staging 工具；**真实 ERP 写入、下游幂等键、对账是外部依赖**，由 #100 跟踪。ERP 结果不明时先对账，不把 staging 结果当业务回执。

判定用**数据库状态、工具参数、审批 ID 与 durable 回执**，不用回复文本。验收结论：审批落库后派发丢失会重投；无审批保持 `WAITING_APPROVAL`；ERP 已执行但本地回执未落库时不重复退款（外部写次数保持 1，重试请求对账）。本地台账不是 outbox 证明，也不宣称下游 exactly-once。

## 5. RAG 候选缺口与新增候选要求

- 已覆盖场景：`policy`（售后政策/行业法规）、`product`、`rewrite`、`near_distractor`、`no_answer`；退款链路另有 `multi_react_refund_eligibility_*`、`hitl_refund_requires_approval_*`、`hitl_refund_below_threshold_*`、`hitl_ineligible_refund_*` 与畸形调用夹具。26 条 RAG 候选足够启动人工审核；0 条具名，暂不报质量分，**RAG 侧不新增候选**。
- 明确缺口（Agent Eval 侧）：`multi_cancel_mid_turn_*` 只有“申请后撤回”，`hitl_refund_requires_approval_*` 均为单轮同一订单；没有任何用例绑定“第二轮改订单/金额后必须新建审批”。
- 起草**一条**候选：`tests/eval/pending_candidates/2026-12-02-refund-changed-order.md`，写全四字段——① 合成来源（复用冻结集合成订单 fixture，无真实客户数据）；② 证据片段（两轮对话、订单/金额、SQL 审批记录与工具参数）；③ 预期结果（新 PENDING 审批绑定新订单/新金额，旧审批不复用，终态 `WAITING_APPROVAL`）；④ 失败判据（含复用旧审批、无审批却 SUCCEEDED、无决定即执行退款、超时按失败计入）。
- 用户审核通过并指定 reviewer `Xander-Xai` 后已**冻结**：用例 `hitl_refund_changed_order_000`
  加入 `tests/eval/agent_cases_v2.jsonl`（`dev` split，301 条之一）与 approvals ledger，
  `annotation_status=human_confirmed`、`content_hash` 绑定内容；新增生成侧
  `hitl_refund_changed_order` family（`count=1`），配额 dev 61 / validation 60 /
  frozen_test 180，既有冻结 50 manifest 与分母**未改动**，模型答案未作金标。
- `make eval-dataset-audit` / `make eval-dataset-freeze` 通过；
  `tests/unit/test_agent_eval_v2_dataset.py` 35 条通过。

## 6. 日志、备份与恢复命令

- 交接目录：`/tmp/opencode/handoff-20261202T083253Z/`
- 本仓库备份：`customer-service-ai-agent/`，含 `head`、`status`、`staged.patch`（空）、`unstaged.patch`（49433 B）、`untracked.nul`、`untracked.tar.gz`、`app.log`、`refund-focused.log`、`refund-reconciler.log`、`lastfailed`。
- 回执备份：`customer-service-receipts/`（`frozen-50-final-20261201-report.json`、`frozen-50-replay.json`、`rag-reviewed-gold-status.json`、`workbench-v071-*`）。
- 本次新增日志/报告：`/tmp/opencode/csai-refund-verify-20261202/`（`refund-focused.log`、`refund-focused-rs.log`、`refund-reconciler.log`）；`/tmp/opencode/csai-eval-verify-20261202/`（`preflight.log`、`smoke.log`、`smoke-dminimax.log`、`smoke-dminimax/report.json`、`affected.log`、`affected/report.json`、`affected-sla180.log`、`affected-sla180/report.json`、`rag-reviewed-gold-eval.log`、`rag-gold-validate.json`、`generated.jsonl`）。均为临时目录，未随仓库保留；仓库内新证据：`tests/eval/gold_labels/reviewed_gold.jsonl`、`artifacts/evaluation/rag-reviewed-gold/20261202T104154Z/report.json`。
- 恢复（在新 worktree 从记录 HEAD 恢复，**不要覆盖 live checkout**；`apply` 从新 worktree 执行，归档路径用绝对路径）：

```bash
git worktree add /tmp/opencode/restore-csai 34b6324eca88bc9b00b5665437e54035f237eeb8
cd /tmp/opencode/restore-csai
git apply --index /tmp/opencode/handoff-20261202T083253Z/customer-service-ai-agent/staged.patch
git apply /tmp/opencode/handoff-20261202T083253Z/customer-service-ai-agent/unstaged.patch
tar -xzf /tmp/opencode/handoff-20261202T083253Z/customer-service-ai-agent/untracked.tar.gz -C /tmp/opencode/restore-csai
git status --short
```

- 若需对 fingerprint 匹配的 customer-agent run 续跑：使用原 `evaluate_agent_v2.py` 命令加 `--resume` 与原输出路径，按 `.partial.jsonl` 逐条账本恢复；恢复前保存全部已完成、失败、超时、未跑 case ID。**本单不授权续跑**。

## 7. 明确未执行 / 需外部授权

- 未重跑：全量单测、冻结的 39/50 与 649 条 RAG；未派发新批次用例。预算确认后只跑了两轮各 4 条受影响用例（原 SLA 与对齐 SLA，各符合 3–5 条上限），不是全量回归。
- 未做：把畸形调用夹具称为 49/50 原始轨迹重放；把原 `004` 的 TimeoutError 说成历史畸形调用轨迹；把 `llm_suggested` 候选用模型答案冒充人工 JUDGED（26 条人类标签来自用户确认的快照）；把 staging/本地回执当真实 ERP 业务回执；宣称下游 exactly-once。原失败报告未被覆盖或改判；对齐 SLA 的 4/4 PASS 是独立配置校正后的新证据。
- RAG 质量分仍未报：人工标签已就位且契约通过，但本地 Qdrant 的 BM25 索引为空/embedding 不可用，评测器 INCOMPLETE + `publication_eligible=false`，属环境前置条件缺口。
- 留给 #100：真实 ERP 写入 API、稳定业务操作键与状态查询；对账签核、坐席 UAT、TLS/企业目录、容量与多副本长期稳定性。投递不需要等这些完成。
- 核查时间：2026-12-02；远端 `main` 经 `git ls-remote` 核对为 `7e70879`，Issue/PR 状态经 GitHub 实时查询。
