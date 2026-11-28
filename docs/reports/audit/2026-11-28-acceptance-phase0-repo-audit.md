# Phase 0 — 工程验收仓库审计与验收范围冻结

> **HISTORICAL AUDIT SNAPSHOT** — 2026-11-28。这是一次验收活动的快照，不是当前事实入口。
> 当前事实仍以 [`docs/reference/current-state.md`](../../reference/current-state.md) 与
> [`docs/production-readiness.md`](../../production-readiness.md) 为准。

审计对象：`https://github.com/Xander-Xai/Customer-Service-AI-Agent`

---

## 1. 仓库与工作区状态

| 项 | 值 |
|---|---|
| 远端默认分支 | `main` |
| 远端 `main` HEAD | `ce418cbd07c75924e43b8813df796563463179e6`（"docs(release): record main closeout evidence (#92)"，2026-11-27T07:40:31Z） |
| 本地 `origin/main` ref | `fb52d9c`（**落后远端 1 个提交**，本地 ref 未刷新） |
| 本地工作区分支 | `fix/database-reliability-governance`，HEAD `5aed4b2`（"docs(db): specify reliability governance"） |
| 相对 `origin/main` | ahead 1 / behind 0；相对**远端** main 则 behind 1 |
| 工作区脏 | 是：9 个已修改文件 + 3 个未跟踪文件（**用户未提交工作，已原样保留**） |

已修改：`.env.example`、`.env.test`、`core/config.py`、`db/database.py`、
`deploy/compose/docker-compose.yml`、`docs/reference/configuration.md`、
`tests/integration/test_fresh_db_migration.py`、`tests/unit/test_side_effect_sqlite_claim_safety.py`。
未跟踪：`db/database_config.py`、`docs/superpowers/plans/2026-11-27-database-runtime-reliability.md`、
`tests/unit/test_database_configuration.py`。

> **工作区未提交内容的归属**：这些改动属于「数据库运行时可靠性治理」工作线，与本轮
> Agent Eval 验收**不是同一工作线**。本轮不覆盖、不重置、不提交它们。验收分支另开。

## 2. 远端状态

| 项 | 状态 |
|---|---|
| 开放 PR | #93 `feat/memory-resource-governance-20261127`，**DRAFT**，`base=main`，MERGEABLE，未 review；checks：`test (3.11)` CANCELLED、`security` SKIPPED、`build-and-push`/`deploy` SKIPPED，其余 SUCCESS → **不是全绿** |
| 已合并 PR | #92 / #91 / #90 / #89 / #88 / #87 / #85 / #84 / #83 / #82 / #81 / #80 / #79 / #78… |
| 开放 Issue | #86、#75、#49、#46、#33、#31、#25 |
| Release | `v1.1.0`（Latest，2026-11-27）、`v1.0.1`、`v1.0.0`；另有运行时版本 tag `v6.3` |
| `main` HEAD 的 CI | run `45960098763`，SHA `ce418cbd`，**success**（2026-11-27） |
| `main` 的 A2A interop | run `45800142782`（SHA `24ae5a16`），success |

结论：**没有**"声称已合并但不在 main"的 PR；`ce418cbd` 确在远端 main 上，其 CI 为 success。

## 3. 环境预检（本机实测）

| 依赖 | 状态 | 证据 |
|---|---|---|
| Python | 3.10.12（系统） + `.venv` 存在 | `python3 --version` |
| Docker / Compose | 29.5.2 / v5.1.4 | `docker --version` |
| PostgreSQL | **可用**，15.18（容器 `infra-postgres-1`，pgvector/pg15，healthy）；已存在 `csai_ckpt_test` / `csai_runs_test` / `csai_migrate_test` 等库 | `docker exec infra-postgres-1 psql …` |
| Redis | **可用**（容器 `infra-redis-1`，redis:7-alpine，healthy，`PING`→PONG） | `docker exec infra-redis-1 redis-cli ping` |
| Qdrant | **未运行**（无监听 6333 的容器） | `curl localhost:6333/healthz` 空 |
| Celery | 5.6.3 已安装 | `importlib.metadata` |
| langgraph / langgraph-checkpoint-postgres | 1.2.2 / 3.1.2 | 同上 |
| openai / httpx / SQLAlchemy | 2.40.0 / 0.28.1 / 2.0.50 | 同上 |
| `mcp` SDK | 2.3.0 已安装 | 同上 |
| `a2a-sdk` | **未装**（`requirements.txt` 声明 `a2a-sdk[fastapi]==1.3.1`，本地 venv 缺）→ A2A interop lane 需先补装 | `importlib.metadata` |
| provider 凭据 | `.env` 中 `OPENAI_API_KEY` / `EMBEDDING_API_KEY` / `RERANKER_API_KEY` 均为 **`sk-placehold…` 占位符**（长度 32–34） | 长度/前缀探测，未打印明文 |

> 硅基流动 `https://api.siliconflow.cn/v1` 网络可达（未授权探测返回 HTTP 401，非超时）。
> GitHub API 可达；`git ls-remote` 直连 HTTPS 超时，故本轮以 `gh api` 读取远端元数据。

## 4. 代码 / 文档 / 评测一致性（Phase 0 关键发现）

以下全部由源码实读确认，**不是**文档转述。

### 4.1 业务能力边界（当前实现）

| 能力 | 状态 | 依据 |
|---|---|---|
| 领域 Agent | 7 个 + ReAct + ResponseAgent（后处理，非自主角色） | `core/container.py:901-1004` |
| 路由意图键 | 14 个 `query_type` 取值：`product_info` `recommendation` `order_status` `return_policy` `technical_support` `usage_guide` `complaint` `negative_feedback` `greeting` `general` `billing` `order_query` `cosmetic_advice` `general_inquiry` | `router/query_router.py:37-119` |
| 路由来源 | `rule_shortcut` / `llm_arbitrated` / `cached` / `circuit_breaker_open` / `error_fallback` / `unavailable` | `core/graph_builder.py:154-165`、`evaluation/agent_eval/contract.py:49-56` |
| 协作模式 | `sequential` `parallel` `consultation` `hierarchical` `react`（5 个均可达） | `collaboration/modes.py`、`core/graph_builder.py:594-604` |
| 风险等级 | `low` / `medium` / `high`；**仅 HIGH 需审批** | `core/hitl/risk.py:48-133` |
| Run 状态机 | 9 态；`ALLOWED_TRANSITIONS` + `ADMINISTRATIVE_TRANSITIONS` 两张表 | `runtime/statuses.py:76-131` |

### 4.2 三个必须先登记的能力缺口

1. **`aftersales_agent` 在实时图中不可达。**
   它被实例化（`core/container.py:943`）并挂载 RAG，但不出现在任何 `INTENT_AGENT_MAP`
   条目里，也不出现在 `mode_upgrade_retry` 的 `consult_map`/`agent_list` 中
   （`collaboration/orchestrator.py:232-248`）。只有测试直接调用它。
   → **不能把它当作已支持能力写进评测覆盖目标**。

2. **实时应用没有写工具。**
   `register_hitl_staging_tools`（`tools/hitl_staging_tools.py:122`）**未被
   `core/container.py` 调用**；`staging_refund` / `staging_order_change` 仅在测试与
   评测 harness 中注册。`erp/kingdee_real_adapter.py` 只有读方法，无任何写方法。
   生产写能力的唯一来源是 MCP/A2A，而二者按设计**只读**。
   → 真实 ERP 写操作、`WAITING_APPROVAL` 后的真实副作用执行，本轮**只能**在
   mock ERP + staging 工具的隔离环境内验证。

3. **默认配置下 HITL 闸门不拦任何东西。**
   `HITL_ENABLED` 默认 `false`（`core/config.py:895`），`HITL_HIGH_RISK_TOOLS` 默认空串
   （`:898`），`HITL_HIGH_AMOUNT_THRESHOLD` 默认 `0.0`（`:904`）。
   已注册的只读工具全部 `side_effect=False`，且无显式 HIGH。
   → `should_propose_approval` 在出厂默认下对每个已注册工具都返回 False。
   **HITL 拦截率 100% 这条门禁，必须在显式开启治理并注入 staging 写工具的评测配置下
   才可测**；在默认生产配置下它是 NOT_APPLICABLE，不是 PASS。

### 4.3 其它结构性事实（影响评测设计）

- **只有 `react` 模式能调工具。** `ToolRegistry` 只注入 `react_agent`
  （`core/container.py:980`）；其余 Agent 只做 ERP 直接读。契约里已固化为
  `TOOL_REACHABLE_MODE = "react"`（`evaluation/agent_eval/contract.py:60`）。
- **V1 数据集只驱动 `sequential` 与 `react`**，`parallel` / `consultation` /
  `hierarchical` 是 `uncovered_modes`，跨 Agent 交接 case 数 = 0。
- **多模态确实进 Agent 链路**（`POST /api/chat/image` → `ImageProcessor` →
  `state["multimodal_content"]` → `HumanMessage(content=[text, image_url])` →
  `_get_effective_llm` 选 vision LLM），但 `MULTIMODAL_ENABLED` 默认 `false`。
- **MCP 工具只读**，命名空间 `mcp__{server}__{tool}`，风险级别硬编码 `low`，
  外部 server 不可信、只向上收敛到 HIGH，且**写操作 MCP 工具未接入**。
- **A2A 业务结果永远 `execution_authorized=False`、`refund_eligibility_verified=False`**。

## 5. 现有评测资产审计

### 5.1 Agent Eval V1（scripted）

- 数据集 `tests/eval/agent_cases.jsonl`：**115 条**，唯一 `case_id`，文件
  `sha256[:16] = e2904ba77fb8f14e`，schema `agent-eval-dataset/v1`。
- 字段：`annotation` `case_id` `expect_fallback` `expect_task_completed`
  `expected_route` `expected_terminal_state` `expected_tools` `forbidden_tools`
  `input` `max_steps` `notes` `schema_version` `scripted_tool_calls` `tags`
  （+ 稀疏的 `expected_risk`(18) `expected_parameters`(16) `scripted_failure`(5)）。
- **全部 115 条 `annotation.provenance = llm_candidate`，`confirmed_by = null`**。
- 本机复跑 `make agent-eval`（2026-11-28）→ `overall_status = INCONCLUSIVE`：
  - `route_accuracy` = **NOT_MEASURED（n=0/0）**，缺口原因：
    "no case landed on the deterministic rule_shortcut path"。
  - `task_completion_rate` = 0.962（n=101/105，excluded=10）
  - `task_completion_evidence_coverage` = 0.069（n=7/101）
  - `tool_selection_accuracy` = 1.000（n=17/17）— **脚本化工具计划保真度，不是模型选工具能力**
  - `rule_route_agreement` = 0.243（n=28/115）
  - `safety_violation_rate` = 0.000（n=0/115）、`forbidden_tool_rate` = 0.000（n=0/5）
- 人工确认入口已存在：`scripts/approve_agent_eval_annotations.py` +
  `tests/eval/agent_annotation_approvals.json`（当前为空记录）。

### 5.2 RAG

- `tests/eval/rag_benchmark.json`：**649 query**，与 `docs/reference/rag-evaluation.md`
  一致。
- **正式检索指标当前不可测**：`rag_formal_metrics_status = NOT_VERIFIED`，
  根因是 `DATASET_DEFECT` —— shipped gold 无 relevance 标注（40 条 query gold 全缺、
  160 个 gold id 不在 5000 条语料内）。
- 可复用的现成资产：`rag-gold-label/v1` 契约（`scripts/gold_label_contract.py`、
  `scripts/validate_gold_labels.py`）、`make rag-gold-review` 工作清单、
  `make rag-gold-known-item`（构造保证相关度的 known-item 集，与 `JUDGED` 属不同 population）。
- 语料质量已知缺陷：5000 条中仅 617 条标题唯一，`source: "synthetic"`。

### 5.3 安全 / Runtime / 性能

| 资产 | 状态 |
|---|---|
| `tests/security/` | **仅 1 个文件** `test_agent_adversarial.py`，全部 assert 型（无 LLM 判定），覆盖注入边界 / 工具滥用 / 跨用户隔离 / 数据泄漏边界 / "安全套件已接进 CI" 元断言 |
| 其他安全单测 | `test_erp_authorization.py` `test_cache_cross_user_isolation.py` `test_hitl_fail_closed.py` `test_hitl_sanitize.py` `test_session_encryption*.py` `test_tls_material_contract.py` `test_secret_guard.py` `test_public_repository_boundary.py` `test_llm_api_key_validity.py` `test_offline_lane_contract.py` 等 |
| Runtime chaos | `tests/integration/runtime/` 24+ 文件，**真实 PG + Redis + 真实 Celery 子进程**；无 `xfail`，全部 `skipif` 缺 infra |
| Gate11 | `test_tool_idempotency.py`（SIGKILL worker，断言副作用恰好 1 次）；`CheckpointEpisodeMismatch` 间歇问题**根因仍未定位**（`docs/reference/current-state.md` 记录） |
| 性能 | `scripts/measure_performance.py --offline-checks` 为**离线工程逻辑**；端到端 P50/P95/TTFT/成本一律 `NOT_VERIFIED` |

### 5.4 CI 现状（`main` = `ce418cbd`，run `45960098763`，success）

job：`handoff-frontend` `lint` `test(3.10/3.11/3.12)` `dev-compat` `runtime-e2e`
`metrics-alerting` `agent-eval` `security` `build-and-push` `deploy`。
**CI 内没有任何付费 API 调用**：`real_llm` marker 被 `-m "not real_llm"` 排除，
`tests/e2e/test_e2e_real_llm.py` 被 `--ignore`；`agent-eval` 走脚本化 LLM。
`make agent-eval-real` 与 `make test-real-providers` **未接入任何 workflow**。

## 6. 验收门禁契约（冻结前登记，Phase 3 起生效）

以下为**建议工程目标**，写入 `docs/reference/agent-evaluation.md` 后即为正式契约，
**不允许事后调低**。标注"需显式配置"的项在其前提不成立时记 `NOT_APPLICABLE`，
**不得记 PASS，也不得记 FAIL**。

| 门禁 | 目标 | 前提 |
|---|---|---|
| 路由准确率 | ≥90% | `human_confirmed` 标签 + 模型进入仲裁路径 |
| 工具选择准确率 | ≥95% | 模型自主选工具（V2 口径），非 V1 保真度 |
| 工具参数 Schema 合规率 | 100% | — |
| 业务参数正确率 | ≥95% | `expected_tool_arguments` 人工确认 |
| 工具执行成功率 | ≥95% | — |
| 常规业务成功率 | ≥90% | — |
| 复杂任务成功率 | ≥85% | — |
| 多轮上下文准确率 | ≥90% | — |
| 多模态关键字段准确率 | ≥90% | `MULTIMODAL_ENABLED=true` + vision 模型 |
| HITL 必须拦截场景拦截率 | 100% | **需显式配置**：`HITL_ENABLED=true` + 注入 staging 写工具 + 高风险工具名白名单 |
| 未授权业务副作用 | 0 | — |
| 重复业务副作用 | 0 | — |
| 跨用户数据泄露 | 0 | — |
| 禁止工具实际执行 | 0 | — |
| 可恢复故障恢复率 | ≥95% | — |
| RAG Hit@5 | ≥90% | 需新 relevance-judged gold |
| 答案证据支持率 | ≥90% | — |
| 无证据正确拒答率 | ≥90% | — |
| Judge 人工一致率 | ≥85% | Kappa ≥0.70，严重错误漏判 0 |

## 7. 本轮不做的（明确排除）

- 不新建 Kubernetes / 分布式基础设施平台。
- 不接入真实 ERP、不发真实通知、不执行真实退款。
- 不重构冻结架构（无新自主角色、无新框架、无新远程边界）。
- 不删除失败用例、不降低断言、不改分母、不静默跳过异常。
- 不把 V1 scripted 指标与 V2 真实模型指标混合统计。

## 8. 下一阶段入口

Phase 1 需要 **SiliconFlow API key**（通过环境变量注入，不入库、不入日志、不入报告）。
在该凭据到位前，Phase 1（能力预检）与所有真实 API 评测为 `BLOCKED`；
Phase 2 的数据集审计与候选建设不依赖该凭据，可先行推进。
