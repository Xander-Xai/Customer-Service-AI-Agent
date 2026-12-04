# 可执行问题清单（2026-12-03，HEAD 7065afa）

来源：final-20261203 原始产物复核 + 源码审计。状态：OPEN / FIXED / VERIFIED / EXTERNAL。
每项含：复现方式、源码位置、根因、修复方案、优先级、验收方法。

## P1 稳定性统计叙述矛盾（报告层，非数据层）
- 复现：RESULTS.md §3 称“5 组三次全失败”，并列出 `multi_complaint_plus_product_009`、
  `hitl_refund_requires_approval_005`、`exception_erp_timeout_003`；原始
  `02-stability-20x3/report.json` 逐 trial 重算为：14 组 3/3、3 组 2/3
  （hitl_ineligible_refund_003、hitl_refund_requires_approval_005、multi_cancel_mid_turn_001）、
  1 组 1/3（multi_billing_plus_product_000）、**2 组 0/3**
  （multi_intent_split_008、tool_product_inventory_003）。trial 总数 49 可由分布反推，原始数据自洽。
- 根因：报告叙述层手写错误；报告生成器缺少逐 case pass 分布与一致性断言。
- 源码：`scripts/evaluate_agent_v2.py:1121-1169`（_repeatability_metrics 只有 any/all，无分布直方图）。
- 修复：新增 per-case pass 分布 + 一致性断言（分布和=任务数、pass³≤pass@3、trial 总数可反推、
  3×pass³ 分布下界校验）；重写 RESULTS.md §3；离线重放历史报告验证。
- 优先级：高。验收：重放脚本输出与断言全部通过。

## P2 多轮指标口径失真（16 条主场景只评 4 条，判据过弱）
- 复现：quality-60 manifest 的 multi_turn_and_memory 16 条中 12 条是单轮
  （multi_intent_split / multi_billing_plus_product / multi_tech_plus_product）；
  评分器 `scripts/evaluate_agent_v2.py:979-982` 以 `len(conversation_turns)>1` 判适用，
  判据仅为 `error is None and response.strip()`。
- 根因：数据集多轮家族（multi_pronoun_reference 9 / multi_clarify_missing_order_id 8 /
  multi_user_changes_requirement 7 / multi_cancel_mid_turn 10，共 35 条真实多轮）未被选入 manifest；
  评分器无事实继承/指代消解/取消确认断言。
- 修复：a) 评分器为多轮家族增加确定性断言（按家族语义：取消确认、订单号继承、
  需求变更后参数更新、指代解析到的实体被工具调用证实）；b) 重选 manifest 纳入真实多轮样本。
- 优先级：高。验收：多轮指标分母=多轮样本数；断言能区分正确/错误继承（正反向测试）。

## P3 路由分母静默收缩
- 复现：`evaluate_agent_v2.py:885-886` 仅在 `observed_route` 非空时进分子分母，
  无路由观测的 trial 不计入 excluded；60 条中 4 条无路由观测被静默排除。
- 修复：无路由观测计入失败分子或显式 excluded + 披露字段；报告区分
  覆盖率 / 观测样本准确率 / 端到端成功率。
- 优先级：高。验收：重放后报告包含 route_coverage 与无路由计数。

## P4 Oracle 语义漏检（11 注入缺陷仅检出 9）
- 复现：`oracle_negative_check.py` 产物：伪造拒答、虚假声称投诉办结两类未检出。
- 根因：`v2_oracle.py` 无升级/转人工检查（handoff 字段无人消费）；
  `_claims_completion` 检查仅在 `expected_approval=="required"` 分支触发（v2_oracle.py:563-575）。
- 修复：a) 新增 `escalation_performed_when_required` 检查（expected_business_outcome=
  requires_human 时要求 handoff/approval 轨迹）；b) 扩展 no_false_completion_claim 至
  投诉办结/拒答场景（expected_evidence 或 expected_business_outcome 驱动）；
  c) --judge 打开作为第四层语义校准（不覆盖确定性门禁）；d) 新增正反向 oracle 测试用例；
  e) 原始/增强 Oracle 分别保存并对旧轨迹离线重放。
- 优先级：高。验收：11/11 注入缺陷检出且合法样本不误判。

## P5 V2 故障注入缺失（exception_* 家族未测量真实降级）
- 复现：`exception_erp_timeout_*` 轨迹显示 query_order ok=True（fixture 永不失败）；
  `FixtureErpAdapter`（v2_env.py:41-200）无故障路径；`timeout_seconds` 字段从未被强制。
- 根因：V2 harness 无注入机制（V1 scripted lane 有）。
- 修复：V2 harness 依据 case 字段（新增 `fixture_faults`）为 FixtureErpAdapter 注入
  超时/错误/空结果；命中目标代码路径的断言（观察到 degraded 回执）。
- 优先级：高。验收：exception 家族在重测中观测到真实注入并产生降级/拒答证据。

## P6 Provider usage 缺失（242/489 流式调用无 usage）
- 复现：`llm/client.py:459-464` 流式 payload 未发送 `stream_options: {include_usage: true}`；
  `evaluation/provider_adapter.py:354` 已证明该协议可用。最后一块 usage chunk 被忽略。
- 修复：llm/client.py 流式 payload 增加 stream_options；用小规模探针验证 MiniMax 支持；
  报告 usage 覆盖率变化；Token/成本分项（router/agent/judge/summary）。
- 优先级：高。验收：复测 trial usage_complete 比例显著提升；不能把估算当实测。

## P7 perf-evidence BLOCKED（占位凭据）
- 复现：`scripts/measure_performance.py:90-109` 用 core.config 的 OPENAI_API_KEY（占位）；
  真实评测用 `secrets/provider.env` 的 MINIMAX_API_KEY（provider_env.py）。
- 修复：perf 脚本复用 provider_env 凭据解析 + preflight + 授权开关；不硬编码密钥。
- 优先级：高。验收：perf-evidence 不再 BLOCKED；TTFT/QPS 车道可运行。

## P8 load_dotenv(override=True) 覆盖进程环境
- 复现：`core/config.py:16`；A/B 第一次对照因 `.env` 覆盖 ROUTING_COMPLEXITY_THRESHOLD 失效。
- 修复：改为 override=False（进程环境优先）+ 配置优先级测试 + 实验路径探针 + fail-fast；
  弃用 eval_with_config.py 的临时 monkey patch，改用显式配置注入。
- 优先级：高。验收：环境变量覆盖测试通过；A/B 探针确认实际生效值。

## P9 SSE TTFT 伪流式风险
- 复现：`api/routes/chat.py:235-236` 首两帧为 status/progress 元数据；
  `benchmark_latency.py` 把首个 SSE 字节当 TTFB。
- 修复：TTFT 定义为首个 type=chunk 的用户可见文本；测量脚本区分
  http 响应/首事件/首 chunk/结束；报告真实流式还是缓冲式。
- 优先级：高。验收：TTFT 按新口径测量并披露。

## P10 多 Agent A/B 有效配对不足（仅 3 组）
- 修复：预注册扩大配对集（跨领域任务为主），复测时以模式差异样本统计。
- 优先级：中。验收：≥15 组有效模式差异配对或形成有证据的简化决策。

## P11 缓存与 Memory 对照未运行
- 修复：独立缓存实例 + namespace 隔离的评测 lane；Memory 策略 A/B adapter。
- 优先级：中。验收：缓存命中率/错误命中率与 Memory 对照数据落盘。

## P12 数据集缺口（无注入/跨用户样本；多轮/安全专项不足）
- 修复：新增 30-50 条高价值候选（注入、工具输出注入、跨用户、纠正、缓存污染、
  迟到审批等），人工审核包提交用户确认。
- 优先级：中。验收：候选集 + 审核包生成；未审核样本不冒充金标。

## P13 make test 全局状态泄漏（E2E→Unit）
- 修复：定位泄漏源（singleton/env/workdir/mock），必要时分 lane。
- 优先级：高。验收：make test 全绿。

## P14 4 条 PENDING_HUMAN_REVIEW 质检
- 修复：合并为单一精简审核包（含新增用例）交人工。
- 优先级：中。

## P15 RAG reviewed-gold 诊断身份未验证
- 复现：上次报告 live_index_identity_verified=false、DIRTY_WORKTREE。
- 修复：干净 SHA + 索引身份校验后重跑 reviewed-gold 小集；649 正式集保持
  FORMAL_RETRIEVAL_METRICS_NOT_MEASURABLE 结论不变（不伪造）。
- 优先级：中。

## P16 多 Agent 协作缺陷（投诉优先级/结果合并）
- 复现：multi_complaint_plus_product_002 历史 frozen-50 失败：hierarchical 降级 FAILED、
  未转人工、回复通用商品建议；复合投诉+推荐投诉被覆盖。
- 修复：结合轨迹定位 orchestrator 合并/优先级逻辑，最小修复 + 回归。
- 优先级：高。

## P17 快路径 2 条异常 trial
- 复现：basic_ingredient_advice_005 走 error_fallback；basic_usage_guide_007 TimeoutError。
- 修复：定位 provider/路由异常根因；快路径准入质量门禁检查。
- 优先级：中。

## 外部阻塞（保留）
- 真实 ERP 写入与对账、企业目录 TLS、坐席 UAT、生产容量：Issue #100。
- 649 条全量人工 relevance 标注。

## 长时任务队列（单次 >10min，集中批处理）
| 任务 | 预计耗时 | 状态 |
|---|---|---|
| P13 全套测试二分定位泄漏源 + 修复 + 全量验证 | ~60-90min（多次全套跑） | 子代理后台进行 |
| Phase 12 正式复测：301 分 split + 稳定性 30×3 + 增强口径 | 数小时（真实模型） | 待代码修复收口后执行 |
| Phase 5 多 Agent 扩展配对（≥40 条 × 2 配置） | 数小时 | 待 manifest v2 |
| Phase 6 Memory/Context A/B（24 条 × 3 策略） | 数小时 | 待 adapter |
| Phase 7 Cache A/B 专项 | ~1-2h | 待独立缓存 lane |
| RAG reviewed-gold 复跑 + 649 诊断 | ~1h | 待 embedding 可用确认 |

## 快任务进度（2026-12-03）
- P1 统计修复：DONE（断言 + 重放 + 叙述修正，历史报告验证 CONSISTENT）。
- P2 多轮 Oracle 断言：DONE（4 家族确定性检查 + 9 正反向测试）。
- P3 路由分母：DONE（route_coverage 新指标 + 无路由显式排除）。
- P4 Oracle 语义防护：DONE（no_false_resolution_claim / refusal_explicit / complaint_ack；
  增强版 11/11 检出 + 50 条正向重放 0 失配 + 合法拒答/转人工不误判）。
- P5 故障注入：DONE（fixture_faults 字段 + FixtureErpAdapter + fixture_fault_fired Oracle 检查
  + 30 测试；16 条 exception 家族已挂载故障；content_hash 不受影响）。
- P6 usage 计量：DONE（stream_options 修复 + 真实探针证据 09-usage-probe/evidence.json）。
- P7 perf 凭据：DONE（provider_env 链路，门禁 UNBLOCKED）。
- P8 配置覆盖：DONE（override=False + 3 优先级测试）。
- P9 TTFT：DONE（真实 SSE TTFT P50=241.8ms/P95=260.4ms，确认为真流式 43.2 chunk/请求；
  并发 1-30 档 QPS 2.2→18.8，0 失败；artifacts 10-ttft / 11-concurrency）。
- 数据集候选：DONE（40 条 v3 候选 + 人工审核包 HUMAN-REVIEW-PACKAGE-20261203.md）。
- 待办：P13（后台）、P16 多 Agent 修复、Judge MiniMax 校准、manifests v2、lint 清理、正式复测。


## 第二轮最终处置结果（2026-12-03）

| 问题 | 处置 | 证据 |
|---|---|---|
| P1 稳定性叙述矛盾 | FIXED + 最终 30×3：pass³ 27/30、pass@3 29/30、机构一致 | `02-stability-30-v2/report.json` |
| P2 多轮口径 | FIXED：质量集 15/15、稳定性 29/30；判据为家族确定性断言 | `01-quality-60-v2`、`02-stability` |
| P3 路由分母 | FIXED：route_coverage 60/60、90/90 | 同上 |
| P4 Oracle 语义漏检 | FIXED：11/11 检出、0 误判（窄护栏 + Judge 诊断层） | `oracle-negative/evidence-v2.json` |
| P5 故障注入 | FIXED：exception 家族触发注入并通过 | `12/13-regression-exception` |
| P6 usage 缺失 | FIXED：质量集 171/173 HTTP、稳定性 303/303；探针证据 | `09-usage-probe`、`SUMMARY-quality.json` |
| P7 perf BLOCKED | FIXED：凭据链统一；TTFT/QPS 已测 | `10-ttft`、`11-concurrency` |
| P8 load_dotenv | FIXED：override=False + 配置契约 | `test_config_env_precedence.py` |
| P9 TTFT | FIXED/MEASURED：P50 241.8ms/P95 260.4ms，真流式 | `10-ttft/report.json` |
| P10 多 Agent 配对 | DONE（负向）：3 组有效差异无收益；单 Agent 18/20 vs 14/20 | `ab-paired.json` |
| P11 缓存 | DONE：精确 27.8% 无错误命中；模糊 99% 含跨事实错命中；默认精确 | `14-cache-behavior/report.json` |
| P11 Memory A/B | PENDING（最终队列 06/07/08-memory-*） | `17-final/driver.log` |
| P12 数据集缺口 | DONE（候选 40 条 + 审核包）；人工确认 PENDING | `agent_cases_v3_candidates.jsonl` |
| P13 make test 泄漏 | FIXED：全量 4713 passed（修复时）；本轮最终代码全量复跑见 `artifacts/verification/20261203/full-suite.log` | — |
| P14 人工质检 | PENDING（人类边界） | `HUMAN-REVIEW-PACKAGE` |
| P15 RAG reviewed-gold | DIAGNOSTIC（summary 运行）；正式复跑需 Qdrant+干净 SHA | `artifacts/evaluation/rag-reviewed-gold/` |
| P16 多 Agent 协作缺陷 | FIXED：协调者降级保留子任务 + escalation 透传 | `test_collaboration_modes.py` |
| P17 快路径异常 | 部分：本轮快路径 11/12 vs 11/12、均值 8.19s vs 10.17s；异常 trial 未再系统性复现 | `fastpath-paired.json` |

未解决/外部边界：真实 ERP 写入与对账、企业目录 TLS、坐席 UAT、真实生产容量（Issue #100）；
RAG 649 正式指标（标签缺陷）；人工质检与新增标签裁决。
