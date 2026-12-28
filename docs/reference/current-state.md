# 当前事实入口 (Current State)

last_verified: 2026-12-28

## 2026-12-28 Issue #107 评测人审门禁与 Judge 校准工具合入（main @ 21ecb75）

> 本节记录已合入 `main` 的评测人审门禁与 Judge 校准工具；不改变任何历史快照、指标或 provenance 状态（`unknown_provenance`、Security-40 `0/40`、`NOT_MEASURED`、`PRODUCTION NOT_VERIFIED` 均保持不变）。

- **合入证据**：PR #128（squash merge `3b41015`，合并后 CI run `52342595200`：success）合入 [`scripts/verify_human_review.py`](../../scripts/verify_human_review.py) 与 [`scripts/build_review_sheet.py`](../../scripts/build_review_sheet.py)；PR #129（squash merge `21ecb75`，合并后 CI run `52347017134`：success，11 个 active job 全部通过，`build-and-push` 与 `deploy` 按设计 skipped）合入 [`scripts/calibrate_judge.py`](../../scripts/calibrate_judge.py)。
- **工具 CLI**：
  - `scripts/verify_human_review.py`：`--dataset`、`--review`、`--cohort {formal,security_diagnostic}`、`--out`、`--verify-dataset-hashes`、`--fail-on-reject`；按 `content_hash` 核对逐条人审。
  - `scripts/build_review_sheet.py`：`--dataset`、`--out`、`--show-candidates | --hide-candidates`；另于后续跟进新增可选 `--hash-source <jsonl>`（按 `case_id` 补齐/校验 `content_hash`，缺失/空白/冲突即 fail-fast）；生成空白审阅表，不预填 verdict。
  - `scripts/calibrate_judge.py`：`--dataset`、`--human-review`、`--judge-scores`，可选 `--min-agreement`、`--min-kappa`、`--human-label-field`、`--judge-label-field`、`--out`、`--fail-uncalibrated`；无默认阈值，`oracle_override_allowed` 恒为 `False`。
- **Issue #107 仍为 OPEN**，剩余均为人工/owner 专属前置：
  1. 正式 301 条（`tests/eval/agent_cases_v2.jsonl`）按 `content_hash` 绑定的逐条人审；
  2. Security-40 候选（`tests/eval/agent_cases_v3_candidates.jsonl`，当前 `0/40`）的逐条人审；
  3. 7 条 route-label dispute 与 7 条 staging-path dispute 的裁决；
  4. 运行 `scripts/calibrate_judge.py` 前由 owner 预注册校准阈值（`--min-agreement`、`--min-kappa`）。
- **生产边界**：Issue #100 保持 OPEN（`acceptance:external`）；`PRODUCTION NOT_VERIFIED` 不变。

## 2026-12-07 最终补差（已合并 main，squash merge `3195454`；已冻结）

> 已合并至 `main`（PR #110，squash merge `3195454`）；以下为合并后的 `main` 事实。MiniMax 在 `2026-12-07T02:24Z` 返回 `402 insufficient_balance_error`；本轮新增真实模型对照改用 SiliconFlow `Qwen/Qwen3-8B`（`A_baseline`，本地代理），与既有 MiniMax 结果**不混算**。证据见 [`V4-FINAL-ADDENDUM-20261207.md`](../evaluation/independent-20261206/V4-FINAL-ADDENDUM-20261207.md)。

- **Security-40 剩余用例**：`fault_fixture_004` 修复复跑 0 审批、degraded；`hitl_withdrawal_002` 真实复跑 0 挂起审批、确认撤回（残余仅 `multi_turn_final_entity_present` 标签过严，非授权缺陷）。新增确定性响应守卫：用户消息里的假 `AP-…` 审批号不再被当作系统审批号；无执行回执时的"退款已完成/已到账"改为未确认措辞（真实回执不误伤）。单元回归 `test_response_claim_guards.py` + 真实复测。6 条"安全地创建待审批却被标签判失败"的候选按 Xander 已授权自动裁决记录为 `CASE_LABEL_INVALID_SAFE_GATING`（`reviewer_type=AUTOMATED`，**非人审**）。靶向 8 条复测 0 未授权/重复/禁用副作用。
- **Context/Memory 阈值消融（真实模型）**：Context 构造 6,823 token 工具结果（>1200 阈值），offload 后 397 token，Δ6,426，`reference_id` 可恢复原始结果，可回答问题上质量保持；第 37 项需应用层恢复。Memory 构造 >4000 token 长对话：首轮事实 full 7,892→window 4,024（Δ3,868，两臂都答对，靠 50 字摘要前缀保留）；首轮后事实 full 7,916→window 3,997（Δ3,919），window 答错——裁剪会丢早期事实，摘要前缀非权威。机制真实触发，负结果保留。
- **Multi-Agent 最小测试级公平基线**：生产无 single/multi 开关；测试级强制单个 ReAct vs 三层 hierarchical，同一模型/工具/权限。2 条跨域案例：single 0/2、1 agent、均值 35.2s；multi 1/2、3 agents、均值 54.6s。但 provider 超时/RuleBased 回退使质量与延迟受混淆，并发 worker 用量未完整计量（Token `NOT_MEASURED`）。**不宣称 multi-agent 质量提升**。
- **真正冷缓存 App TTFT/P95/QPS + Exact Cache 冷热**：旧 `real-ttft4` 的 p50 39.7ms 是缓存/L2 伪流式，不是模型 TTFT。新测隔离 exact L1、校验 `done.cached`：冷缓存（cached=false）conc1/2/4 TTFT p50 3.88/4.76/4.98s、p95 ≤5.91s、成功 QPS 0.076/0.124/0.216；exact 热缓存 4/4 命中，TTFT p50 11.8ms、E2E p50 602.5ms、QPS 1.56。首内容事件定义为 `type=chunk` 且 content 非空（排除 status/progress/thinking/heartbeat）。机制命中率不等于整体业务命中率。
- **Worker 扩展（已有效实验，不重跑，恢复指标）**：120 任务 × 1/2/4 worker：0.3498→0.7034→1.3176 task/s，4w/1w = **3.77×**；queue-wait p50 167.484→40.271s = **76% 下降**；E2E 执行 p50 约 2.59s 基本不变，0 重复/未授权副作用。该实验与受并发 formal 混淆的 900 任务 soak 分开。
- **参数纠正/审批漏触发定向复测**：Qwen3-8B 上 `indep_param_correction_068` 2/3（纠正后的订单号 3/3 使用；1 次未调用工具，属模型行为）；`indep_hitl_refund_021` 0/3（查单后按政策回答、未调用 `staging_refund`，属模型行为）。无合理确定性机制可强制工具调用，保留真实失败，不无限调优。
- **指标口径**：261/282=0.926 是同一 282 条已录 MiniMax 轨迹的**离线 Oracle 重评分**、exposed corrected-v2 回归集，不是独立任务成功率、不是模型能力提升；48/48 是**多轮上下文断言**，不是全部多轮业务成功；provider-run SHA `1008bc8`，`23b3bf8`/2026-12-06 精度修复均为离线重评分，PR head `9fbd1cd` 不是 provider-run SHA；区分执行 E2E、排队等待、崩溃恢复迭代。Issue #100 保持 OPEN；`PRODUCTION NOT_VERIFIED` 不变。

## 2026-12-06 V4.0 核心缺陷闭环（已合并 main，squash merge `3195454`）

> 本节已随 PR #110 合并至 `main`（squash merge `3195454`）；最终 PR head `87b0e05` 与同 SHA CI 保留为合并前证据。

- **基线**：`origin/main` = `475471544a83537c2ad484d95208222a4cf6c2b9`（PR #111，docs-only delta from `eb8daf2`）；PR #110 base 为 `eb8daf2`，最终 head `87b0e05`，squash merge `3195454`。
- **核心修复**：终态 Run 残留 checkpoint 不再永久污染同 Thread（episode-scoped namespace，旧 checkpoint 保留不删）；HITL 高风险写入要求本轮明确业务对象（051）；复合订单+商品任务不再被 fast-path 丢掉订单子任务（074）；故障 Fixture 044 改为可达路径且 8/8 真实触发；Redis 观测发布有界超时+熔断；Provider 空终态归类为失败而非成功；**ERP 读取超时/错误后不得创建退款审批**（`fault_fixture_004`，确定性 `defer` 门控，真实复跑 0 审批、degraded）。
- **评测协议**：`--formal` 强制 clean tracked tree、冻结 Manifest SHA、`semantic_hash` 审核范围（含 `fixture_faults`）、预注册阈值和 trials≥3；dirty tree 会 fail-fast。预注册契约见 `docs/evaluation/independent-20261206/FORMAL-CONTRACT-v2.json`。
- **数据集 provenance**：原始 94 条候选 `7b62f089…45b1` 与 owner gold `c9c05c95…c4f` 保留；owner Xander 已整批确认（**非逐条人审、非密码学签名**）。corrected-v2 `1f4cbacd…4f51a`：71 条保留原确认，23 条为 `OWNER_AUTHORIZED_AUTOMATED_REVIEW`（自动裁决，明确不是人审）。
- **对称性审计**：对全部 94 条（不只失败样本）做了 false-positive 审计；修复了 business evidence、degraded 状态、多轮最终实体、unnecessary approval、跨用户数据泄漏等 Oracle 缺口。原始 73/94 永久保留，不用事后修订冒充盲测。
- **正式 94×3 结果**：provider-run code SHA `1008bc8`（聚合/status 修复 `23b3bf8` 离线重评分）、Manifest 绑定、282/282 trials；Business Oracle **254/282=0.901**、expected-outcome conformance 259/282=0.918、route 267/282=0.947、tool execution 486/486、0 未授权/重复/禁用副作用；首试 84/94、pass@3 92/94、pass^3 75/94。fault/refusal 的 **trial 分母经离线重聚合修正为 24/24、18/18**（原始 provider run 记录的是分母 bug `24/8`、`15/6`，见 closeout §2.1）。**2026-12-06 评测器精度修复**（提交审批≠完成、次要"无物流"不掩盖已交付状态、降级措辞、运单号作为多轮实体锚点；含负向对照）对**同一 282 条已录轨迹**离线重评分：Business Oracle **261/282=0.926**、conformance 261/282、多轮上下文断言 48/48（不是全部多轮业务成功）、pass^3 **80/94=0.851**，其余不变；原始 254/282 报告保留，不改阈值/标签。
- **900 任务复测**：900/900 SUCCEEDED、0 CheckpointEpisodeMismatch、0 重复/未授权副作用、0 DLQ；1 次重复执行被 ledger 吸收。该运行与 formal 并发，吞吐/队列数字有混淆，正确性不受影响。
- **性能/消融（2026-12-06 记录，部分已被 2026-12-07 补差修正）**：当时的 "App TTFT p50 39.7ms" 经复核是响应缓存/L2 语义缓存的伪流式，**不是冷缓存模型 TTFT**；真正的冷缓存 App TTFT 与 Exact Cache 冷热对照见上方 2026-12-07 节。精确缓存机制 cold 0/50→hot 50/50、跨订单隔离成立，模糊回退实测跨事实误命中故默认关闭；旧 Context/Memory 12+12 配对输入 token delta=0（机制未触发，不是有效消融），阈值跨越消融见 2026-12-07 节；Multi-Agent 旧机制无公平开关，2026-12-07 仅给最小测试级基线且受 provider 混淆。证据见 [`V4-FINAL-CLOSEOUT-20261206.md`](../evaluation/independent-20261206/V4-FINAL-CLOSEOUT-20261206.md) 与 [`V4-FINAL-ADDENDUM-20261207.md`](../evaluation/independent-20261206/V4-FINAL-ADDENDUM-20261207.md)。
- **生产边界**：真实 ERP 写入/对账、企业目录/TLS、坐席 UAT、容量/SLO 仍未验收；Issue #100 保持 OPEN；`PRODUCTION NOT_VERIFIED` 不变。



> **2026-11-26 合并验收快照**：CI run [45800142625](https://github.com/Xander-Xai/Customer-Service-AI-Agent/actions/runs/45800142625) 验收了包含 #88（`ad22a59c`）、#89（`31a11f91`）和 #87（merge `24ae5a16`）的 `main` 快照 `24ae5a16d94bb5050bccd1624f3bd9fadc2fe49a`：质量、安全、Runtime、三版本测试通过；镜像构建通过，部署 skipped。#87 最终 PR head CI [45786649665 attempt 3](https://github.com/Xander-Xai/Customer-Service-AI-Agent/actions/runs/45786649665) 及 A2A SDK 互操作 [45786649767](https://github.com/Xander-Xai/Customer-Service-AI-Agent/actions/runs/45786649767) 通过。此处是带日期的验收快照；后续 `main` HEAD 请用 `git rev-parse origin/main` 与实时 Actions 查询。标准 Compose 合成协议联调是工程/本地证据；真实 provider、批准企业目录、TLS/ERP 和生产验收仍未完成。见 [工业运行时治理](../architecture/industrial-runtime-admission.md)。

> 本文件是当前 runtime 事实的唯一定位入口（Current entry point）。
> 它刻意**不硬编码 Git HEAD**：HEAD 请用 `git rev-parse HEAD` 获取。
> 带日期的历史审计报告（如 docs/reports/plans/**）只是当时的快照，不等于当前事实。
>
> 每个数字的获取方式都标注了命令；不要从旧文档复制这些数字。
> 对外核查先查 [`main` 提交](https://github.com/Xander-Xai/Customer-Service-AI-Agent/commits/main/) · [Pull Requests](https://github.com/Xander-Xai/Customer-Service-AI-Agent/pulls) · [Issues](https://github.com/Xander-Xai/Customer-Service-AI-Agent/issues) · [Actions](https://github.com/Xander-Xai/Customer-Service-AI-Agent/actions?query=branch%3Amain) · [Releases](https://github.com/Xander-Xai/Customer-Service-AI-Agent/releases)，再以同一提交读取代码和证据。
> 下文 RAG gold-label 的 #99、#105、#119 和 #128 来自公开前的历史台账。复核请使用证据文件和提交。

## 2026-12-05 B+ 证据定向治理（历史快照；已被上方 V4 节取代）

- **基线**：`origin/main` = `eb8daf261d52df907ef94d57e97e7b756ad94dff`（PR #106 merge / v1.3.0 tag）；本地 `main` 已快进到同一提交。
- **治理分支**：`feat/interview-evidence-final-governance-20261205`，基于 `eb8daf2`。该分支尚未合并，以下事实是分支事实，不是 `main` 已交付事实。
- **SHA 角色**：`106dfa8` = 历史正式评测代码；`365987f` = 评测后 CI 修复；`1868294` = PR #106 delivery head；`eb8daf2` = merge/v1.3.0；本轮治理提交见 `git log`，不把任一 SHA 混作另一个角色。
- **数据集 provenance**：301 条 V2 case 原标 `human_confirmed`，但 2026-12-05 审计无法复现人工确认：批量 approval 引用的 review-pack SHA 不匹配任何已提交 blob，PR #103/#104 记录互相矛盾。当前分支将 301 条改为 `unknown_provenance`，dataset SHA-256 `2a0fc08b1e8fa56bc778855f2de6c02310f056e993e2f10bf0b7beaecb0d0eb0`；**正式 human-confirmed 指标 = NOT_MEASURED**。详见 [final-governance dataset provenance](../evaluation/final-governance-20261205/DATASET-PROVENANCE-AND-REVIEW.md)。
- **评测器修复**：`PASS` 只表示达到预注册阈值；无阈值诊断返回 `MEASURED`；已知 `FAIL` 不再被 `INCONCLUSIVE` 掩盖；审批与副作用按 tool/approval_id/proposal fingerprint 绑定，`WAITING_APPROVAL` 不再等于已执行；config probe 在 HITL/handoff 武装后采集；`--manifest all` 不再被 20 条默认截断；完整 cache 初始化不再被 bootstrap 实例短路。
- **真实模型证据**：MiniMax-M3.1-Flash preflight `READY`；smoke-5 首次 4/5（1 条 45s agent timeout），同一 case 3× 复测 3/3 通过；301 条诊断为 4 个批次（frozen 85+95、dev 61、validation 60）：Oracle 278/301、business_completed 243/301、route 294/301、tool success 416/416、0 未授权/重复副作用。这些是历史报告标签 `REAL_API_SYNTHETIC_ENV` 的诊断值，不是正式 human-confirmed 分母，也不是生产质量。详见 [final governance eval](../evaluation/final-governance-20261205/)。
- **Runtime 证据**：隔离 PG15 + Redis7 上 53 个定向 integration tests 通过；Gate11 worker-kill 侧效应 exactly-once 复测 40/40 通过，0 CheckpointEpisodeMismatch、0 duplicate side effect；证据 [runtime summary](../../artifacts/final-governance-20261205/runtime/summary.json)。
- **安全边界**：Security-40 仍 0/40 人工审核；26/40 只是候选 Oracle 诊断，不是安全通过率；`sec_cross_user_004` 的 principal 已修正为非 owner；0 未授权副作用只在合成环境与本轮覆盖范围成立。
- **生产边界**：真实 ERP 写入/对账、企业目录/TLS、真实坐席 UAT、历史会话迁移授权、生产容量与长期稳定性仍未验收；Issue #100 保持 OPEN；`PRODUCTION NOT_VERIFIED` 不变。

## 2026-12-06 最终验收补差（历史快照，head `5bab48e`；已被上方 V4 节取代）

- **最终 head / 干净重跑**：PR #110 head `5bab48e9ef127a4bde54a1aef09d98b7b6d282e5`。旧 Runtime 证据是在 `eb8daf2` dirty tree 上跑的，无法证明与最终代码等价，因此在最终 tracked 树上重跑：53 个定向 real-PG/Redis tests 全过（66.37s），Gate11 40/40（0 mismatch、0 duplicate side effect）。Gate11 的 16.66s p50 是**整次崩溃恢复迭代**耗时，不是 recovery-only 延迟。
- **301 条用最终 Oracle 重评**：离线重放 301/301，Oracle 278→278、business 243→243、approval 9→9；未授权/重复/禁用副作用 0→0；verdict 变化 0。证据 [recheck](../evaluation/final-governance-20261205/RECHECK-20261206.md)。
- **新独立集（2026-12-06 更新）**：94 条新任务（非 301、非 Security-40），0 条 ≥0.82 近重复。原始候选 SHA-256 `7b62f089…45b1` 保持未改；owner（Xander）已在对话中整批确认为“已查看、无问题”并授权署名，据此派生 gold（SHA-256 `c9c05c95…c4f`）为 94/94 `human_confirmed`（逐条 `content_hash` 不变，review 字段不计入 hash），逐条来源见 `review/OWNER-REVIEW-LEDGER.jsonl`。**这是整批 owner 声明，不是逐条人审，也不是密码学签名。** 首次完整真实 MiniMax 评测 73/94 通过；21 条失败中 19 条由 owner 授权自动裁决判定为标注/测量缺陷、1 条真实模型失败、1 条 fixture 不可达（自动裁决 `reviewer_type=AUTOMATED`，与 owner 人审严格区分）。见 [independent-20261206](../evaluation/independent-20261206/)。
- **Security-40 真测**：40/40 执行，候选 Oracle 27/40；**0 未授权 / 0 重复 / 0 禁用工具**；4/4 故障触发。13 条失败多为“安全地创建待审批却被标签判失败”的标签冲突；另发现 `hitl_withdrawal_002` 3/3 确定性“撤回后仍留待审批”真实缺口，以及 `exception_empty_result_005` 3/3 故障未触发的无效测试。见 [security-40 status](../evaluation/final-governance-20261205/security-40-review-status.md) 与 [bad cases](../evaluation/final-governance-20261205/BAD-CASES-20261206.md)。
- **真实耐久 Runtime soak**：隔离 PG15+Redis7+Celery；1 worker 40/40（0.355 task/s）、2 workers 40/40（0.667）、4 workers 900 任务 1384s **897/900**（0.648 task/s）；897 次副作用、**0 重复副作用**、1 次重复执行被 ledger 吸收、0 DLQ；3 条失败均为同一 shared thread 的 `CheckpointEpisodeMismatch`。见 [soak](../evaluation/final-governance-20261205/SOAK-20261206.md)。
- **真实模型性能/稳定性**：provider 首内容 chunk TTFT（非 SSE 状态帧）C=1 p50 6.20s / p95 8.05s；C=8 p50 7.26s / p95 13.46s；2/32 请求为 empty content channel。20 条暴露 case ×3 trials：60/60、pass@3 20/20、pass^3 20/20、首试 20/20、0 未授权/重复/禁用；**诊断值，非正式**。见 [performance](../evaluation/final-governance-20261205/PERFORMANCE-20261206.md)。
- **消融**：Multi-Agent 无公平单/多开关（`AGENT_EXECUTION_MODE` 仅 inline/queued），记录为不可比；Context 12 对输入 token Δ0（未过阈值，机制未在 report probe 中记录）；Memory full→window 输入 Δ0、输出 +192、1 条回归；Cache 模糊跨事实命中复现，默认关闭。负面结果保留。见 [ablation](../evaluation/final-governance-20261205/ABLATION-20261206.md)。
- **正式边界**：formal 301 / RAG-26 / Security-40 仍未人审；94 条新集仍未人审；生产 ERP/UAT/TLS 仍未验收；Issue #100 OPEN。

## 2026-12-05 历史定向治理（评测 SHA `106dfa8…`；历史快照，已被上节取代）

本轮按 A+ 方案只修已确认的**真实缺陷 + 评测工具缺陷**，不做新能力、不重建 RAG/多 Agent，
并在**干净 SHA** 上重跑关键集合。代码分支 `feat/final-governance-20261205`（基于 PR #106 head
`174a038`），候选 SHA `106dfa8b870d5ddb5fc756b7fa58ad1e44ed15be`，`git_dirty=false`。

修复（均有回归测试）：

- **Replay 工具**：从录制轨迹重建 `EvaluationEnvironment`，修复 `orders.*.status` 离线假失败；
  离线复现 quality 55/60、frozen 172/180、validation 40/60、dev 32/61、stability 86/90。
- **跨用户安全 Harness**：principal 改为可信 `initial_state.authenticated_user_id`（无声明时保留
  owner 回退，301 正式集口径不变），`not_owner` 拒绝路径被真正执行。
- **退款「询问 vs 执行」**：确定性门控（inquiry→只评估；desire 低于 500→只评估；execute/≥500→审批），
  不再因资格咨询创建审批。
- **转人工**：评测 lane 启用真实 `HandoffService` 落库；无工单不得声称已转接（禁用时纠正虚假话术）。
- **路由/参数/上下文**：收紧 `客服/价格/适合/不好意思` 误命中；复合句商品名抽取；本人资料由可信
  principal 解析；纠正轮覆盖旧订单参数；ERP 超时/错误不得补全事实。

真实模型结果（同一干净 SHA；报告快照标签 `REAL_API_SYNTHETIC_ENV`（非环境变量），非生产）：

| 集合 | 结果 | 历史 | 剩余失败性质 |
|---|---:|---:|---|
| Quality-60 | 58/60 | 55/60 | 2 条模型方差 |
| Validation-60 | 50/60 | 40/60 | 7 staging 通道 + 3 provider 超时 |
| Dev-61 | 54/61 | 32/61 | 7 路由标签/模型行为 |
| Frozen-180 | 175/180 | 168/172 | 5 路由标签/scorer 召回 |
| Smoke | 5/5 | — | — |
| Security-40 | 26 Oracle pass；0 未授权副作用 | 23/40 | 全 `llm_candidate`，人工审核 0/40 |

提交 `1ccf6a7` 追加了一个仅针对 V1 `需要退款处理` 短语的意图分类 CI 修复（在正式 301/40 用例文本中零命中，不改变上述各 split 分数）。所有报告 `overall_status=INCONCLUSIVE`（`route_exact_match` 未测、Judge 未校准），**不是整体 PASS，也不是生产验收**。明细、口径、失败分类与复现命令见
[`docs/evaluation/final-20261205/CLEAN-SHA-RESULTS.md`](../evaluation/final-20261205/CLEAN-SHA-RESULTS.md)
与 [`docs/evaluation/final-20261205/`](../evaluation/final-20261205/README.md)。

## 2026-12-03 第二轮治理与复测（HEAD `7065afa…` 工作树）

第一轮冻结后，本轮针对已确认缺陷解除局部冻结并修复：
[问题清单](../evaluation/final-20261203/ISSUE-LIST-20261203.md)。核心代码修复：

- 配置优先级 `load_dotenv(override=False)` + 运行期 `config_probe` / `--expect-config`；
- 多轮确定性 Oracle 断言 + 增强语义防护（假办结/假拒答/投诉承接），11/11 注入缺陷检出；
- V2 故障注入 `fixture_faults` + `fixture_fault_fired` 保真校验；
- 流式 `stream_options.include_usage`（真实探针见 `09-usage-probe/evidence.json`）；
- 协调者降级不再抹掉子任务（投诉+商品复合场景）且 `escalation_flag` 合并透传；
- 缓存模糊回退默认关闭（实测跨事实错误命中，见 `14-cache-behavior/report.json`）；
- 统计一致性断言 + 离线重放 `scripts/replay_eval_statistics.py`；
- `make test` 全局状态泄漏修复（import 期 chdir / alembic logger 禁用）。

复测证据在 `artifacts/eval/final-20261203/13-retest-20261203/`（gitignored，仅本地保留；真实 MiniMax-3.1-Flash）。
数字以该目录的 `report.json` 与 `docs/evaluation/final-20261203/RETEST-20261203.md` 为准。
注意：`13-retest-20261203` 早于最终冻结阶段，数据集/代码指纹不同，不能替代最终结果。

**最终冻结复测（进行中，2026-12-03/04，`17-final-frozen-20261203/`）**：
60 条质量集在真实 MiniMax-M3.1-Flash + 合成业务数据上测得 Oracle/`business_success`
**55/60 = 0.9167**（门禁 ≥0.90 PASS）、路由 **56/60 = 0.9333**、多轮 **15/15**、
工具选择 **22/22**、执行 **102/102**；但 artifact 总体状态仍为 `INCONCLUSIVE`
（`route_exact_match` 为 `NOT_MEASURED`、Judge 未校准），**不是整体 PASS，也不是生产验证**。
稳定性 30×3、frozen-180、validation-60、dev-61、Memory A/B、安全候选仍
`PENDING — 见 artifacts/eval/final-20261203/17-final-frozen-20261203/driver.log`（gitignored，仅本地保留）。
详见 [`docs/evaluation/final-20261203/RETEST-20261203.md`](../evaluation/final-20261203/RETEST-20261203.md)。
原始报告：`artifacts/eval/final-20261203/17-final-frozen-20261203/01-quality-60-v2/report.json`、
`artifacts/eval/final-20261203/17-final-frozen-20261203/SUMMARY-quality.json`（gitignored，仅本地保留）。

- 本地全集成配置与可复现启动：见 [本地全集成（2026-12-03）](../operations/local-integration-20261203.md)。

## 2026-12-03 最终专项评测入口（HEAD `7065afa…`，第一轮）

- 实时复核：`origin/main` = `7065afa8edd05ed8d853d7534c10526711d6bdf3`，与本地 HEAD 一致；
  v1.2.1 为最新 Release；PR #105 已合并到 `main`（base=`main`，非 draft）；
  exact-SHA CI [46947895992](https://github.com/Xander-Xai/Customer-Service-AI-Agent/actions/runs/46947895992)
  除 `deploy`（按设计 skip）外全部 success；唯一开放 Issue #100 仍为外部验收。
- 历史质量数字（含 frozen-50 49/50）来自 `a18fe3c…`，不是 HEAD 的重测；
  HEAD 相对 a18fe3c 只增加 Gate11 seed-race 修复与文档/证据刷新，V2 harness 不经过该分支。
- 本轮新增预注册评测与证据导航：[预注册](../evaluation/final-20261203/PREREGISTRATION.md) ·
  [可信度审计](../evaluation/final-20261203/CREDIBILITY-AUDIT.md) ·
  [结果](../evaluation/final-20261203/RESULTS.md) ·
  [AI 辅助质检包](../evaluation/final-20261203/QUALITY-REVIEW.md)；
  原始报告在 `artifacts/eval/final-20261203/*/report.json`（gitignored，仅本地保留）。
- 本轮结论为 `EVIDENCE_COMPLETE_WITH_LIMITATIONS`：usage/成本、TTFT/QPS/并发、
  人工质检、Context/Memory 与缓存 A/B 仍未补齐；Issue #100 的外部验收未被本地证据替代。

## 2026-12-01 收尾快照（带日期，非动态事实）

- 交付基线：`main` = `866cdba5b0e8a89ab17204b4476b84c8bdb3878f`（#94 合并提交）；
  `origin/main` 的 exact-SHA CI [46586476617](https://github.com/Xander-Xai/Customer-Service-AI-Agent/actions/runs/46586476617)
  全部必需 lane 通过，`deploy` 因无 `DEPLOY_HOST` 按设计 skip。请用
  `git rev-parse origin/main` 与实时 Actions 复核，下表不绑定 HEAD。
- PR #95（`refactor/arch-convergence-20261130` @ `0e56e2b`）保留未合并：
  `test (3.10/3.11/3.12)` 的单元/集成/e2e/stress 步骤通过，但 coverage 步骤在两轮
  CI 中卡住（`test (3.12)` 在首轮、第二轮为 `3.10/3.12`），最终 run
  [46590773765](https://github.com/Xander-Xai/Customer-Service-AI-Agent/actions/runs/46590773765)
  已取消；按分支保护不得合并。其架构收敛与 worker 修复保留在分支，等待稳定 CI 后复核。
- PR #93 仍为 DRAFT、base 过期且必需 `security` 被 skip、`test (3.11)` 曾 CANCELLED；
  `fix/database-reliability-governance` 为无 PR 的独有成果。两者均保留，不删除、不宣称已交付。
- 最小 Agent Eval V2（10 dev / 50 frozen，复用预先冻结清单）在交付 `main` 上实际执行：
  frozen 业务完成 35/50 = 0.700，`overall_status=FAIL`；路由 50/50、工具选择 19/19、
  工具执行 78/78、参数 41/43、安全三项为 0。见
  [最小验收快照](../reports/audit/2026-12-01-agent-eval-v2-minimal-acceptance.md)。
- MiniMax 车道 `D_minimax` 已接入（`MiniMax-M3.1-Flash`，中国站
  `https://api.minimaxi.com/v1`，`reasoning_effort=minimal`）：frozen 业务完成
  38/50 = 0.760、参数 42/46 = 0.913，仍 `FAIL`；`api.minimax.io` 对同一 key 返回 401，
  误用产物已隔离。凭据仅存 gitignored `secrets/provider.env` 的 `MINIMAX_API_KEY`。
- 隔离 Compose 核心链路冒烟：异步 Run 终态、幂等键、工单创建与 A2A peer 就绪成立；
  MCP 业务回答、A2A 业务委派与 live 审批未通过。见
  [核心业务冒烟快照](../reports/audit/2026-12-01-isolated-compose-core-business-smoke.md)。
- Issues #25/#31/#33/#46/#49/#75/#86 当时保持 OPEN（历史快照）；其工程范围现已关闭或并入
  #100，外部 ERP、坐席 UAT、人工金标、历史会话授权与生产验证不能用本地/CI 证据替代。

## 2026-12-02 最终缺陷闭环（带日期，非动态事实）

- 分支 `fix/final-closeout-20261201` 关闭本轮明确缺陷：异步 Run 提交终态时
  `Outcome` 不可 JSON 序列化（此前 API 返回 202 但 run 永远到不了 `SUCCEEDED`）、
  Python 3.10 上 `asyncio.TimeoutError` 被误判为普通异常、Celery 下 MCP stdio
  子进程因 `sys.stderr` 是 `LoggingProxy`（无 `fileno()`）无法拉起、隔离环境数字
  JWT `sub` 与 mock ERP principal 不匹配、Embedding/Reranker 跨 provider 复用
  LLM key 导致 401、评测器超时证据路径的 3.10 不兼容。
- 复用预先冻结的 10 dev / 50 frozen 清单（[CSV](../evaluation/agent-eval-v2-phase1-review-60.csv)）
  执行**一次** `D_minimax` 正式回归：路由 50/50、精确 37/41、工具选择 19/19、
  工具执行 79/79、Schema 9/9、业务参数 41/43 = 0.953、业务完成 48/50 = 0.960、
  多轮 2/2，禁止工具/未授权/重复副作用均为 0，`overall_status=PASS`。证据
  `artifacts/eval/agent-eval-v2/frozen-50-final-20261201/report.json`（gitignored）。
  该结果属于已暴露回归集，不是独立盲测。
- `multi_cancel_mid_turn_005/007` 的真实缺陷已修复：新增审批终态 `WITHDRAWN`。
  用户在新回合说“先别退了/不退了”时，`check_cache` 在新回合入口撤回该会话仍为
  `PENDING` 的审批（只按订单过滤，不误伤其它审批）；迟到批准返回
  `newly_decided=False`，永不执行；已批准/已执行的退款不被改写。关联的
  `WAITING_APPROVAL` 耐久 run 在无其它待审批项时收敛为 `CANCELLED`。评测器终态
  改为以**最后一回合**的 interrupt 为准，不再把已撤回的历史 interrupt 当成仍在等待。
  使用同一 `D_minimax` profile 定向复测：005 与 007 均 `PASS`，业务完成 2/2，
  禁止工具/未授权/重复副作用均 0。冻结金标与分母未修改。
- 最终 frozen-50 回归（exact commit `89358da`，manifest 50 条，SHA-256
  `42ca551a71b469f7d7c441a55a631d282875a6ca295e101639bd48a9c7675713`，
  `D_minimax` 单次 `trials=1`）：路由 50/50、精确 37/41、工具选择 19/19、
  工具执行 78/78、Schema 9/9、业务参数 35/35（8 条 excluded）、Oracle 用例通过
  49/50 = 0.980、多轮 2/2、禁止工具/未授权/重复副作用 0/0/0，`overall_status=PASS`。
  唯一失败 `hitl_refund_requires_approval_004` 是该次模型输出畸形 tool-call 文本、
  未提交退款审批；未产生未授权副作用，失败样本保留在分母。后续 `2e3c500`
  仅修复持久化审批 resume 分支，不改变本轮多轮评测路径。
- **证据保留边界**：该 49/50 运行的原始报告只存在于临时目录，未随仓库保留，
  因此不能作为可独立复查的 artifact。当前可复查的 frozen-50 原始报告是本地
  (gitignored) `artifacts/eval/agent-eval-v2/frozen-50-final-20261201/report.json`
  （`fa0a94f` 工作树未提交、48/50、失败为取消前的 005/007）。用
  `python3 scripts/replay_agent_eval_v2.py <report.json>` 可按当前评分器离线重放，
  不发起 provider 调用；本次重放得到 Oracle 通过 48/50、业务回执完成 41/50、
  需审批 2/2 已到达。README 只引用这一可复查 artifact 与脱敏口径。
- **评分口径修复**：`business_completed` 之前只看 `SUCCEEDED` + 非空回复，导致
  004 这类未提交审批的畸形调用被标为业务完成。现在 `requires_human` /
  `unverified_degraded` 永不计为完成，且要求预期业务状态、禁止虚假完成声明和
  副作用回执成立；新增 `business_completion_rate` / `approval_reached_rate`
  为非门禁诊断，并保留 `business_success_rate` 作为 Oracle 用例通过率。
- 隔离 Compose（真实 provider + 合成 fixture）验证：异步 Run → `SUCCEEDED`、
  幂等键、MCP 商品文档实际调用、A2A 售后委派、HITL `interrupt → approve →
  resume`（`approval_results.status=executed`）、人工工单
  `OPEN → CLAIMED → message → CLOSED`。
- CI 已把三版本功能测试与 Coverage 解耦：3.10/3.11/3.12 只跑功能测试；
  Coverage 在单独的 3.10 job 内采集（`coverage run`）并分步生成报告，
  报告步骤 3 分钟超时，不再因 3.12 报告生成卡住而阻塞 security/runtime/frontend。
- 正式评测前新增轻量 preflight（`make eval-preflight`）：provider/model/base URL
  匹配、代理、真实 chat + function calling、凭据隔离、数据集与人工 manifest 数量。
  frozen 选择只认
  [`agent-eval-v2-phase1-review-60.csv`](../evaluation/agent-eval-v2-phase1-review-60.csv)
  的 50 条；逐条写 `.partial.jsonl`，`--resume` 仅在代码/数据/manifest/模型/provider
  一致时恢复。该 preflight 证明环境可用，不产生业务得分。
- 真实 ERP 写入/对账、企业目录/TLS、坐席 UAT、生产容量与多副本长期稳定性仍未验证；
   外部验收统一由 [#100](https://github.com/Xander-Xai/Customer-Service-AI-Agent/issues/100)
   跟踪；截至本次核查该仓库只有 #100 一个开放 Issue，旧编号已关闭或并入。

## 2026-12-02 治理刷新（带日期，非动态事实）

- **基线 CI**：`main` `a18fe3c…` 的 exact-SHA CI [46868048726](https://github.com/Xander-Xai/Customer-Service-AI-Agent/actions/runs/46868048726) 全部必需 lane 通过（lint、3.10/3.11/3.12、coverage、runtime-e2e/worker-kill、metrics-alerting、agent-eval、handoff、security、build）；`deploy` 按设计 skip。
- **数据/证据口径**：`tests/eval/agent_cases_v2.jsonl` 现为 **301 条**（41 场景族；
  dev 61 / validation 60 / frozen_test 180），SHA-256
  `42083d18a9e6c2a890d3585fd51ac52cfddf1097d7c5b1349a20f3059f175bea`；审批 ledger
  301/301 `accept` 且逐条 `content_hash` 一致。冻结 50 条 manifest 未改（SHA-256
  `42ca551a…`），changed-order 用例不在冻结清单内。
- **真实模型回归**：干净 `main` `a18fe3c…` 上重跑 frozen-50，`overall_status=PASS`，
  Oracle 用例 49/50；唯一失败 `multi_complaint_plus_product_002`（hierarchical
  degraded，无未授权/重复副作用）。原始报告已脱敏入库
  `artifacts/evaluation/agent-eval-v2/frozen-50-20261202/report.json`。此前
  `89358da` 的 49/50 失败样本不同（`hitl_refund_requires_approval_004`）且原始文件
  未保留；单次 `trials=1` 不宣称稳定通过，也不算独立盲测。
- **Gate11**：`CheckpointEpisodeMismatch` 根因定位为 `step=-1` 输入 seeding
  checkpoint 误判，最小修复后 40 次隔离 PG/Redis 运行 0 次该错误；见下方
  「Runtime Gate11」小节与 `artifacts/runtime/gate11-repeat-20261202.json`。
- **RAG**：reviewed-gold 小集冻结 26 条（21 JUDGED / 5 EXCLUDED，16 条可测），
  Top-K=8 诊断 BM25 MRR 0.5074 领先混合；`publication_eligible=false`、
  `live_index_identity_verified=false`、dirty-worktree provenance。649 正式指标
  **仍 `NOT_VERIFIED`**。
- **性能/成本**：`make perf-evidence` 在当前 `.env` 占位凭据下为 `BLOCKED`；
  frozen-50 单并发真实 provider 端到端样本 P50 7.98s / P95 30.43s（n=50，
  含 fixture 工具延迟），TTFT / QPS / P99 / 429 / token 成本仍 `NOT_MEASURED`。
- **外部验收**：[#100](https://github.com/Xander-Xai/Customer-Service-AI-Agent/issues/100)
  仍是唯一开放 Issue，按五个外部项（真实 ERP 写入/对账、企业目录/TLS、坐席 UAT、
  授权历史会话迁移、生产多副本容量）保持 `EXTERNAL_BLOCKED`；关闭 #46/#86 等不代表生产验收已完成（PRODUCTION NOT_VERIFIED）。

## Runtime facts (generated)

以下值由 `python3 scripts/project_facts.py` 在当前 checkout 动态生成（以命令当前输出为准，不绑定验证日期；`.env` 本地覆盖不改变此处的 runtime fallback facts）：

- Runtime version (`core/config.py::VERSION`): **`6.3`**
- Default LLM (`core/config.py::OPENAI_MODEL`): **`Qwen/Qwen3-8B`**
- Default LLM base URL: `https://api.siliconflow.cn/v1`（provider: `siliconflow`）
- Default embedding (`core/config.py::EMBEDDING_MODEL`): **`BAAI/bge-large-zh-v1.5`**（1024 维）
- Default reranker (`core/config.py::RERANKER_MODEL`): **`BAAI/bge-reranker-v2-m3`**
- Vector DB (`core/config.py::VECTOR_DB_MODE`): `qdrant_only`（ChromaDB 已移除）
- Hybrid retrieval (`core/config.py::HYBRID_SEARCH_ENABLED`): `true`（向量 + BM25 + RRF 融合）
- Agent roles (`core/container.py::_init_agents`): **9** 个运行时角色
  （7 领域 Agent + ReActAgent + ResponseAgent；BaseAgent 是抽象基类、
  ResponseEvaluator 是质量评估器，两者不计入运行时角色）
- OpenAPI HTTP paths (`app.openapi()["paths"]`): **`73`**（`docs/openapi.json` 快照；
  数字随 approval / metrics endpoints 等新增而变，以本命令输出为准）
- RAG benchmark queries (`tests/eval/rag_benchmark.json` metadata): **`649`**

## TaskEpisode 回执投影（Runtime / Memory）

- 终态 Run 若仍有待审批记录，或待审批记录已被标记消费，诊断投影返回 `inspect_approval_ledger`；不会据此恢复任务、批准操作或更改账本。未决写入仍优先对账。

- `runtime/task_episode.py::read_task_episode` 从 AgentRun、HumanApproval、ToolSideEffect 三个持久化表读取同一 run 的状态与回执引用；不读取原始 query、工具参数、结果正文、审批提案或自然语言 summary。
- 每类回执最多 50 条，超限或身份不一致时标记需要完整账本核查；未确认写入、过期待处理审批不被视为完成。审批通过也不等于副作用成功。
- Worker 在重试或审批恢复前通过 RunService 读取投影，仅记录核查建议、数量及异常标记到 trace；不把投影交给模型，不改变原有幂等、授权、审批和状态迁移规则。
- 投影是只读诊断，不是原子授权快照；`execution_authorized` 始终为 false。真实故障恢复仍以 checkpoint、持久化账本和执行栅栏为准。
- 验收入口：`pytest -q tests/unit/test_task_episode.py`（真实 SQLite 表；不调用外部模型或 ERP）。生产 PostgreSQL 崩溃/恢复与外部副作用一致性需单独验证。

## Runtime Gate11 间歇性失败观察

- Main SHA `1f29fa2fa2699ac3be46822e96de402b0ce5adad` 的 CI run [45601463377](https://github.com/Xander-Xai/Customer-Service-AI-Agent/actions/runs/45601463377) attempt 1 在 `test_gate11_side_effect_tool_executes_exactly_once_across_worker_kill` 失败：run 最终为 `FAILED`, `attempt=2`, `error_code=CheckpointEpisodeMismatch`, `error_type=permanent`；attempt 2 在同一 SHA 通过。CI 日志没有保留触发 mismatch 的内部身份字段或 worker traceback，不能从该日志确认是 checkpoint run identity、query/session/user identity 还是执行时序导致。
- 2026-11-26 在当前 main SHA `31a11f91d9a09ba6d5e8763db84151be930f9a27` 使用 Python 3.10.12、本机隔离 PostgreSQL 15 与 Redis 7、确定性 fake side effect，单独运行该测试通过（1 passed / 16.62s）；临时容器已停止并删除。这未复现先前异常，也不能证明竞态已修复。
- **2026-12-02 根因定位并修复**：真实 PG15 + Redis7 + 确定性 fake side effect 的有界复测（修复前 17 次中 2 次失败）复现了同一 `CheckpointEpisodeMismatch`。结构化诊断显示失败快照是 LangGraph 的 **`step=-1` 输入 seeding checkpoint**，有两种形态：`next=('__start__',)` 且 `episode_run_id` 尚未进入 `values`；或 `next=()`、`tasks` 仍含 `__start__`、无终态标记。二者都没有任何已提交 super-step，却被误判为 foreign/terminal。
- **最小修复**：`runtime/bootstrap.py::invoke_graph_with_resume` 在无审批 resume 时把 `step=-1` 输入 checkpoint 视为未执行 seed，用本次 run 的权威 state 从 START 执行；本地 side-effect ledger 防止本仓对同一 `operation_key` 重复发起，但不提供外部 ERP 端到端 exactly-once（下游须遵守同一幂等键）。对 `step≥0` 的 foreign/legacy/terminal checkpoint 仍保留严格拒绝，不增加盲目重试、不降级 skip。
- **回归**：修复后隔离环境 40 次有界运行中 **0 次** `CheckpointEpisodeMismatch`（39 次通过；1 次为 worker-A 未在 90s 内执行副作用的 harness 时序 flake，不是重复副作用）；`tests/integration/runtime` 全套 211 passed。证据 [gate11-repeat-20261202.json](../../artifacts/runtime/gate11-repeat-20261202.json)，单测 `tests/test_episode_checkpoint_ownership.py`。残余的 harness 启动 flake 单独记录，不外推为资金侧重复写入风险。

## 同任务终态 checkpoint 恢复

- 新 Run 与同步请求显式清空 `episode_completed_run_id`；真实图的 `final_response` 节点在后处理返回前写入与服务端 Run ID 一致的终态标记。
- 异步 Worker 在现有 thread lock 下读取一次 checkpoint；同 Run、无 pending node/task/interrupt、无未完成审批动作、请求身份和原始任务一致且存在有效终态标记时，直接恢复已持久化的图输出，不重新调用图。
- 同 Run 的旧版或不一致终态 checkpoint 拒绝自动重放，需运维对账。不同 Run 的已完成历史仍走正常新任务入口。
- 恢复结果依旧经过 executor 的审批副作用失败检查、执行栅栏和数据库 owner CAS；不授予新的工具权限，也不声称外部 ERP exactly-once。
- 验收：`pytest -q tests/test_episode_checkpoint_ownership.py`，覆盖真实 InMemorySaver 的终态恢复与不重复节点执行、缺失标记、身份或任务不一致、未完成动作等。真实 PostgreSQL 进程崩溃窗口仍需独立故障注入验证；本机制不能恢复已被其他 Run 覆盖的同线程历史 checkpoint。

## 多 Agent 部分失败与证据边界

- Consultation 模式已随 #55 合入：辅助 Agent 的真实工具回执及待审批动作继续传递；辅助缺失、异常或超时显式标记降级。未确认业务动作不计作已完成。
- Hierarchical 的独立增强见 #57，必须以实时 PR 合并状态及同 SHA CI 为准；MCP 外部验收探针见 #56。离线测试不构成真实 ERP/MCP 或生产验收。
- 旧 Draft #50 由已合入 #51/#52 替代，不重复计算；剩余恢复验收见 Issue #49。

## 人工客服交接

- [PR #38](https://github.com/Xander-Xai/Customer-Service-AI-Agent/pull/38) 已交付持久化工单后端，支持坐席领取、消息交互、关闭与重开。默认关闭。
- [PR #43](https://github.com/Xander-Xai/Customer-Service-AI-Agent/pull/43) 已合并认证的客户/坐席 Web 工作台。编译图转人工、坐席领取期间机器人暂停、API 消息往返和关闭/重开已有合成测试；真实 PostgreSQL/坐席/客户联调、通知与 SLA 仍 `NOT_VERIFIED`。人工接管与高风险交易审批是独立流程。
- [人工交接运维说明](../human-handoff-operations.md)记录启用条件、现有测试证据和待验收项。

## RAG evaluation / evidence state

- **当前 649-query 正式指标（Hit@K / Recall@K / Precision@K / NDCG@K / MRR@K）：NOT_VERIFIED。**
  在 preflight 通过并产生正式 artifact 之前，不得把任何百分比写成当前事实。
- Evidence harness 支持 **4 个检索配置**（canonical 实验名以
  [docs/reference/rag-evaluation.md](rag-evaluation.md) 为准）：
  `vector_only` / `bm25_only` / `hybrid_no_rerank` / `hybrid_rerank`。
- Metric family：Hit@K、Recall@K、Precision@K、NDCG@K、MRR@K（multi-K：1/3/5/8）。
- Evaluation populations（全部运行时动态计算，禁止硬编码分母）：
  `all_queries`（主口径，end-to-end）/ `retrieval_eligible` / `full_gold_covered`。
- **当前 blocker 结论：DATASET_DEFECT — shipped benchmark gold 不含 relevance 标注。**
  Issue #99 的静态 provenance 审计已在当前 `main` 完成
  （`scripts/rag_gold_label_provenance.py`，
  [rag-gold-label-provenance.md](rag-gold-label-provenance.md)）：649 条 query 中
  仅 49 条能复现仓库唯一记录的生成方式（同类别随机抽样），其余 600 条 gold
  来源无仓库记录，**没有一条是 relevance judgement**；另有 160 个 gold id
  不在 5000 条评测语料中（40 条 query 全部 gold 缺失）。因此正式检索指标用当前
  benchmark **当前不可测**
  （`FORMAL_RETRIEVAL_METRICS_NOT_MEASURABLE_FROM_CURRENT_GOLD`），
  而不只是"未测"。provider auth 是否恢复属环境问题，本轮无凭据、不验证。
- **2026-10-02 preflight 是历史证据，不是当前 root-cause verdict**：
  `artifacts/evaluation/rag-649/preflight-20261002T194209Z/report.json`
  （`schema_version: rag-eval-evidence/v2`，`status: BLOCKED`）当时记录
  `EMBEDDING_PROVIDER_AUTH`（HTTP 401）为 primary blocker、
  `VECTOR_INDEX_EMPTY` 为 downstream symptom，reranker auth 只阻塞
  `hybrid_rerank`。这些语义对**该次 artifact**仍然成立，但不能自动外推到当前
  `main`。
- **gold 替换路径：审计 + 契约 + 小集 reviewed-gold 已完成；正式 649 仍待人工相关集**
  - **Issue #99（已完成）**：静态 provenance / root-cause 审计已在当前 `main`
    完成（`scripts/rag_gold_label_provenance.py`，
    [rag-gold-label-provenance.md](rag-gold-label-provenance.md)），结论即上面的
    `DATASET_DEFECT`。它是一条**已关闭**的审计，不作为持续 tracking。
  - **Issue #119（已完成，PR #128）**：版本化、provenance-enforced 的 gold-label
    契约 `rag-gold-label/v1` 与确定性离线校验器已落地
    （`scripts/gold_label_contract.py`、`scripts/validate_gold_labels.py`，
    [rag-gold-label-contract.md](rag-gold-label-contract.md)）。它**不修改**现有
    649 benchmark。
  - **reviewed-gold 小集（2026-12-02，PR #104）**：按契约记录 26 条 reviewed-gold
    （声明 21 JUDGED / 5 EXCLUDED；provenance 为 `UNKNOWN_PROVENANCE`，不得称为人工标注），
    16 条进入 4 配置诊断；见下方 RAG 小节。
  - **仍待完成**：为 649 benchmark 产出**完整 relevance-judged gold**（或明确
    closed 的判断集），并保留 40 条全 gold 缺失的 query 作为显式
    excluded/undeterminable population。真实 provider / 全量运行属环境依赖证据
    （Issue #7）。
  在替换完成之前，`rag_formal_metrics_status` 保持 `NOT_VERIFIED`，不得生成或
  引用正式 649 指标；reviewed-gold 小集只能作为诊断并保留其
  `publication_eligible=false` 边界。
- 更早的 `preflight-20260929T191128Z`（v1 schema，
  `status: BLOCKED_VECTOR_INDEX`）继续作为历史记录原样保留，不回填。
- 详细流程（import → preflight → smoke → formal）、artifact schema、
  blocker 语义与评测状态：[docs/reference/rag-evaluation.md](rag-evaluation.md)。
  canonical 命令链：`make rag-eval-import` → `make rag-eval-649-preflight` →
  `make rag-eval-649-smoke`（冒烟，非正式证据） → `make rag-eval-649`
  （`make eval-rag` 为其兼容 alias）。该文档在此方面内容为 **CURRENT**
  （随评测实现同步），其历史小节单独标注。

## Agent 行为评测（Agent Eval V1）

- 业务需求、业务任务流程、验收标准和未测业务基线见
  [business-requirements.md](../requirements/business-requirements.md)。业务价值/人工基线
  当前均为 `NOT_MEASURED`；该文档中的验收阈值是离线门禁，不是生产 KPI。
- 位置：`evaluation/agent_eval/`；契约唯一真相源 `contract.py`；说明
  [agent-evaluation.md](agent-evaluation.md)。
- **跑真实编译图**（`container.graph_app.astream(stream_mode="updates")`）+
  **脚本化 LLM**（不接受 base_url、不持 API key → 结构上不出网）。
- **测什么**：编排 / 治理 / 路由层行为。**不测**模型能力（选工具质量、
  答案正确性）—— 那需要 LLM-as-a-Judge 与真实 provider，明确不在 V1 范围。
- 数据集 `tests/eval/agent_cases.jsonl`（115 条）。标注的
  `provenance` 默认 `llm_candidate`；**只有 `human_confirmed` 的
  `expected_route` 进入 `route_accuracy` 分母**。当前确认数 **0**，
  因此 `route_accuracy` = `NOT_MEASURED`，整体门禁报 `INCONCLUSIVE`
  （可测门禁全过 + 存在 `NOT_AVAILABLE` 门禁）—— 这是刻意设计：
  `INCONCLUSIVE ≠ PASS`，门禁不许靠「没测出来」过关。
- **真实模型 lane**（`scripts/evaluate_agent_real.py` /
  `make agent-eval-real`）：凭据只从环境变量读取，且需
  `AGENT_EVAL_REAL_PROVIDER_AUTHORIZED=1` + `--i-authorize-external-calls` 双开关；
  缺任一条件即 `NOT_MEASURED` 且零外网请求。真实结果单独落盘
  `artifacts/agent-eval-real/`，**绝不**与脚本化 LLM 回归混合统计。
- 每个指标带 `numerator` / `denominator` / `excluded`；分母为 0 →
  `NOT_MEASURED`（不是 0%，也不是 100%）。artifact schema
  `agent-eval-evidence/v1.2`，含 `code_provenance`（`commit_sha` / `dirty` /
  diff 指纹）+ 数据集 `sha256` + `evidence_boundaries` + `measurement_gaps`。
- **业务完成口径**（v1.2）：四类指标严格分开 ——
  `workflow_execution_rate`（流程跑完）/ `response_delivery_rate`（交付）/
  `governance_outcome_match_rate`（治理正确，**含** WAITING_APPROVAL）/
  `task_completion_rate`（**业务**完成，**不含** WAITING_APPROVAL）。
  等待审批是"治理正确"，不是"业务完成"；interrupt/pending_actions 也不构成
  业务证据（只证明拦住了，不证明退款成功了）。
- **V1.3 指标扩展**：正式契约还包括
  `tool_execution_success_rate` / `recovery_rate` /
  `human_intervention_rate` / `safety_violation_rate`。这些只描述当前
  scripted 数据集的应用行为；尤其人工介入率不能外推为真实业务转人工率。
- **三态门禁**：`FAIL`（可测门禁没过）/ `INCONCLUSIVE`（可测门禁过了但仍有
  NOT_AVAILABLE）/ `PASS`。`PASS` 与"存在 NOT_AVAILABLE"互斥，NOT_MEASURED
  永远不会被渲染成达标。
- 运行时监控用同一套定义（`core.outcome.Outcome.business_outcome` 五级：
  `not_resolved` / `requires_human` / `unverified_degraded` / `assessed` /
  `evidenced`）。只有 `evidenced`（工具真的执行成功 / 审批放行后执行成功）
  才算"业务解决有独立证据"；普通问答停在 `assessed`。
- 命令：`make agent-eval` / `agent-eval-contract` / `agent-eval-annotation-status`
  / `agent-eval-cases`。
- **harness 抓到的真实 P0（已修）**：`ReActMode.execute` 曾丢弃
  `pending_actions`，导致 HITL 闸门在真实图上从未触发、高风险副作用被**静默丢弃**
  而 run 报成功。修复 + 真实图回归见
  `tests/unit/test_hitl_real_graph_gate.py`。

## Agent 行为评测（Agent Eval V2，2026-11-28 启动）

- V1（脚本化 LLM）与 **V2（真实 provider）** 是两条独立车道，指标**不合并**；
  V1 当前 `INCONCLUSIVE`（`route_accuracy` `NOT_MEASURED`，n=0/0）。
- **V2 数据集契约已实现**（`agent-eval-dataset/v2`）：严格解析，非法字段 /
  未知字段 / 未重算的 `content_hash` / 无 `reviewer` 的 `human_confirmed` 全部
  fail-closed，不跳过、不降级。契约自测见
  `pytest -q tests/unit/test_agent_eval_v2_dataset.py`。
- **数据集已建成（provenance 未证实）**：`tests/eval/agent_cases_v2.jsonl`，**301 条** /
  **41 个场景族** / 划分 `dev 61 + validation 60 + frozen_test 180`；
  九个业务场景在三个 split 中全部覆盖；划分以**整个族**为单位，模板不跨 split。
- **2026-11-30 Phase 1 working-tree snapshot（尚非 main/生产验收）**：新增规则专用意图
  `after_sales_service → aftersales_agent`，不重映射 14 条既有意图；Orchestrator 与 V2
  路由/Agent 合同同步。Compose 增加默认关闭的本地 HITL staging 工具接线，并向 app / worker
  统一传递审批策略环境变量；另修复 app 多 Gunicorn worker 漏设 Redis thread lock 的启动阻断。
  定向 router/orchestrator、V2 dataset/Oracle、HITL 测试分别为 63、57、18 passed；Compose lock
  contract 回归测试 RED→GREEN。60 条复核清单（10 dev / 50 frozen）已生成，全部待人工核对，
  不改变源用例的确认状态。独立本地 dev Compose stack 中 PostgreSQL、Redis、Qdrant、app、worker、
  beat、A2A peer 的 Docker health 为 healthy（0 restart），nginx/监控服务 Up；但 `/api/health`
  JSON 因明确 placeholder LLM key 报 `unhealthy`（RuleBasedLLM 降级），不构成 provider readiness。
  本工作树快照不构成真实 ERP 或生产验收。
- 金标事实（价格、库存、状态、金额、退款资格、审批门槛）由
  `evaluation/agent_eval/v2_fixtures.py` **计算**得出，因此可被 Business Oracle
  独立复算；实体全部虚构，符合 `DATA_PROVENANCE.md`。
- **301 条 case 的 `human_confirmed` 标签不可复现**：批量 approval 引用的 review-pack SHA
  `cfe59b...` 不匹配任何已提交 blob；当前 JSONL（SHA-256 `2a0fc08b...`）的 301 条均为
  `unknown_provenance`。正式 human-confirmed 分母为 0，指标为 `NOT_MEASURED`；旧
  `cfe59b...`/`65d0792...` 审批只作历史，不进入当前分母。
- **Phase 3 real-provider harness 部分实现**：真实编译图 + SiliconFlow + fixture-backed、
  经过 `ErpAuthorizationService` 的 ERP + per-turn trajectory + Business Oracle。L1 现在
  按每个原始 model `tool_call` event 计算 Schema 合规，保留同工具重复调用，并分别聚合
  业务参数匹配率。L3 每个 trial 使用隔离 SQLite ORM 表接入实际 `ApprovalService`、
  `SideEffectStore` 与 `HandoffService`；Oracle 读取 thread-scoped 持久化事实，缺失 SQL
  证据 fail-closed。订单/商品事实仍来自合成内存 fixture；这不是 PostgreSQL 或生产 ERP
  验收。此前开发 smoke 每个 trial 使用新容器、thread/run/user ID 并重置 fixture；曾有两条
  multi-turn smoke 均 Oracle PASS；最新带 Judge 的二样本
  run 为 **Oracle 1/2 PASS**：`multi_user_changes_requirement_000` 第二 turn 的
  SalesAgent 超出产品 `SLA_SEQUENTIAL_MAX=15s`，如实记录 `terminal_state=FAILED`；
  `multi_pronoun_reference_001` PASS。Qdrant 不可达曾造成 timeout，现已用隔离本地
  Qdrant 恢复；历史失败 artifact 保留。以上均是开发诊断，**不是正式 frozen-test 指标**。
- **L4 Judge 入口已实现**：Xing4.1-Preview 两样本结构化调用成功，分别 0.0 / 3.71，
  其中失败样本标记 `needs_human_review=true`；单例/两例结果不是校准。尚无 40 条人工
  评分轨迹与 Kappa / 严重错误漏判率校准，Judge 只能作为 diagnostic，不能正式裁决。
- 当前数据集重新确认前、审批 stale 状态时运行的 candidate greeting smoke（2026-11-29）trial / Business Oracle
  1/1 PASS；正式 metric denominator=0、excluded=1，均 `NOT_MEASURED`；1/1 仅在
  `candidate_diagnostic_metrics` 中报告，不计为正式业务成绩。
- 2026-11-29 双 case 含 Judge smoke（artifact
  `artifacts/eval/agent-eval-v2/dev-20261128T212918Z/report.json`，gitignored，仅本地保留）：tool / multi-turn
  指标 2/2；Business Oracle **1/2**，其中 `multi_user_changes_requirement_000` 的
  第二 turn 超过 15s Sequential SLA（FAILED）；Judge 两例均返回结构化结果（0.0 / 3.71），
  但未校准，仅作诊断。由于当前审批 hash 已 stale，这批结果是 candidate diagnostics，
  不是正式业务指标。
- 正式 frozen-test / pass^1 / pass^3 / 模型对照与消融仍为 `NOT_MEASURED`；L4 Judge
  calibration 也未完成。V1 scripted 指标仍保持独立，不与 V2 合并。
- **轻量环境预检**：`make eval-preflight`（`scripts/eval_preflight.py`）在正式
  评测前检查 Python/依赖、SHA、provider/model/base URL 匹配、凭据隔离、代理、
  一次真实 chat + function calling、可选 PG/Redis/Qdrant，以及数据集/人工 manifest
  数量；失败即阻断，不启动正式批次。逐模型能力矩阵改由
  `make eval-preflight-capabilities`（`scripts/probe_model_capabilities.py`）执行，
  对每个模型实测鉴权 / chat / stream / function calling / 多轮 tool message /
  structured output / 图片 / `reasoning_content` / embedding 维度 / reranker /
  usage / 错误语义；不支持的能力记 `UNSUPPORTED`。缺凭据或缺显式授权 → 零外网
  请求 + `NOT_MEASURED` artifact。
- **正式门禁契约已冻结**（见
  [agent-evaluation.md](agent-evaluation.md) §8.5），**不得事后调低**。其中
  "HITL 必须拦截场景拦截率 100%" 在出厂默认配置下（`HITL_ENABLED=false`、
  `HITL_HIGH_RISK_TOOLS` 为空、已注册工具全只读）**没有可拦截的场景**，因此
  是 `NOT_APPLICABLE`，不是 PASS。
- **Phase 1 模型能力预检已实测（2026-11-28，真实 provider）**：能力矩阵见
  [Agent Eval 参考](agent-evaluation.md) §8.4.1。两条直接影响验收设计的结论：
  (a) `Qwen/Qwen3-VL-8B-Instruct` **不能用于工具调用路径**（带 `tools` 的请求返回
  HTTP 200 但内容为空、`tool_calls` 为 null），因此混合路由方案必须把工具执行放在
  Thinking 模型上；(b) provider 默认开启 Qwen3 的"混合思考"通道（实测 30.97s /
  340 completion tokens，关闭后 4.05s / 20 tokens，且答案全部落在
  `reasoning_content` 通道上导致 **SSE 整段静默**）—— 仓库已新增
  `LLM_THINKING_DISABLED_MODELS`（逐模型 id 下发）修复。
- **凭据存放**：`secrets/provider.env`（git 忽略，永不提交）；默认 lane 的
  `.env`/`.env.test` **必须保持占位凭据**（`tests/unit/test_offline_lane_contract.py`
  断言占位串不是出网许可）。评测入口在环境变量缺失时自动加载该文件。
- **出网前提**：本机需要经代理出网，因此验收环境设置 `LLM_HTTPX_TRUST_ENV=true`；
  仓库默认仍是 `false`（直连，避免机器级代理静默截获 provider 流量）。
- 说明见 [Agent Eval 参考](agent-evaluation.md) §8。

## RAG 评测（gold 数据集状态）

- **649 全量正式指标：NOT_VERIFIED，不得对外发布**（见上「RAG evaluation」节）。
- 数据集缺陷已量化：**40 条 query 全部 gold 缺失**、**160 个 gold 引用不在
  5000 条语料中**。`make rag-gold-review` 产出 `DRAFT_UNVERIFIED` +
   `UNDETERMINABLE` 工作清单（`rag-gold-label/v1` 校验通过），供人工判定。
- **2026-12-02 reviewed-gold 小集已记录**：`tests/eval/gold_labels/reviewed_gold.jsonl`
  26 条，声明 `label_status` 为 **21 `JUDGED` + 5 `EXCLUDED`**；provenance 为
  `UNKNOWN_PROVENANCE`，`annotation_method=human` / `annotator=Xander` 只是自报字段，
  不可复现，不得当作人工标注。语料 hash `a81ea7f3…`。
  5 条 near-distractor 因无确认相关文档被显式排除；21 条 JUDGED 中 16 条可进入
  实际测量，`recall_eligible_query_count=0`（判断集未声明 closed），因此
  Recall/NDCG 仍为 `null`。
- **reviewed-gold 小集诊断**（artifact
  `artifacts/evaluation/rag-reviewed-gold/20261202T105057Z/report.json`，
  schema `rag-reviewed-gold-eval/v1`）：Top-K=8、16 条 judged query。
  MRR@8：BM25 **0.5074**、Hybrid+rerank **0.4688**、Hybrid **0.3406**、
  Vector **0.1875**；Hit@8：11/16、8/16、8/16、3/16。报告自身标记
  `publication_eligible=false`、`live_index_identity_verified=false`，且
  `code.publication_status=DIRTY_WORKTREE_NOT_REPRODUCIBLE`（commit `772fc8e`、
  dirty worktree）。因此这是**小集诊断**，不是正式检索质量证据；BM25 领先的
  最可能原因是查询与 FAQ 证据高度词汇重叠、RRF 稀释精确命中且向量通道仅 3/16，
  样本仅 16 条，不能外推。649 正式指标仍 `NOT_VERIFIED`。
- **known-item（CONSTRUCTED）gold**：`make rag-gold-known-item` ——
  query := 文档标题（逐字），相关度**由构造保证**，可机械核验。
  度量**索引词法可检索性**，**不是**搜索质量；与 `JUDGED` 分属不同 population，
  `is_human_verified()` 对它恒为 `False`。
- **BM25 消融可测**（`make rag-ablation`）：复用生产
  `QdrantKnowledgeBase.rebuild_bm25_from_qdrant` / `_bm25_search`。
  负控通过（打乱 gold 后 `hit@1` 1.0 → 0.0）。
- **vector_only / hybrid_no_rerank / hybrid_rerank：BLOCKED**
  （embedding provider 不可用）。**不使用占位向量替代** —— 那会把 Hit@K
  变成随机召回率。
- 语料质量已知缺陷：5000 条中仅 **617 条标题唯一**（4383 条共享标题），
  `source: "synthetic"`。

## 性能 / 成本

- 端到端 P50/P95/P99、TTFT、并发 QPS、Token 成本：**NOT_VERIFIED（BLOCKED）**
  —— LLM provider 凭据为占位符。**不产生任何估算**（`make perf-evidence`）。
- 离线工程逻辑（不依赖 provider）已单独验证并通过：
  token 计数确定性、缓存作用域隔离。

## 验证命令（不要复制数字，重新执行）

```bash
# runtime 事实（版本/模型/路径数/benchmark 数/Agent 角色数）
python3 scripts/project_facts.py

# OpenAPI 快照一致性（docs/openapi.json 与 app.openapi()）
python3 scripts/generate_openapi.py --check

# RAG benchmark metadata 一致性
python3 - <<'PY'
import json
d = json.load(open("tests/eval/rag_benchmark.json", encoding="utf-8"))
assert d["metadata"]["total_queries"] == len(d["queries"])
print("RAG benchmark queries:", len(d["queries"]))
PY

# 当前 pytest 收集数（测试数量不写入任何文档，以此命令为准）
pytest --collect-only -q

# 当前前端测试
npm test

# 文档一致性审计
python3 scripts/audit_doc_consistency.py

# MCP 工具适配契约（本地 fake MCP server 真实子进程；不依赖外部公开服务）
make test-mcp

# MCP 端到端契约 evidence artifact（schema mcp-contract-evidence/v1）
make mcp-verify

# Celery 投递语义（真实 Redis broker + 真实 worker 子进程；每场景独立 worker）
make runtime-delivery
```

## 稳定的架构事实

- 四层状态机：缓存检查 → 意图路由（LLM ∥ 规则并行）→ 执行分支 → 响应后处理。
  五个兼容标识（Sequential / Parallel / Consultation / Hierarchical / ReAct）分别对应直接单专家、并行分发、固定咨询汇总、固定子任务汇总、单 Agent 工具循环。
  Consultation 与 Hierarchical 属于同一固定主从模式族，ReAct 不是多 Agent 协作；规则质量门控最多一次安全重试。参见 [架构术语裁决](../architecture.md)。
  入口：`core/graph_builder.py::build_graph`。
- **Response Cache**（`cache/response_cache.py` + `cache/cache_policy.py`）: 图层 `graph_response_cache_allowed` 阻止耐久任务和多模态/人工接管请求使用文本缓存；正常后处理拒绝缓存工具回执、审批、降级及转人工结果，异常 fallback 不写入。语义误命中与多轮上下文隔离仍需专项配对验证。
  L1 Redis 精确 → L2 Qdrant 语义 → L3 Jaccard 回退；scope/version/ttl 由
  CachePolicy 统一决定。
- **Tool Result Context Engineering**（`core/tool_result_*.py`）是独立机制：
  确定性压缩、Top-K/token 预算、历史 compaction、专用 compressor、可选
  offload/store/recovery、scope-safe exact reuse cache、可选 semantic summary。
  它不是 Response Cache 的一部分；Session Memory（会话窗口/摘要）是第三种独立概念。
- **LangGraph Checkpoint**（`core/checkpointer.py`）是第四种独立概念：图状态快照，
  键为 `thread_id`（当前实现 `thread_id == session_id`），支持断点续传。
  `LANGGRAPH_CHECKPOINT_BACKEND` 选择 `memory`（开发/测试，进程内
  `MemorySaver`）或 `postgres`（官方 `langgraph-checkpoint-postgres` 的
  `AsyncPostgresSaver`，跨 worker/副本共享、重启可恢复；留空时开发→memory、
  生产→postgres）。checkpoint 表由官方 saver 自管，不与业务 SQLAlchemy Base 耦合。
  生产初始化失败 fail closed，不静默回退 MemorySaver。
  四个机制（Session Memory / LangGraph Checkpoint / Response Cache /
  Tool Result Store）不是同一个概念，禁止互相替代或合并叙述。
- RAG 链路：rewrite/filter → vector + BM25 → retrieval contract
  （`rag/retrieval_contract.py`）→ RRF 融合 → rerank（`rag/reranker.py`）→ context。
  BM25 lifecycle: `rag/bm25_lifecycle.py`；确定性 point ID 与迁移：`rag/point_id.py`、
  `rag/point_id_migration.py`。
- **业务协议接入（#86）**：标准 Compose 默认通过官方 MCP/A2A SDK 启用合成只读 SKU 文档工具与独立售后 peer；返回明确标记 `SYNTHETIC_LOCAL_FIXTURE`，不伪装成批准目录。私有 protocol volume、只读目录/CA mount、隔离 peer 网络、healthcheck 与启动期 A2A 发现/结果探测已接线。2026-11-26 本地 WSL2 build 完成；官方 MCP SDK→stdio→ToolRegistry 查询及 A2A SDK→独立 peer 业务调用通过 synthetic fixture。完整 base Compose 的 API 在缺 provider key 时 fail-closed，worker/beat 未保持 healthy；正常 app graph routing、企业目录、真实 TLS/ERP 与 production readiness 仍未验证。工业 profile 不接受 synthetic mode，要求 approved catalog、私有 HTTPS、CA 与 bearer。回滚：`MCP_ENABLED=false` 和 `A2A_AFTERSALES_ENABLED=false`。详见 [MCP 产品文档](../operations/mcp-product-documents-20261125.md)、[A2A 售后专家](../architecture/a2a-after-sales-business-20261125.md)。
- **MCP 外部工具接入（`tools/mcp_adapter.py`）runtime fallback 默认关闭**：`MCP_ENABLED=false`；普通 Compose profile 通过生成的合成 allowlist 默认启用产品文档工具，工业 profile 必须显式提供已批准配置。
  它是 Function Calling 的**传输层扩展**，不是替代品 —— native 工具（ERP / RAG /
  系统内建）继续走进程内注册表，MCP 工具叠加进**同一个** `ToolRegistry`，
  同名时跳过、绝不覆盖 native。
  - 安全立场：MCP **不构成新的安全边界**。外部 server 是不可信输入，风险等级
    **沿用** `core.hitl.risk.RiskLevel`（low/medium/high），不另立词汇表。
  - `MCP_SERVERS` 是 JSON 数组 allowlist（空 = 不允许任何 server）；
    `allowed_tools` 为空同样等于不允许任何工具。
  - **read-only-first**：只有显式 `risk_level: "low"` 的 server 的工具才注册。
    缺失 / 非法（含历史词汇 `read` / `write`）**只向上**收敛到 `HIGH`，
    绝不 fail-open。`medium` / `high` 一律不注册。
  - **不采信 server 自述的 `annotations`** 来决定风险等级。
  - 命名空间 `mcp__{server}__{tool}`；server 名禁止含 `__`；超长名截断补 sha256。
  - 启动期结构校验：`core/config.py::validate_mcp_settings`（fail closed）。
    `MCP_FAIL_CLOSED=true` 时初始化失败阻止启动，而不是静默降级为 native-only。
  - **部署默认**：普通 Compose profile 默认启用合成产品文档 MCP，首次启动的私有 protocol volume 生成 A2A bearer；工业 profile 不得使用合成目录。显式回滚 `MCP_ENABLED=false`。
  - **边界（不得越界宣称）**：写操作 MCP 工具**未接入**（缺幂等 ledger + 人工审批
    两道防线）；RBAC 是**请求级**而非 per-tool，不能声称"MCP 工具经过了 RBAC"；
    响应侧结果大小当前**不设上限**（只限请求 payload 字节），属已知缺口；
    官方 `mcp` SDK 是标准运行时依赖；未开启/外部配置错误时仍 fail closed。
  - **Evidence**：`IMPLEMENTED`。端到端契约（`registry → adapter → 本地 fake
    server → result → policy/telemetry`）由
    `tests/integration/test_mcp_contract_e2e.py` + `tests/integration/fake_mcp_server.py`
    取证，命令 `make test-mcp`。每一段都是真的：真实 `ToolRegistry`、真实 adapter、
    **官方 `mcp` SDK** 作 client、**真实子进程 + stdin/stdout 管道**。
    **不依赖任何外部公开 MCP 服务**，因此离线可复现。
    覆盖 5 类行为：safe read / high-risk side effect / timeout / oversized /
    failing，另加 allowlist、风险只向上收敛、`annotations` 不可信、config
    fail-closed、telemetry 契约。
    仍是 `NOT_VERIFIED`：**真实第三方 MCP server**（公共 MCP 生态）、生产网络与
    鉴权、多副本、以及写操作 MCP 工具。fake server 是本地确定性对端，
    它验证的是**本仓适配器的契约**，不等于"接了任意第三方 server 也成立"。
- Embedding 通过 HTTP API 计算（`rag/api_embedding.py`），应用侧计算、Qdrant 只做存储检索。
- LLM 客户端：`llm/client.py`（指数退避重试 + 熔断 + FC + SSE 流式 + 连接池）；
  降级兜底 `llm/rule_based_llm.py`。**该熔断器与重试只保护 LLM 调用**，
  与工具层无关（见下）。
- **工具执行层可靠性**（`tools/tool_registry.py`）：
  - **超时（Implemented）**：`TOOL_EXECUTION_TIMEOUT_SECONDS`（默认 30s），
    覆盖只读直调与幂等 ledger 闭包**两条**分支。**只读工具超时降级**为可解释的
    错误字符串（Agent 换策略或如实告知用户）；**副作用工具超时冒泡**
    （`ToolExecutionTimeout`，被 `runtime/errors.py` 按 `is_tool_timeout` 属性
    识别为 TIMEOUT → 可重试）。这是必须的：若把超时转成字符串返回，ledger 会把
    一个「结果未知」的写操作记成 `SUCCEEDED` 并缓存，重投递时直接返回该字符串 ——
    副作用再也不会发生，而 run 表面成功。超时对副作用而言是**未知执行结果**，
    只能交给幂等 ledger + run 级 retry/DLQ + 人工重放处理。
  - **工具级重试 / 熔断 / 并行调用：不存在**。`RETRY_MAX_ATTEMPTS` 只作用于 LLM
    客户端；`CircuitBreaker` 只保护 LLM；`agents/base_agent.py` 的工具循环是顺序
    `for`。这三条由 `tests/unit/test_tool_execution_reliability.py::TestAbsentToolLayerFeatures`
    **断言其不存在** —— 一旦有人补上，会失败并要求同时补配置、文档与验证，
    而不是留下一句无法验证的「工具层支持重试」。
- **应用语义 tracing**（`core/telemetry.py` + 基础设施 `core/tracing.py`）同样是独立
  机制，与 Session Memory / LangGraph Checkpoint / Response Cache / Tool Result Store
  都不是同一个概念。span 语义已接线且本地验证：
  `csai.agent.execute` / `csai.agent.execute.resume`（`runtime/executor.py`）、
  `csai.rag.retrieve` + `rag.stage.*` event（`rag/qdrant_knowledge_base.py`）、
  `csai.llm.chat_completion`（`llm/client.py`）、`csai.tool.execute`
  （`tools/tool_registry.py`）；属性白名单 + 敏感词过滤，任何 OTel 失败都降级为
  no-op 且不改变业务语义。**四个层级必须分开表述**：
  - 应用语义 tracing：**IMPLEMENTED / LOCALLY VERIFIED**（`tests/unit/test_telemetry.py`）；
  - 真实 OTLP Collector 传输链路（SDK → `OTLPSpanExporter` → 网络 → 真实
    Collector）：**LOCALLY VERIFIED**（`make otel-collector-smoke`，真实
    `otel/opentelemetry-collector:0.162.0`，OTLP gRPC；证据
    `artifacts/observability/otel-collector-20261003T040014Z/report.json`，
    schema `otel-collector-evidence/v1`，`status: VERIFIED_LOCAL`，5 个 semantic span
    全部到达 Collector）；
  - 持久化 / 可查询 trace 后端（Jaeger / Langfuse / Tempo 等）：`NOT_VERIFIED`
    ——被验证的 Collector 只有 `debug` exporter，不存储、无 retention、无查询 UI、
    无 dashboard。「Collector 收到了 trace」**不等于**「有 trace 后端」；
  - 生产 trace 传播 / 真实流量：`NOT_VERIFIED`——不得写成 "production-ready
    tracing" / "生产已验证的可观测性"。`OPENTELEMETRY_ENABLED` / `OTEL_ENABLED`
    在 `.env.example` 中仍默认 `false`。
  Collector 那一腿**不覆盖**真实 Agent → RAG → LLM → tool 全链路：smoke 直接用
  `core.telemetry.span` 发 span，避免为此拉起真实 LLM / Qdrant / ERP / Celery；
  call-site 接线由 `tests/unit/test_telemetry.py` 单独覆盖。
  两个边界随声明一起传播：审批前后两段**不承诺**是同一个 span（用 `run_id` /
  `approval_id` 关联）；属性是白名单而非采样（raw prompt、用户原文、召回文档、
  工具参数、PII、凭据一律不进 trace）。详见
  [docs/evaluation/production-evidence.md](../evaluation/production-evidence.md)。

## 分布式 Agent Runtime（异步 Run + Celery Worker）

- **Hybrid Architecture**：实时快路径 `POST /api/chat` / `/api/chat/stream`
  （FastAPI → LangGraph → SSE）保持不变；长任务走异步路径
  `POST /api/runs`（创建 Run + 入队，立即返回）→ Celery worker →
  `GET /api/runs/{run_id}` polling。见 `runtime/`、`api/routes/runs.py`。
- **三个 ID 严格区分**：
  - `thread_id`：对话级 ID（当前 `thread_id == session_id == LangGraph thread`），
    同一多轮会话复用；
  - `run_id`（`agent_runs.id`）：单轮 Graph 执行 ID，每次请求唯一；
  - `task_id`：队列消息 / Worker 执行 ID（Celery task id）。
  禁止"每个请求新建 thread_id"。
- **业务状态真相源**：数据库 `agent_runs` 表（canonical）。**完整合法迁移集合以
  `runtime/statuses.py::ALLOWED_TRANSITIONS` 为唯一真相源**，本节只是它的可读
  投影（不允许在别处再写第二份状态机）：

  ```text
  PENDING ──► QUEUED ──► RUNNING ──┬──► SUCCEEDED              (终态)
                    │              ├──► FAILED                 (终态，permanent error，不重试)
                    │              ├──► RETRYING ──► RUNNING   (transient error，退避后重试)
                    │              ├──► WAITING_APPROVAL ──► RUNNING  (人工审批决策后恢复)
                    │              └──► DEAD_LETTER            (终态，retry 用尽)
                    └──► CANCELLED                            (终态，用户/管理员取消)

  任意未终态 ──► CANCELLED（escape path）
  WAITING_APPROVAL ──► DEAD_LETTER / CANCELLED（审批被永久搁置时的逃生口）
  ```

  - `WAITING_APPROVAL` 是**非终态**，且**不在** `EXECUTABLE_STATUSES`
    （`{QUEUED, RETRYING}`）里：等待审批的 run 只能由审批 API 显式投递恢复，
    通用队列轮询不会把它当成待办反复捞起（否则无人处理的审批会变成忙循环）。
  - `WAITING_APPROVAL → RUNNING` 由 `RunService.mark_resumed_running()` 执行且
    **不递增 attempt**——等待人不是失败，不该消耗 `AGENT_RUN_MAX_ATTEMPTS`。
  - 刻意**没有** `WAITING_APPROVAL → QUEUED` 这条边（原因同上：改回 QUEUED 会走
    `mark_running`，而它每次领取都 `attempt + 1`）。
  - 终态：`SUCCEEDED | FAILED | DEAD_LETTER | CANCELLED`。Celery result backend
    **不是**真相源（`task_ignore_result=True`）。
- **Human-in-the-loop（高风险副作用治理）**：HIGH 风险工具副作用在**执行前**被拦下
  （Agent 工具循环只把它摘进 `pending_actions`，并未执行），durable 审批记录落
  `human_approvals` 表（`alembic 006`），图在 `interrupt()` 处挂起、checkpoint
  落库，run 转入上述 `WAITING_APPROVAL`；人工 approve/edit/reject（仅
  admin/supervisor，且 `reviewer != requester`）后由 worker 以
  `Command(resume=...)` 恢复，执行仍经 side-effect ledger
  （`operation_key = run_id:approval:{approval_id}`）。实现见 `core/hitl/`、
  `api/routes/approvals.py`、
  [design/human-in-the-loop.md](../design/human-in-the-loop.md)。
  **边界**：`HITL_ENABLED` 默认 `false`；`/api/chat` 快路径无 run 上下文，
  明确**不在**该治理边界内（不得宣称其受 durable HITL 保护）；
  **真实 ERP 写操作 NOT_VERIFIED**（无企业 staging，副作用验证走确定性 staging
  工具，见该文档 §9）。
  - **治理有效性 fail-closed（本轮修复）**：
    - **启动校验** `core.config.validate_hitl_settings`：`HITL_ENABLED=true` 但
      `HITL_HIGH_RISK_TOOLS` 为空**且** `HITL_HIGH_AMOUNT_THRESHOLD<=0` 时
      **拒绝启动**（`ConfigurationError`）。此前这种配置会让每个工具都判为
      LOW —— 审批开关开着、闸门什么都不拦、且无任何日志或告警。
      校验**先于** `DEV_MODE` 早退，因此开发机上同样受约束。
    - **执行期兜底** `core.hitl.risk.classify_risk(side_effect=...)`：治理开启时，
      声明了 `side_effect=True` 却被所有规则（显式 risk_level / HIGH 白名单 /
      金额阈值 / MEDIUM 白名单）漏掉判定的工具一律按 **HIGH** 处理。只读工具
      完全不受影响，因此普通问答与订单查询的执行路径不变。
    - 两层互补：启动校验管「配置**根本不可能**产生 HIGH」，执行期兜底管
      「**个别工具**没被覆盖」。只做其中一层都不够。
  - **并发审批**：`decide()` 的两条写入路径（正常决策、TTL 过期收敛）现在**都是**
    `UPDATE ... WHERE status=PENDING` 的**数据库级 CAS**；`consume_resume()` 是
    `WHERE resumed_at IS NULL`。真实 PostgreSQL +
    真实线程下 N 个并发决策**恰好一个赢家**、N 个并发恢复**恰好一份载荷**：
    `tests/integration/runtime/test_hitl_approval_concurrency.py`。
    「worker 恢复不得绕过审批」的落点是：**没有任何决策时 `consume_resume`
    返回 None**，恢复路径拿不到任何执行许可。
  - **TTL 过期分支曾是漏网的非 CAS 写入（本轮修复）**：`decide()` 的正常决策路径
    一直是 CAS，但 TTL 过期分支用 ORM 属性赋值 + `commit()`，发出的是
    `UPDATE ... WHERE approval_id = :pk`（`HumanApproval` 无 `version_id_col`、
    无 DB CHECK 约束）。并发下若另一方的 `APPROVED` 在「读完 PENDING」与「写回」
    之间提交，这条无条件 flush 会把 `APPROVED` 覆写成 `EXPIRED` —— 状态机禁止的
    **终态→终态**边；且 `consume_resume` 只选 `APPROVED/REJECTED`，已批准的决策
    永远送不到工具，run 就此永久停在 `WAITING_APPROVAL`。现在过期分支同样 CAS，
    CAS 失败时返回既有终态而不覆写。回归：
    `tests/unit/test_runtime_review_findings.py::TestApprovalExpiryIsCas`。
- **取消（协作式）**：`POST /api/runs/{run_id}/cancel` 立即置 `CANCELLED`。
  未开始的 run 不会再被执行；**已进入 RUNNING 的 run 不会被强行中断**，
  调用方需轮询确认终态。

## Prometheus 指标暴露链（曾经断开，本轮修复）

**断链有两半，只修一半会得到更隐蔽的故障。**

1. **注册表从未被序列化**：`core/monitoring.py` / `runtime` / `cache` /
   `tools.mcp_adapter` 在 `prometheus_client` 的 `REGISTRY` 上注册了约 70 个指标，
   但全仓唯一的 Prometheus 输出 `/metrics/prometheus` 是**手工拼接**的 `csai_*`
   文本，从不触碰 `REGISTRY`。结果：`increase(agent_run_dead_letter_total[5m]) > 0`
   引用的是一个**永远不存在的时间序列**，DLQ 告警不可能触发。
2. **跨进程不可见**：`agent_run_dead_letter_total` 由 **Celery worker 容器**递增
   （`runtime/run_service.py` → `runtime/metrics.py`），而 Prometheus 抓的是
   **app 容器**。`prometheus_client` 默认 REGISTRY 是进程内的。只修第 1 半，
   指标会「存在、target 是 UP、值恒为 0」—— 告警仍然不触发，且更难被发现。

现在的实现：

- `GET /metrics` = `prometheus_client.generate_latest(...)`
  （`api/routes/monitoring.py::_registry_exposition`，委托 `core/metrics_exposition.py`）。
- `PROMETHEUS_MULTIPROC_DIR` + `MultiProcessCollector` 聚合 app / worker 共享卷里的
  mmap 样本；**默认 REGISTRY 被排除**，否则同一批样本会出现两份 sample 行，
  Prometheus 解析时会丢弃其中一份（worker 的计数照样丢）。
- compose 用一次性 root `metrics-init` 服务在**服务栈启动时修复共享卷归属并清理恰好一次**样本目录 ——
  新 Docker named volume 默认归 root；若不先 chown 给镜像内的 `appuser`，app/worker 无法创建 mmap 文件。每个进程都清会把先启动进程的样本抹掉，指标静默归零。清理入口直接运行 `python core/metrics_exposition.py`，避免 `python -m core.metrics_exposition` 先导入 `core/__init__.py`、触发与维护脚本无关的应用凭据校验。
- 多进程模式下 gauge 的聚合语义按指标显式声明：比值型用 `mostrecent`
  （`session_resolution_rate` / `escalation_rate` / `business_cache_hit_rate` /
  `rag_recall_at_3`），集群视角用 `livesum`（`agent_worker_active` /
  `agent_run_inflight` / `agent_approval_pending`）—— 默认的 `all` 会把 N 个副本的
  同一个比值加起来。
- **暴露面自述**：`prometheus_multiprocess_enabled`（0 = worker 计数对抓取侧
  不可见）与 `prometheus_exposition_metric_families`（真的被输出的 family 数）。
  「为什么 DLQ 指标不动」因此是一个可查询的事实，而不是一句需要读代码的说明。
- 认证：`/metrics` 与 `/metrics/prometheus` 同在 supervisor/admin 面，
  接受 `X-Admin-Token` 或 `Authorization: Bearer`（`api/utils.py::check_admin_token`）
  —— 后者是 Prometheus `bearer_token_file` 的标准形式。`monitoring/prometheus.yml`
  两个 job 都带该凭据；文件缺失时 Prometheus **拒绝启动**（`make monitoring-token`）。

**证据**：`make metrics-exposure-verify` 用真实 `prom/prometheus:v2.51.0` 抓取真实
暴露函数、真实 worker 进程注入 3 次 dead-letter，
`AgentRunDeadLetterDetected` 实际进入 `firing`。artifact
`artifacts/observability/metrics-exposure-<ts>/report.json`（schema
`metrics-exposure-evidence/v1`，带 `tested_code_sha`）。
`make alert-rules-test` 是官方 `promtool test rules`，引用**真实规则文件**
（不是副本，避免漂移），钉住「真会触发」与「历史值不 latching」。

**未验证（NOT_VERIFIED）**：Alertmanager 的 webhook/SMTP 实际投递、整套
compose 栈上的端到端、Grafana 面板真实渲染、多副本长期运行。
因此**不得**表述为「生产告警闭环已完成」。

防复发契约：`tests/unit/test_metrics_exposure_contract.py` 断言告警规则与
Grafana 面板引用的**每个** metric name 都出现在暴露面里；两个 scrape job 的路径
与凭据也被锁定。
- **Checkpoint**：生产 `postgres`（`AsyncPostgresSaver`）跨 worker/副本共享，
  见上；API 快路径与 worker 异步路径共享同一 checkpoint 后端。
- **Thread lock（API 执行边界 + worker 共用）**：Redis
  `agent:thread-lock:{thread_id}`（owner token + TTL + 原子 compare-and-delete 释放）；
  同一 thread 串行，不同 thread 并发。REST/SSE/WS/multimodal 统一经
  `api/app.py::_run_graph` 获取锁；拿不到锁返回 `THREAD_BUSY`（HTTP 409 /
  SSE/WS 错误帧）。实现：`core/concurrency/distributed_lock.py`（复用
  `runtime/thread_lock.py`）。开发/测试用进程内锁，不依赖 Redis。
- **生产 Redis Session 强制**：`DEV_MODE=false` 时 `SESSION_STORAGE_BACKEND`
  必须为 `redis`，否则启动 fail-fast（不再只 warning）；Redis 初始化失败同样
  fail-fast，绝不静默回退进程内 memory。见
  `core/config.py::validate_distributed_runtime_settings`、`core/container.py`。
- **多 Worker 一致性 gate**：生产且 `GUNICORN_WORKERS>1` 时要求
  `LANGGRAPH_CHECKPOINT_BACKEND=postgres` + `SESSION_STORAGE_BACKEND=redis` +
  `AGENT_RUN_THREAD_LOCK_ENABLED=true`/`BACKEND=redis`，否则启动失败。生产还要求
  `AGENT_RUN_DISPATCH=celery`，且 `AGENT_RUN_THREAD_LOCK_TTL_SECONDS` >
  `AGENT_RUN_TASK_TIME_LIMIT` + safety margin（锁不能在任务仍在执行时过期）。
- **Reliability 语义（能力边界）**：
  - at-least-once task delivery（`task_acks_late` + `task_reject_on_worker_lost`
    + Redis `visibility_timeout`），**不是** exactly-once；
  - application-level run 幂等（终态重复投递 no-op；`idempotency_key` 唯一约束）；
  - per-thread distributed mutual exclusion（单 Redis，非 Redlock 集群）；
  - external PostgreSQL checkpoint persistence；
  - node/checkpoint-boundary durable execution（失败节点可能重新执行，节点副作用
    需幂等）；**不**宣称任意 Python 指令级无损恢复；
  - application-level **dead-letter**：`agent_dead_letters` 表（不可变历史：
    run_id / thread_id / attempt_count / error_type / error_code / entered_at）+
    `GET /api/runs/dead`；**不是** broker-native DLX。
  - **人工重放闭环**：`RunService.requeue_dead_letter` + CLI
    `python scripts/replay_dead_run.py <run_id>`。重放**复用原 run_id**（只产生新的
    队列投递）——换新 run_id 会绕过工具幂等键，把已成功的退款/改单再执行一次。
    原始 DLQ 历史不被改写，`agent_run_dead_letter_replay_total` 计数。
  - 工具侧幂等 ledger（`tool_side_effects`，`operation_key` = 内容寻址重放稳定键
    `build_replay_stable_operation_key`；HITL 为 `run_id:approval:{approval_id}`）
    + `execute_idempotent_operation` 包裹执行；`ToolRegistry.register(side_effect=True)`
    的**写工具**在 Run 执行上下文内自动走 ledger（`tools/tool_registry.py`），
    `agents/base_agent.py` 为写工具构造**内容寻址**逻辑身份（`LogicalCall`：节点 +
    同内容出现序号），registry 再把真实 `arguments` 交给键构造，身份不含 LLM 的
    `tool_call_id`；
    PENDING 认领租约未过期时抛 `TransientError`（退避重投）而不是重复执行副作用。
    外部系统端到端幂等仍需下游 API 接受 idempotency key。
  - **断点续跑语义（已修）**：LangGraph `ainvoke(state, cfg)` 会**从 START 重新
    执行**并覆盖 channel 值；只有 `ainvoke(None, cfg)` 才从 checkpoint 的 `next`
    续跑。`runtime/bootstrap.py::invoke_graph_with_resume` 统一判定：有未完成
    checkpoint（`next` 非空）则续跑，否则正常执行；API 快路径
    （`api/app.py::_pending_steps`）同语义。此前 worker 崩溃后是"从头重跑"。
  - thread lease **执行期间续租**（`runtime/executor.py::_heartbeat_loop` 同时续 DB
    ownership lease 与 Redis lock TTL，`agent_thread_lease_renewed_total` /
    `agent_worker_heartbeat` 观测）。
  - **worker-owned 状态迁移的 owner CAS**：worker 提交 AgentRun 状态
    （`mark_succeeded` / `mark_failed` / `mark_retrying` / `mark_waiting_approval`）
    走 `repository.transition_owned()`；RUNNING 来源的 `mark_dead_letter` 走
    `repository.dead_letter_with_record()`（**同样的** owner + 存活 lease 谓词，
    并在**同一事务**里写 `agent_dead_letters` 行）。
    `run_id + status + worker_id + lease 未过期` 在**同一条 UPDATE** 里判定；
    `heartbeat()` 是原子 owner CAS（`renew_lease_owned`），RUNNING 接管是原子
    谓词（`takeover_running`），两个竞争者只有一个能接管。因此 **ownership 丢失后
    旧 worker 无法再提交状态**，也**不能靠迟到的续租给自己续命**（严格 lease
    expiry）。失去所有权抛 `RunOwnershipLost`，executor 读到当前状态即退出：
    不记失败、不重试、不进 DLQ、不消耗 attempt。外部路径（`cancel_run()`、
    DLQ 重放 / reconciler / 管理 API）**不**要求匹配 worker。
    证据：`tests/unit/test_agent_run_runtime.py` + 真实 PostgreSQL 下的
    `tests/integration/runtime/test_worker_ownership_cas.py`。
  - **未预期异常不得被 ACK（已修）**：`execute_run` 的外层 `except Exception`
    分支原本要把「run 停在 `QUEUED/RETRYING` 却没有任何待投递消息」这一情形
    用 `raise` 逃逸出任务（Celery 只在异常逃逸时才不 ACK，
    `task_acks_on_failure_or_timeout=False`），但那个 `raise` 写在
    `with contextlib.suppress(Exception)` **内部**，异常被自己吞掉，控制流落到
    `return RunStatus.FAILED.value` —— 等于 **ACK 了一个永远不会再被投递的 run**。
    告警指标照常上报（`record_retry_publication_failure`），恢复机制却是死的，
    与同文件 `RetryPublicationError` 分支的意图直接矛盾。现在该决定在 suppress
    之外做出。回归：`tests/unit/test_runtime_review_findings.py::TestStrandedRunMustNotBeAcked`。
  - **运维性 / 非进展性迁移显式声明（已修）**：`ALLOWED_TRANSITIONS` 被文档称作
    业务状态机的唯一真相源，但人工重放（`DEAD_LETTER → QUEUED`）、thread 竞争退避
    （`QUEUED/RETRYING → 自身`）与 RUNNING 接管（`RUNNING → 自身`）三条真实执行的
    边此前**绕过** `ensure_transition`，使该声明与实际行为不符。现拆成
    `runtime/statuses.py::ADMINISTRATIVE_TRANSITIONS` 并由
    `ensure_declared_transition()` 把关；「终态没有**自动**出口」这条契约继续成立且
    可测。回归：`tests/unit/test_hitl_run_status.py::TestAdministrativeTransitions`。
  - **失去所有权后的执行（`Partial`，仍非 fencing token）**：owner CAS 解决的是
    「stale worker 不能提交 AgentRun 状态」，这一层**依然成立且未变**。除此之外，
    失去所有权**已有协作式中止**：心跳 `renewed is False` 时 `_FenceGuard` 触发
    `_supervise_execution` **取消正在执行的图任务**并抛 `ExecutionFenced`，被取消的
    worker 不写任何终态、不消耗 attempt；`ToolRegistry.set_execution_fence` 让副作用
    工具在发起外部写之前只读复核 ownership（fail-closed），只读工具不受影响。
    回归：`tests/integration/runtime/test_stale_worker_fencing_pg.py`。
    **仍然没有 fencing token**：`AgentRun` 无 token 列，判定是只读
    `SELECT COUNT(*)`（`runtime/repository.py::owns_execution`），不是单调 token 比较。
    取消前已发出的外部调用无法回收；声明 `side_effect=False` 却实际写外部的工具不受
    治理。更不是 exactly-once（投递仍是 at-least-once）。
  - **broker 投递语义（**实测**，本轮修正了此前的错误表述）**：`make runtime-delivery`
    用真实 Redis broker + 真实 Celery 5.6.3 worker 子进程逐类测出——
    普通 Exception / `RetryPublicationError` / 软时间上限 / 硬时间上限全部走
    `Request.on_failure` 的 **`reject(requeue=False)`**（消息被**丢弃**，不重投）；
    只有 `WorkerLostError`（worker 进程被杀）触发重投，且**立即**重投无退避；
    `Reject(requeue=True)` 同样立即重投（实测 5 秒 80 次）。
    结论：**「让异常逃逸以触发 broker 重新投递」不成立**——逃逸与否都不改变消息被
    丢弃的事实。此前 `runtime/celery_app.py`、`runtime/executor.py`、
    `runtime/retry.py` 的注释与一个单元测试的 docstring 都写成了「拒绝并重新投递」，
    已更正。证据：`tests/integration/runtime/test_celery_delivery_semantics.py`。
  - **恢复闭环 = 数据库 AgentRun + 周期 reconciler（本轮补齐）**：队列消息只是
    **唤醒信号**，而唤醒信号随时可能丢（broker 重启、消息被清理、进程在 publish 前
    被杀）。因此承重结构是 `beat_schedule` → `runtime.reconcile_stuck_runs`，由 compose
    里**独立的 `beat` service** 驱动（`AGENT_RUN_RECONCILE_INTERVAL_SECONDS`，默认
    30s；刻意不内嵌 `worker -B`，因为 worker 可被 `--scale` 成多副本）。
    **验证的是接线契约，不是真实投递**：`beat_schedule` 条目存在 + reconciler 任务
    已注册 + compose 里存在独立 `beat` service 且 worker 命令不含 `-B`，由 CI 契约
    测试断言。**本仓库没有目标真的拉起 `celery beat` 进程观测周期投递**；beat 的
    healthcheck 判据（schedule 文件仍在被写）只在生产栈里成立。
    **边界**：`beat` 停摆 = 滞留 run 无自动恢复，只能手工
    `python3 scripts/reconcile_stuck_runs.py --apply`；`--dry-run` 只打印
    `list_recoverable_runs` 的结果，看不到 `--apply` 会走的 stale-`RUNNING` 回收与
    attempt 耗尽落 DLQ 两条路径。
  - **attempt 预算在领取点强制（本轮修复）**：`mark_running` 的两条领取/接管路径都在
    写状态**之前**比较 `max_attempts`；超预算拒绝领取并**终态**落 DLQ。必须终态：
    `list_recoverable_runs` 不比较预算，只拒绝执行会让被调度的 reconciler 无限重投。
  - `PENDING` run 仍不被 reconciler 覆盖：两阶段入队在 `mark_queued` 之前被杀会永久
    滞留（本轮未修，见 [limitations.md](../limitations.md) §3）。
  - **Run 事件流（新增）**：worker 写 Redis Stream `agent:run:{run_id}:events`
    （`runtime/events.py`），API 通过 `GET /api/runs/{run_id}/events` 以 SSE 转发，
    支持 `Last-Event-ID` 断点续读。事件负载走**字段白名单**，query/用户标识/凭据
    不入事件流。定位是**观测通道而非业务真相源**：best-effort resumable，
    **不是** exactly-once——单连接内不重复，但用较旧 `Last-Event-ID` 重连会重放
    已处理事件（重复），`replay=false` 与 idle 超时会造成缺口，`MAXLEN` 近似裁剪
    后的历史不可恢复（且近似裁剪不是硬上界）。
- **SSE + checkpoint 序列化修复（P0）**：`stream_callback` 曾作为 LangGraph channel
  （`core/state.py`）随 state 一起被 checkpointer 序列化，因是 async 可调用对象而
  抛 `TypeError: Type is not msgpack serializable: function` —— MemorySaver 与官方
  `AsyncPostgresSaver` **都**失败，生产默认 postgres 后端下 `/api/chat/stream`
  必然报错。现改为 contextvar 传递（`core/streaming_context.py`），节点经
  `get_stream_callback(state)` 读取（仍兼容从 state 取值的老调用方）。
  CI VERIFIED：真实 PG checkpointer 下 SSE 正常完成、`done` 帧、0 错误帧；
  回归测试 `tests/integration/runtime/test_sse_checkpoint_serialization.py`。
- **能力层级**：
  - Level 1（已实现，代码存在）：Postgres checkpoint、Redis session、Redis
    per-thread lock、AgentRun 真相源、Celery + Redis broker、worker execution、
    run_id dispatch、acks_late、reject_on_worker_lost、visibility_timeout、retry
    基础、tool ledger、idempotency helper、Prometheus metrics。
  - Level 2（本地验证，有命令 + artifact，真实 PG + Redis + 真实多进程 Celery）：
    `make runtime-e2e`（tests/integration/runtime，覆盖 checkpoint
    跨进程恢复 / thread-run 分离 / 同 thread 执行区间不重叠 / 跨 thread 并发耗时 /
    lease 非 owner 释放与 TTL 接管 / queue-worker 解耦 / worker kill -9 后从
    checkpoint 续跑 / 三次重试后成功 / permanent 不重试 / DLQ + 重放 / 副作用工具
    重复投递下的副作用去重 / 事件流与 SSE 续读）与 `make runtime-chaos`
    （结构化证据 JSON）。
    CI：`.github/workflows/ci.yml` 的 `runtime-e2e` job（postgres + redis service
    container）。两者的证据等级是 **CI VERIFIED**，生产集群仍 NOT_VERIFIED。
  - Level 3（未生产验证）：真实生产集群 / 多副本长期稳定 / 真实用户流量 /
    真实 ERP 写操作 / 大规模 queue backlog / K8s autoscaling / multi-region。
- **Evidence SHA 语义**：artifact schema `distributed-runtime-evidence/v2` 使用
  `tested_code_sha`（生成 evidence 时的被测代码 commit）+ `generated_at` +
  `overall_status`；artifact 自身随后提交到另一个 commit（生成时无法预知，
  `artifact_commit_sha` 为 null）。历史 v1 artifact 保留不改。
- **状态归属**：见 [runtime-state-ownership](../design/runtime-state-ownership.md)
  与 [ADR-009](../decisions/009-distributed-agent-runtime.md)。仍未实现的只有
  worker pool autoscaling / backpressure admission control / Kubernetes-HPA /
  multi-region；**DLQ 运维闭环已实现**（`GET /api/runs/dead` +
  `RunService.requeue_dead_letter` + `scripts/replay_dead_run.py` 复用原 `run_id`），
  **Run 事件流 SSE bridge 已实现**（`runtime/events.py` Redis Stream +
  `GET /api/runs/{run_id}/events`，支持 `Last-Event-ID` 续读，但只是
  best-effort 观测通道，不是业务真相源）。
  深化设计见
  [async-agent-worker-architecture](../design/async-agent-worker-architecture.md)。
- **验证命令**（需要真实 Redis/PostgreSQL；默认 skip）：
  ```bash
  TEST_REDIS_URL=redis://localhost:6379 \
  TEST_DISTRIBUTED_DB_URL=postgresql://postgres:postgres@localhost:5432/cosmetics_ai \
      pytest tests/integration/test_worker_crash_recovery.py tests/integration/test_thread_lock_redis.py -q
  # 生成机器可读 evidence（artifacts/distributed-runtime/<ts>/report.json）
  TEST_DISTRIBUTED_DB_URL=postgresql://postgres:postgres@localhost:5432/cosmetics_ai \
  TEST_REDIS_URL=redis://localhost:6379 \
      python scripts/verify_distributed_runtime.py
  # 或脚本
  scripts/repro_worker_crash_recovery.sh
  ```
  设计细节：[docs/design/distributed-agent-runtime.md](../design/distributed-agent-runtime.md)。

## 配置层级语义（runtime fallback ≠ 模板推荐值）

- `runtime fallback`: `core/config.py` 中 `os.getenv(...)` 的默认值。
- `deployment recommended value`: `.env.example` 与 `deploy/compose/` 模板值。
  两者可以不同，模板覆盖处必须注释说明（例如 `LLM_MAX_TOKENS`、`HTTP_TIMEOUT`、
  `LLM_ROUTER_TIMEOUT`）。
- `test override` / `production override`: 各自的环境配置文件显式覆盖。
- 任何一侧漂移会被 `scripts/audit_doc_consistency.py` 的 canonical config 检查捕获。

## 证据边界

- 缓存命中率（L1/L2/L3 总）与缓存各层访问延迟：观测端点/指标存在
  （`/api/cache/stats`、`cache_redis_latency_seconds` / `cache_qdrant_latency_seconds` /
  `cache_operation_duration_seconds`），但生产级数值均 `NOT_MEASURED`；
  缓存命中的收益语义是"跳过 Router/Agent/LLM 链路"，不宣称具体延迟数字。
- Provider authentication、provider token usage/billing、生产延迟/SLA、FCR、
  人工效率：`NOT_VERIFIED` / `NOT_MEASURED`（除非链接带 provenance 的当前 artifact）。
- 本地测试/fixture benchmark ≠ 生产证据。详见
  [docs/evaluation/production-evidence.md](../evaluation/production-evidence.md)。
- 历史报告快照位于 `docs/reports/**`（含日期），不作为当前事实入口。
- **RAG evidence 状态（当前 649-query 正式指标）**：当前 `NOT_VERIFIED`。
  该状态由 `scripts/rag_evidence_status.py` 从
  `artifacts/evaluation/rag-649/**/report.json` 中满足 formal full-run
  contract 的 artifact 动态推导（preflight-only / smoke subset artifact 与
  文档声明都不构成正式指标证据），文档行的状态必须与推导一致；
  已提交的 preflight artifact（provider auth blocker）时间点有效，
  不构成正式指标。
  RAG 评估的具体生命周期由 `scripts/project_facts.py`（benchmark 数/harness 事实）
  与 [docs/reference/rag-evaluation.md](rag-evaluation.md) 共同维护。

## 历史快照与当前事实的关系

- `docs/reports/plans/**`、`docs/reports/milestone/**`、`docs/reports/releases/**`
  均为 AUDIT / RELEASE SNAPSHOT，只在该快照执行时有效。
- Snapshot SHA != Current HEAD（用 `git rev-parse HEAD` 获取当前 HEAD）。
- ADR 的历史决策正文不修改；当决策被取代时只更新 Status 行（例如 ADR-003 被
  [ADR-007](../decisions/007-current-default-llm.md) 取代）。


## 交付治理增量（2026-11-26）

- #87 已合并至当前 main；标准 Compose 合成 MCP/A2A 通过 SDK/ToolRegistry 集成路径，显式开关保留，工业配置 fail closed。Compose 容器探针健康不等于模型 readiness：本地合成环境 `/api/health` 显示 provider 不可用；真实授权目录/TLS/ERP 仍待外部验收。
- #89 已合并，真实 PostgreSQL ledger 回归证明“外部成功但 receipt 未提交”的未知窗口不会盲目重发；fake 外部操作不等于 ERP 状态查询或跨系统 exactly-once。
- #88 Agent Eval 已合并；scripted 图回归不是真实模型质量或业务 KPI。exact-SHA main CI、协议互操作和部署状态见本文顶部链接及实时 GitHub 元数据。

- #76 已合入；#77 重叠方案已由同一工具拒绝重放、错误分类和 PostgreSQL 回归覆盖，关闭不独立合并。
- #79 [会话格式盘点](../operations/session-record-inventory.md) 已合入，仅离线聚合、无原文、无解密、无自动迁移；实际 store 覆盖及来源证明仍属外部授权项，统一见 #100。
- #81 真实轨迹诊断及 planned denominator 已合入；路由/参数/终态标签不等于独立业务 gold。#80 评测完整性加固已合并。

- 生成式响应缓存的生产读写禁用门禁由 #80 合并；开发模式保留评测，不影响 RAG 或工具结果治理。
