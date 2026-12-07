# Evaluation

> 🟢 CURRENT — 本文回答："这个项目的效果怎么衡量？你测过什么？测出来的数字是多少？"
>
> **核心立场**：把 `VERIFIED` / `NOT_VERIFIED` / `NOT_MEASURED` / `UNKNOWN`
> 当作**一等公民**。本文里的每个数字都标注证据来源；没有证据的地方直接写
> "未验证"，不写"应该还行"。
>
> 口径与契约的 canonical 位置是
> [reference/rag-evaluation.md](reference/rag-evaluation.md)；
> 本文是入口与解释层。

---

## 0. 2026-12-03 第二轮：评测体系修复与真实模型复测（入口）

第一轮冻结后，本轮针对评测器本身与已定位缺陷做了修复，并用真实 MiniMax-M3.1-Flash 复测：

- **统计口径**：报告生成器输出逐 case pass 分布并做一致性断言；离线重放
  `scripts/replay_eval_statistics.py`。第一轮稳定性叙述（“5 组三次全失败”）被更正为
  2 组 0/3 + 3 组 2/3 + 1 组 1/3（原始数据本就自洽）。
- **多轮指标**：从“无异常+非空回复”改为按家族的确定性断言（指代/订单继承、澄清后作答、
  需求变更跟随、取消确认）；v2 manifest 的多轮分母全部为真实多轮样本。
- **语义 Oracle**：新增假办结/假拒答/投诉承接护栏；11/11 注入缺陷检出，
  50 条 positive controls 重放：48 条不变、2 条预期故障注入变化
  (`exception_erp_timeout_001/004`)、0 条意外失配；合法拒答/转人工 0 误判；
  MiniMax Judge 作为校准前诊断层。
- **故障注入**：V2 harness 支持 `fixture_faults` 并校验“注入确实触达”，exception 家族
  不再跑 happy path。
- **计量**：流式补 `stream_options.include_usage`；真实探针与复测 trial usage 见证据。
- **缓存**：实测词法模糊回退会跨事实错误命中（仅订单号不同也命中），默认改为精确缓存。
- **性能**：真实 SSE TTFT（P50≈242ms）与本地并发 QPS 1→30 档已测量（非生产 SLO）。

最终结果（真实模型 + 合成业务环境，报告快照标签 `REAL_API_SYNTHETIC_ENV`，非环境变量）：
质量集 Oracle **55/60 = 0.9167**（门禁 PASS）、多轮 **15/15**、工具/参数 100%；
稳定性 30×3 **pass³ 27/30**、business 85/90、多轮 29/30、usage 100%；
A/B 有效模式差异仅 3 组且无多 Agent 收益；缓存精确 27.8% 无错误命中。
总体 artifact 状态仍为 `INCONCLUSIVE`（`route_exact_match` 未测、Judge 未校准），
**不是生产验证**。完整报告与 artifacts：[RETEST-20261203](evaluation/final-20261203/RETEST-20261203.md)、
`artifacts/eval/final-20261203/17-final-frozen-20261203/`。

---

## 1. 证据分级（本项目最重要的一个约定）

| 级别 | 含义 | 本项目现状 |
|---|---|---|
| **Level 1 — IMPLEMENTED** | 代码存在且可读，能指出 `file:line` | 图编排、工具循环、RAG、分布式 Runtime、HITL、OTel |
| **Level 2 — CI VERIFIED** | 真实基础设施 + 命令 + 可复查 artifact | `make runtime-e2e`（真实 PG + Redis + 多进程 Celery）、`make runtime-chaos`（SIGKILL worker 恢复）在 CI lane 上跑；OTel Collector 传输链路（`make otel-collector-smoke`）为 **LOCALLY VERIFIED**，不在 CI lane |
| **Level 3 — 生产验证** | 真实生产集群 / 多副本 / 真实流量 | **全部 NOT_VERIFIED** |

> **Level 2 ≠ 生产验证。** 本仓库任何文档都不得把 Level 2 说成"生产集群已验证"。

`NOT_MEASURED` 与 `NOT_VERIFIED` 也不是同义词：

- **NOT_MEASURED** = 没跑过，将来能跑
- **NOT_VERIFIED** = 跑了/审查了，结论是"无法确立"（例如根因是数据集缺陷）
- **UNKNOWN** = 不知道该测什么

机器守卫：`scripts/rag_evidence_status.py` 从 artifact **派生**状态，
文档不能自证；`scripts/audit_doc_consistency.py::check_unproven_current_metrics`
禁止在没有 provenance 的情况下写百分比。

---

## 1.5 单一导航：入口 → 数据归属 → 当前口径 → 历史报告

评测相关的入口、数据与报告只从这里进；`docs/reference/` 存当前口径，
`docs/reports/` 存带日期的历史快照，二者不得互换。

| 目的 | 唯一入口 | 数据归属（只读输入） | 当前口径 | 历史报告 / 证据 |
|---|---|---|---|---|
| 离线演示（无 Key） | `make demo-offline` | `deploy/fixtures/` 合成 fixture | [current-state](reference/current-state.md) | 运行输出 `artifacts/demo/` |
| Agent 行为回归 V1 | `make agent-eval` | `tests/eval/agent_cases.jsonl` + `gold_labels/`（人工确认才算分母） | [reference/agent-evaluation.md](reference/agent-evaluation.md) | `docs/reports/audit/` 带日期快照 |
| Agent Eval V2（真实模型） | `make eval-preflight` → `eval-smoke` → `eval-agent-v2`（需显式授权） | `tests/eval/agent_cases_v2.jsonl`（301 条）+ `docs/evaluation/agent-eval-v2-phase1-review-60.csv`（冻结 50 条） | [reference/agent-evaluation.md](reference/agent-evaluation.md) §8–8.10 | [冻结 50 报告](../artifacts/evaluation/agent-eval-v2/frozen-50-20261202/report.json)、[最小验收快照](reports/audit/2026-12-01-agent-eval-v2-minimal-acceptance.md)；离线重放 `scripts/replay_agent_eval_v2.py` |
| RAG 649 正式评测 | `make rag-eval-import` → `rag-eval-649-preflight` → `rag-eval-649` | `data/knowledge_base/knowledge_base_5000.jsonl` + `tests/eval/rag_benchmark.json`（shipped gold **有缺陷**，正式指标 NOT_VERIFIED） | [reference/rag-evaluation.md](reference/rag-evaluation.md) | `artifacts/evaluation/rag-649/`（含 import manifest） |
| RAG reviewed-gold 小集 | `make rag-gold-reviewed-eval` | `tests/eval/gold_labels/reviewed_gold.jsonl`（21 JUDGED / 5 EXCLUDED；16 条可测） | [reference/rag-evaluation.md](reference/rag-evaluation.md) §3.4 | [reviewed-gold 报告](../artifacts/evaluation/rag-reviewed-gold/20261202T105057Z/report.json)（诊断；`publication_eligible=false`，不报 Recall/NDCG） |

产出物归属：`tests/eval/` 是数据集与标签，`data/knowledge_base/` 是语料，
`artifacts/evaluation/` 是机器生成证据，`docs/reports/audit/` 是带日期的人工快照。
当前可复查的 frozen-50 49/50 报告在 `artifacts/evaluation/agent-eval-v2/frozen-50-20261202/`；
它是 Oracle 用例通过率，不是业务办结。`docs/reference/current-state.md` 是可复查口径的唯一当前入口。

2026-12-03 的最终专项评测（HEAD `7065afa…`）另立导航：
[预注册](evaluation/final-20261203/PREREGISTRATION.md) → [可信度审计](evaluation/final-20261203/CREDIBILITY-AUDIT.md)
→ [结果](evaluation/final-20261203/RESULTS.md) → [指标分级](evaluation/final-20261203/METRIC-GRADES.md) → [AI 辅助质检包](evaluation/final-20261203/QUALITY-REVIEW.md)
→ 原始报告 `artifacts/eval/final-20261203/*/report.json`。该轮新增 60 条分层诊断集、
20×3 稳定性、单/多 Agent 与 Fast Path 配对对照；不使用 frozen-50 分母，
不把 `a18fe3c` 的历史数字写成 HEAD 的重新实测结果。

---

## 2. 测了什么：四类评测

| 类别 | 测什么 | 状态 | 入口 |
|---|---|---|---|
| **A. 检索质量（RAG）** | Hit@K / Recall@K / Precision@K / NDCG@K / MRR@K，4 配置消融 | 流水线 **Implemented**；**正式指标 NOT_VERIFIED 且当前不可测** | `make rag-eval-649` |
| **B. 分布式 Runtime** | 跨进程 checkpoint、同 thread 串行、跨 thread 并行、工具幂等、崩溃恢复 | **Level 2 已验证**（有 artifact） | `make runtime-e2e` / `make runtime-chaos` / `make runtime-verify` |
| **C. 可观测性链路** | 5 个语义 span 是否真实到达 Collector | **Level 2 本地已验证** | `make otel-collector-smoke` |
| **D. 响应质量** | 完整性/准确性/简洁性/礼貌/相关性 | **Implemented，但是启发式**（关键词打分，非 LLM 判官） | `agents/evaluator.py` |
| **E. Agent 行为回归** | 路由、工具计划保真度、执行成功、安全边界、故障恢复、人工介入、任务完成 | **离线 Scripted 回放已实现；正式路由准确率 NOT_MEASURED（待人工确认）** | `make agent-eval`；指标契约见 [reference/agent-evaluation.md](reference/agent-evaluation.md) |

Agent Eval V1.3 新增 `tool_execution_success_rate`、`recovery_rate`、
`human_intervention_rate`、`safety_violation_rate`。这些是固定评测集上的应用层
行为指标；尤其 `human_intervention_rate` **不是生产转人工率**。业务需求与验收口径见
[requirements/business-requirements.md](requirements/business-requirements.md)。

### E 类评测：人工确认路由标签的最小可复核路径

原始 `tests/eval/agent_cases.jsonl` 中的 `llm_candidate` 只是候选标签，不能作为 `route_accuracy` 的真值。为了避免依靠人工随机挑选造成样本偏差，提供了确定性的**按 route 分层轮转抽样**：

```bash
python3 scripts/build_agent_eval_review_worklist.py --per-route 3 --limit 24
python3 scripts/approve_agent_eval_annotations.py --list
python3 scripts/evaluate_agent.py --print-annotation-status
```

抽样工作单默认落在 `artifacts/agent-eval/route-review-worklist.json`，**默认盲审**（不展示候选 `expected_route`），每个 case 的 `reviewer_route` 和 `reviewer_id` 始终为 null；`DRAFT_UNVERIFIED` **不自动变成** `human_confirmed`。独立审核者先基于 query 判断正确意图，再显式提交标签：

```bash
python3 scripts/approve_agent_eval_annotations.py --label 'route_产品咨询_001=product_info' --reviewer reviewer-01
python3 scripts/generate_agent_eval_cases.py --apply-approvals tests/eval/agent_annotation_approvals.json
python3 scripts/evaluate_agent.py --print-annotation-status
```

人工结果**允许不同于候选标签**，生成器使用经审核的 `expected_route`，不会删掉模型候选判断错误的 case 来抬高准确率；候选标签发生漂移时，旧审批将被拒绝应用。请勿由模型自动填充 `--reviewer` 或伪造人工确认。尚未有人审完，正式 `route_accuracy` 仍为 `NOT_MEASURED`。

**证据边界**：本次新增的是人工评测准备工具 + 回归测试，不是实际人工审核完成，更不是提供商真实模型跑分或生产准确率。

---

## 3. A. RAG 检索评测：流水线是真的，数字现在拿不出来

### 3.1 实现了什么

- **语料**：`scripts/generate_knowledge_base.py` 生成 5000+ 化妆品知识文档；
  `make rag-eval-import` 幂等导入 Qdrant + 重建 BM25 + 产出 manifest
  + **gold 覆盖率审计**。
- **数据集**：`tests/eval/rag_benchmark.json`，metadata 声明 649 条 query，
  按类别与难度分层。
- **指标**：`hit@{k}` / `recall@{k}` / `precision@{k}` / `ndcg@{k}` / `mrr@{k}`，
  multi-K = 1/3/5/8（`scripts/eval_contract.py:113-118`）。
- **消融** 4 个配置（`scripts/eval_contract.py:36-41`）：
  `vector_only` / `bm25_only` / `hybrid_no_rerank` / `hybrid_rerank`。
- **三种统计口径**（分母运行时动态计算，禁止硬编码）：
  `all_queries`（主口径，end-to-end）/ `retrieval_eligible` / `full_gold_covered`。
- **失败分类**：`TIMEOUT` / `PROVIDER_ERROR` / `GOLD_NOT_INDEXED` / `MISS_ALL` /
  `LOW_RANK`——保证"没召回"和"跑挂了"不会混进同一个平均数。
- **preflight gate**：`make rag-eval-649-preflight` 在全量跑之前先验
  provider auth / Qdrant 可用性 / BM25 索引，**不通过就不产生 artifact**。

### 3.2 为什么现在没有数字（这是重点）

**当前 649-query 正式指标状态：`NOT_VERIFIED`。**
而且不是"暂时没跑"，是**当前用这份数据集测不出来**：

> 根因审计（Issue #99，`scripts/rag_gold_label_provenance.py`）结论：
> `FORMAL_RETRIEVAL_METRICS_NOT_MEASURABLE_FROM_CURRENT_GOLD`

| 事实 | 含义 |
|---|---|
| 649 条 query 中仅 49 条能复现仓库唯一记录过的生成方式（同类别随机抽样） | 其余 600 条 gold 来源无仓库记录 |
| **没有任何一条 gold 是 relevance judgement** | gold 是"随机同类别文档"，不是"人工判定相关" |
| 另有 160 个 gold id 不在 5000 条语料中 | 40 条 query 全部 gold 缺失 |
| 上一轮 preflight 记录 `EMBEDDING_PROVIDER_AUTH`（401）+ `VECTOR_INDEX_EMPTY` | 那次是**环境问题**；当前主 blocker 是**数据契约问题** |

**为什么必须坚持不发数字？** 用"随机同类别文档"当 gold 算出来的
Hit@5 / MRR 是一个**看起来合理、实际无意义**的数字——
它衡量的是"检索器能不能召回随机同类的文档"，不是"能不能找到正确答案"。
**发这种数字比不发更糟**：它会在评审时被当作已验证结论，然后误导后续所有优化。

### 3.3 修复路径

已完成的部分：

- **Issue #99**（已关闭）：静态 provenance / root-cause 审计已落地。
- **Issue #119**（已关闭，PR #128）：版本化、provenance-enforced 的 gold 标注契约
  `rag-gold-label/v1` + 确定性离线校验器（`scripts/gold_label_contract.py`、
  `scripts/validate_gold_labels.py`）。新的 label 必须带
  `annotator` / `method` / `agreed` 等 provenance，且能被离线校验。

2026-12-02 已在此契约上冻结 **26 条 reviewed-gold**（21 JUDGED / 5 EXCLUDED，16 条可测）并完成 4 配置小集诊断；这证明消费方可用，但**不构成 649 正式指标**。还缺的一步是：为 649 benchmark 产出**完整、判断集 closed 的人工相关性标注**，并度量标注一致性（Kappa）。这是路线图项，需要标注预算；在此之前 `rag_formal_metrics_status` 保持 `NOT_VERIFIED`。

### 3.4 历史数字的正确用法

仓库里存在一份 2026-06 的 **30-query ChromaDB 历史快照**
（`docs/reference/rag-evaluation-report.json`）。
它**只能作为历史对比叙事**，不得当作当前事实；
且它评测的是已被 Qdrant 取代的旧向量库，不反映当前检索架构。

---

## 4. B. 分布式 Runtime：这是本项目证据最硬的部分

### 4.1 测什么

| 检查 | 断言 |
|---|---|
| `checkpoint_cross_process` | worker A 写下的 checkpoint，worker B 能读到并续跑 |
| `same_thread_serialization` | 同 thread 第二个获取者在持有期间**拿不到**锁，释放后能拿到 |
| `different_thread_parallelism` | 不同 thread 能**同时**持锁（不误串行） |
| `tool_idempotency` | 重复投递同 `operation_key` 的副作用工具，**实际执行次数 = 1** |
| 崩溃恢复 | `SIGKILL` worker → 未 ACK 任务经 `visibility_timeout` 重投 → lease 过期后接管（attempt+1）→ **从 checkpoint `next` 续跑** → 副作用仍然只发生一次 |

### 4.2 artifact（可复查）

| artifact | schema | 结论 |
|---|---|---|
| `artifacts/distributed-runtime/<ts>/report.json` | `distributed-runtime-evidence/v2` | `overall_status: PASS`，带 `tested_code_sha` + `generated_at` |
| `artifacts/runtime/chaos-<ts>.json` | — | `result: PASS`，8 步含 `sigkill_worker_group` / `restart_worker` / 恢复后 `attempt: 2` / `worker_switched: true` / `ledger_hits: 1` |
| `tests/integration/runtime/` | — | 91 个真实基础设施测试（真实 PG + Redis + 多进程 Celery） |

`make runtime-e2e` 始终注入 `TEST_DISTRIBUTED_DB_URL` / `TEST_REDIS_URL`，
**基础设施缺失时是硬 FAIL，不静默 skip**。这是有意的：
一个会因为"环境没配"而变绿的测试，比没有测试更危险。

### 4.3 没测的（Level 3）

真实生产集群 / 多副本长期运行 / 真实用户流量 / 真实 ERP 写操作 /
大规模 queue backlog / K8s autoscaling / multi-region。
**不宣称。**

---

## 5. C. 可观测性链路验证

`make otel-collector-smoke` 对**真实运行的** OTel Collector
（`otel/opentelemetry-collector:0.162.0`，OTLP/gRPC）验证：

- `setup_tracing(app)` 真的装了 TracerProvider
- 应用真的 `force_flush` 成功
- **5 个语义 span 全部到达**：`csai.agent.execute` / `csai.agent.execute.resume` /
  `csai.rag.retrieve` / `csai.llm.chat_completion` / `csai.tool.execute`
- 隐私 canary **未出现**（敏感属性确实被过滤掉了）

artifact：`artifacts/observability/otel-collector-<ts>/report.json`
（`otel-collector-evidence/v1`，`status: VERIFIED_LOCAL`，带 git sha 与 dirty 标记）。

**未验证**：持久化/可查询 trace 后端（collector 目前只有 `debug` exporter）、
真实流量下的 span 采样与保留策略。

---

## 6. D. 响应质量：启发式，不是判官

`agents/evaluator.py` 的 `ResponseEvaluator` 对五个维度打分：
完整性 / 准确性 / 简洁性 / 礼貌 / 相关性。

**它怎么打分？** 关键词与句式启发式（例如"您好"计入礼貌、
长度阈值计入简洁性）。**不是 LLM-as-judge。**

| 优点 | 局限 |
|---|---|
| 无模型调用、完全确定性 | 测不了语义质量（"答非所问但用词礼貌"会给高分） |
| 可作 CI 门禁，无 API 依赖 | 分数与人工判断的相关性未验证 |
| 无出网，适合离线 demo | 无法泛化到开放式回答 |

**它真正的用途是"要不要升级重试"的触发器**，不是质量度量。
在 `agents/response_agent.py:316` 低分时升级协作模式重跑一次。

### 6.1 Agent 行为评测：Agent Eval V1 已实现；语义质量 judge 仍缺

**Agent Eval V1 已落地**（`evaluation/agent_eval/`）：在**真实编译图**上回放
JSONL 行为用例，用**脚本化 LLM**（零出网）度量编排 / 治理 / 路由层行为 ——
路由、工具执行保真度、HITL 触发与闸门连通性、降级路径、步数、业务完成率。
每个指标带 `numerator` / `denominator` / `excluded` 与**证据边界**；
见 [reference/agent-evaluation.md](reference/agent-evaluation.md) 与
`make agent-eval` / `make agent-eval-contract`。

**仍然缺的**是**语义质量 judge**（LLM-as-judge）与**人工确认的 golden 标签**：

- Agent Eval V1 的 `expected_route` 目前全部是 `llm_candidate`，人工确认数 **0**，
  因此 `route_accuracy` 报 `NOT_MEASURED`（刻意设计：不许用自己生成的标签
  验证自己）；人工确认入口 `scripts/approve_agent_eval_annotations.py`；
- 它**不测**模型能力（工具选择质量、答案正确性）—— 那需要 LLM-as-judge 与
  真实 provider，`agents/evaluator.py` 仍只是启发式关键词打分。

补齐方向见 [PROJECT_FINALIZATION_PLAN.md](reports/audit/PROJECT_FINALIZATION_PLAN.md) P2-2。

---

## 7. 质量门禁：CI 里到底卡什么

| 门 | 内容 | 阻塞性 |
|---|---|---|
| `lint` | 固定版本的 `ruff check` + `ruff format --check` | **阻塞** |
| `test` | 3 个 Python 版本矩阵；MCP 契约**禁止静默 skip**；覆盖率 `--fail_under=80` | **阻塞** |
| `dev-compat` | pytest 8 时代兼容性通道；`pytest-asyncio` 下限断言 | 阻塞 |
| `runtime-e2e` | 真实 PG + Redis + 多进程 Celery + chaos 脚本，**断言 `result == "PASS"`** | 阻塞 |
| `security` | 严格 mypy（7 个新模块）、`bandit`、`check_secrets.py` + 硬编码 key grep | 部分阻塞 |
| `build-and-push` | main 推送 → GHCR | — |
| `deploy` | 需 `vars.DEPLOY_HOST`；容器内健康探测 + **Celery 原生 worker 就绪断言** | 条件 |

> **`make audit-docs` 未接入 CI workflow**：它是**本地/提交前**的文档一致性
> 守卫（链接/配置/OpenAPI/生命周期/指标声明/Mermaid 结构/HITL 默认值/状态机/
> 生产声明），不是 CI lane。不要把它列进"CI 卡什么"。

**为什么 MCP 契约不允许 skip？** 一个会因为"依赖没装"而变绿的测试
证明了不了任何事，却会给人"已验证"的错觉。所以 CI 里 MCP SDK 是**硬安装失败**，
契约测试跑不起来就是**硬失败**。

**为什么 `deploy` 要用 Celery 原生就绪探测？** 原来的
`docker compose ps worker` 只要 compose 文件能解析就返回 0——
worker 实际没起来也算"成功"。换成 `inspect ping` → `pong` 才是真检查。

---

## 8. 怎么自己复核这些结论

```bash
# 当前事实（版本/模型/路径数/评测状态），不硬编码任何数字
make facts

# 文档一致性守卫（链接/配置/OpenAPI/生命周期/指标声明/Mermaid 结构/HITL 默认值…）
make audit-docs

# 真实基础设施验收（需要 PG + Redis；缺失时硬 FAIL）
make runtime-e2e
make runtime-chaos
make runtime-verify

# RAG 评测流水线（preflight 不通过则不产生 artifact）
make rag-eval-649-preflight
make rag-eval-649-smoke      # 前 16 条，冒烟，不是正式证据
make rag-eval-649            # 正式全量 4-config 消融

# gold 标注契约离线校验
python3 scripts/validate_gold_labels.py

# 测试规模（以当前输出为准，不要从文档抄数字）
pytest --collect-only -q
```

---

## 9. 明确不测 / 测不了的东西

| 项 | 状态 | 理由 |
|---|---|---|
| 649-query 正式检索指标 | **当前不可测** | gold 非相关度标注（数据契约缺陷） |
| 真实用户满意度 / NPS | 无 | 无真实流量 |
| P99 延迟 / 容量基线 | 无 | 有 8 个 benchmark 脚本，但**无 SLO 定义、无生产基线** |
| 生产 SLA | **不声明** | 无生产环境，无证据 |
| LLM-as-judge 语义质量 | 未实现 | 现为启发式 |
| Agent 行为回归 | 未实现 | 见 6.1 |
| 真实 ERP 写操作正确性 | **未验证** | 只用 `tools/hitl_staging_tools.py` 验证了治理机制 |

---

## 10. 延伸阅读

| 你想知道 | 去 |
|---|---|
| RAG 评测口径与契约（canonical） | [reference/rag-evaluation.md](reference/rag-evaluation.md) |
| gold 标注契约与校验器 | [reference/rag-gold-label-contract.md](reference/rag-gold-label-contract.md) |
| gold provenance 审计结论 | [reference/rag-gold-label-provenance.md](reference/rag-gold-label-provenance.md) |
| 分布式 Runtime 证据边界（Level 1/2/3） | [evaluation/distributed-runtime-evidence.md](evaluation/distributed-runtime-evidence.md) |
| provider / 生产证据语义 | [evaluation/production-evidence.md](evaluation/production-evidence.md) |
| 事实驱动工程标准 | [standards/evidence-driven-engineering-loop.md](standards/evidence-driven-engineering-loop.md) |
| 测试分层与新增测试落位 | [reference/testing-guide.md](reference/testing-guide.md) |
| 已知不宣称项 | [limitations.md](limitations.md) |
