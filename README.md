<div align="center">

# Customer Service AI Agent

**Routing-first · Durable Execution · Governed Tools · Honest Evaluation**

基于 LangGraph 的客服 Agent 工程参考实现：受控路由与领域工作流、可恢复耐久 `AgentRun`、服务端风险审批/坐席接管，以及带证据边界的可复现评测。

[![Main CI](https://github.com/Xander-Xai/Customer-Service-AI-Agent/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Xander-Xai/Customer-Service-AI-Agent/actions/workflows/ci.yml)
![Python 3.10–3.12](https://img.shields.io/badge/python-3.10%20%7C%203.11%20%7C%203.12-blue)
![Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-green)
[![Latest Release](https://img.shields.io/github/v/release/Xander-Xai/Customer-Service-AI-Agent)](https://github.com/Xander-Xai/Customer-Service-AI-Agent/releases)
[![Open Issues](https://img.shields.io/github/issues/Xander-Xai/Customer-Service-AI-Agent)](https://github.com/Xander-Xai/Customer-Service-AI-Agent/issues)

[快速开始](#快速开始) · [架构概览](#架构概览) · [验证状态](#项目状态与验证边界速览) · [业务场景与评测](#业务场景与评测) · [目录与数据结构](#仓库目录地图四层逻辑架构) · [文档路线](#文档与工程阅读路线) · [License](#license)

</div>

---

这是一个独立维护的客服 Agent 工程参考实现，展示可检查、可运行的 Agent Runtime 与业务安全边界；它**不是**通用 Agent Framework，也不代表任何企业的官方或生产系统。

> **PRODUCTION NOT_VERIFIED**：生产验收尚未完成。多副本长期稳定与 autoscaling、企业 provider / 真实 ERP 写入、容量 SLO 和人工坐席 SLA 均须按 [Production Readiness](docs/production-readiness.md) 单独验证；本地演示与 CI 不构成生产验收。

## 为什么值得看（核心设计原则）

| 原则 | 实现边界 | 代码入口 |
|---|---|---|
| **Routing-first orchestration** | 先做领域意图路由，仅在多领域复合任务时启用有界并行或固定主从协作；不是无边界自主多 Agent 规划 | [`core/graph_builder.py`](core/graph_builder.py) · [架构说明](docs/architecture.md) |
| **Durable Agent Runtime** | 只读快路径与异步耐久路径分流；`AgentRun`、PostgreSQL checkpoint、Redis lease lock、Celery worker 与恢复协调器保障中断可恢复 | [`runtime/`](runtime/) · [Runtime 设计](docs/design/agent-runtime.md) |
| **Governed side effects** | Function Calling、MCP 与 A2A 均经统一 `ToolRegistry` / 授权 adapter；高风险动作进入 HITL 审批 interrupt，客户转人工走独立工单生命周期 | [`tools/`](tools/) · [`core/hitl/`](core/hitl/) · [工具边界](docs/design/tool-execution-boundaries.md) |
| **Evidence over claims** | 恢复依据 durable ledger / 回执，而非对话摘要；评测指标强制标注分子、分母、SHA、provenance 与 `NOT_MEASURED` / `NOT_VERIFIED` | [`evaluation/`](evaluation/) · [Memory 定位](docs/reference/memory-engineering-positioning-20261124.md) · [数据来源](DATA_PROVENANCE.md) |

## 项目状态与验证边界速览

| 维度 | 当前状态 | 证据与边界 |
|---|---|---|
| **主线代码与自动化 CI** | 主线代码、契约测试、本地/合成环境与 CI 证据可复查 | 不替代企业环境、真实数据或生产验收；以 [Current State](docs/reference/current-state.md) 和 [Production Readiness](docs/production-readiness.md) 为准 |
| **#107 人审门禁与校准工具** | 已合入 `main`：PR #128（`3b41015`）、PR #129（`21ecb75`）、PR #130（`1cb6fce`） | 提供空白审阅表构建（含 `--hash-source`）、`content_hash` 逐条人审校验与 Judge 校准脚手架；**不改变**以下 `unknown_provenance` / `0/40` / `NOT_MEASURED` 状态 |
| **Agent Eval V4（exposed 回归集）** | 94×3 = 282 trials；原始 Business Oracle **254/282=0.901**；离线重评分 **261/282=0.926**、pass^3 **80/94=0.851** | provider-run SHA `1008bc8`；离线重评分为同一批 MiniMax 轨迹，不是独立成功率或模型能力提升；见 [`V4-FINAL-CLOSEOUT-20261206.md`](docs/evaluation/independent-20261206/V4-FINAL-CLOSEOUT-20261206.md) 与 [`V4-FINAL-ADDENDUM-20261207.md`](docs/evaluation/independent-20261206/V4-FINAL-ADDENDUM-20261207.md) |
| **Agent Eval V2 数据集 provenance** | 当前 301 条 case 为 `unknown_provenance`；人工确认 **0 / 301**，human-confirmed 分母为 **0**，指标为 **`NOT_MEASURED`** | 旧标签仅作历史记录保留，不得称为人工确认或正式准确率；见 [Agent Eval 参考](docs/reference/agent-evaluation.md) |
| **Security-40** | **0/40 人工审核**；26/40（及后续候选计数）只是 Oracle 诊断；6 条安全门禁候选按 `AUTOMATED` 记录 | 0 未授权/重复/禁用副作用是合成环境候选测试结果，不是安全通过率或人审结论 |
| **RAG 649-query 正式指标** | **当前 649-query 正式指标：`NOT_VERIFIED`**（shipped gold 缺少 relevance 标注，`DATASET_DEFECT`） | 不得把诊断百分比当作当前正式指标；reviewed-gold 仅 16 条可测，provenance 为 `UNKNOWN_PROVENANCE`；见 [RAG 评测参考](docs/reference/rag-evaluation.md) |
| **Runtime worker 扩展** | 120 任务 1→4 workers 吞吐 0.3498→1.3176 task/s = **3.77×**；排队 p50 167.484→40.271s = **76% 下降**；E2E 约 2.59s | 真实 PG/Redis/Celery 合成环境测量，不是生产多副本或 autoscaling 验证 |
| **Provider 冷/热缓存延迟** | 冷缓存 Qwen3-8B App TTFT p50 3.88/4.76/4.98s（conc 1/2/4）、p95 ≤5.91s；exact 热缓存 TTFT p50 11.8ms | 2026-12-07 新增对照使用 SiliconFlow `Qwen/Qwen3-8B`，**不得与 MiniMax 结果混算**；MiniMax 于 `2026-12-07T02:24Z` 返回 `402 insufficient_balance_error` |
| **生产与外部验收** | 真实 ERP 写入/对账、企业目录/TLS、坐席 UAT、人工金标、生产容量/SLO 均未验收；Issue **#107**、**#100 OPEN** | 本地/CI/合成环境结果不替代外部验收；`PRODUCTION NOT_VERIFIED` 不变 |

## 快速开始

### 路径 A：30 秒离线演示（无 API Key / 不出网）

要求 Python 3.10–3.12 与 `make`。该路径使用 Mock LLM 和本地 fixture，输出可审计的 `MOCK/OFFLINE` proof card（写入 gitignored 的 `artifacts/demo/`）：

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt -r requirements-dev.txt
make demo-offline
```

示例输出片段（实际 SHA/时间以当次 proof card 为准；验证的是离线工程路径，不是模型质量或生产验收，详见 [offline demo guide](docs/guides/offline-demo.md)）：

```text
✅ 已切换到测试环境 (.env.test)
🎬 一键离线演示（Mock LLM / 无 API Key / 输出可审计证据卡）
...
================ 5 passed, 2 warnings in 3.51s ================

DEMO PROOF CARD
  Scenario        Demo 1 — 正常客服路由（产品咨询 / 四层状态机）
  Mode            MOCK/OFFLINE
  Verdict         PASS
  Git SHA         80fac55013d2fe4116f13f6a7e036ed1bd9706f8
  UTC timestamp   2026-12-27T17:29:20Z
  Test command    python3 -m pytest ... -q -p no:cacheprovider -p offline_egress_guard
  Source anchors  core/graph_builder.py::build_graph; router/query_router.py; collaboration/modes.py
  Test anchors    tests/integration/test_integration.py::TestGraphEndToEnd; TestRoutingLogic
  Environment limitations  Mock LLM + local embedding; NOT a real provider call
```

### 路径 B：标准 Docker Compose 本地栈

要求 Docker Engine / Compose plugin、可拉取依赖的网络及获准的限额 LLM 测试凭证。Compose 启动时会请求配置的 provider，可能产生费用；不要将 `.env`、生成密钥或自签证书提交到仓库。

```bash
# 当前 shell 内生成一次性本地密码；关闭终端后需要重新导出。
export ADMIN_PASSWORD="$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')"
export POSTGRES_PASSWORD="$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')"
export DATABASE_URL="postgresql://csai:${POSTGRES_PASSWORD}@postgres:5432/csai"
export GRAFANA_PASSWORD="$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')"
export JWT_SECRET="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
export SESSION_TOKEN_SECRET="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
export API_KEY="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
export REDIS_PASSWORD="$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')"
read -r -s -p "Authorized LLM provider test key: " OPENAI_API_KEY; printf '\n'; export OPENAI_API_KEY
export NGINX_HTTP_PORT=8080 NGINX_HTTPS_PORT=8443
make tls-local-cert
docker compose -f deploy/compose/docker-compose.yml config
docker compose -f deploy/compose/docker-compose.yml up -d --build
docker compose -f deploy/compose/docker-compose.yml ps
docker compose -f deploy/compose/docker-compose.yml exec -T app \
  curl -fsS http://localhost:8000/api/health
```

应用启动时会自动执行 Alembic 迁移。健康检查返回 JSON，请检查 `status` 及各组件字段——仅靠 HTTP 200 或容器 healthy 探针不能证明 provider 就绪。标准 Compose 默认启动只读合成 ProductDocs MCP 与独立售后 A2A peer，两者均不使用真实客户或 ERP 数据。

**端口语义与停止方式**：`make dev` 和开发 Compose override 将 API 暴露于 `http://localhost:8000`；生产 Compose 仅通过 nginx 发布入口（`NGINX_HTTP_PORT` / `NGINX_HTTPS_PORT` 默认映射到容器 80/443），`app:8000` 与 `prometheus:9090` 仅限 Compose 内网访问。停止服务：`docker compose -f deploy/compose/docker-compose.yml down`。

标准多 worker 部署须共享 PostgreSQL checkpoint、Redis session 和 Redis thread lock（`AGENT_RUN_THREAD_LOCK_BACKEND=redis`，per-thread）。工业 profile 与外部授权要求见 [部署指南](docs/deployment.md) 及 [准入契约](docs/architecture/industrial-runtime-admission.md)。

## 架构概览

```mermaid
flowchart LR
    C[客户]
    W[Web / API]
    C --> W
    H[人工坐席]
    T[持久化工单]
    H <--> T
    A[认证与权限]
    W --> A
    A --> T
    F[Fast path\n同步只读请求]
    R[Durable path\nAgentRun + Celery]
    A --> F
    A --> R
    G[LangGraph\nRouter / Orchestration]
    F --> G
    R --> G
    M[领域 Agent / bounded ReAct]
    G --> M
    TR[ToolRegistry]
    M --> TR
    Q[RAG\nQdrant + BM25]
    M --> Q
    ERP[授权 ERP Adapter]
    TR --> ERP
    MCP[MCP\nread-only synthetic catalog]
    TR --> MCP
    A2A[A2A\nafter-sales peer]
    TR --> A2A
    HITL[HITL approval]
    G --> HITL
    X[Response postprocessor]
    G --> X
    PG[(PostgreSQL\nAgentRun + checkpoint)]
    REDIS[(Redis\nsession / lease / broker)]
    CW[Celery worker + beat]
    O[Evaluation / OTel / Prometheus]
    X --> C
    R --> PG
    R --> REDIS
    R --> CW
    G --> PG
    G --> REDIS
    X --> O
    G --> T
```

图中是当前 `main` 的概念边界：标准 Compose 协议目录为合成数据，不代表企业目录、provider、ERP 或退款资格已验收。运行时恢复依据 durable run / checkpoint / 授权回执；本地账本不保证 ERP 端到端 exactly-once。详见 [Architecture](docs/architecture.md)。

**协议与工单能力**：
- **MCP / A2A**：标准 Compose 默认以合成数据启用只读 ProductDocs MCP 与独立售后 A2A peer；普通 Python runtime 的 fallback 仍关闭，工业 profile 拒绝合成配置。详见 [MCP 产品文档](docs/operations/mcp-product-documents-20261125.md) · [A2A 售后专家](docs/architecture/a2a-after-sales-business-20261125.md) · [Issue #86](https://github.com/Xander-Xai/Customer-Service-AI-Agent/issues/86)。
- **Human handoff**：高风险动作审批与客户转人工是两种不同流程；工单及坐席工作台代码已入主线，真实坐席、通知与 SLA UAT 尚未完成。详见 [工单运维与验收](docs/human-handoff-operations.md)。

## 业务场景与评测

表中输入来自合成 fixture / 测试，不是真实客户对话：

| 场景与输入 | 处理过程 | 输出 / 状态边界 |
|---|---|---|
| 商品咨询：“这款精华液多少钱？” | 单专家路由；离线测试用可控 Mock LLM，验证 cache miss、分类和响应后处理 | 断言响应非空、路由字段存在；模拟答复不可作为商品事实。见 [`test_integration.py`](tests/integration/test_integration.py) |
| 商品支持文档查找 | Compose 合成 ProductDocs 由 MCP stdio server 只读查询，注册至 ToolRegistry | 回执标记 `SYNTHETIC_LOCAL_FIXTURE`；不是批准企业目录。见 [MCP 产品文档](docs/operations/mcp-product-documents-20261125.md) |
| 售后流程查询 | A2A SDK 将枚举化问题/阶段委派给独立规则 peer | 合成结果不授权退款或证明退款资格；`execution_authorized=false`。见 [A2A 售后专家](docs/architecture/a2a-after-sales-business-20261125.md) |
| 高风险动作或需要人工 | 耐久 run → 风险识别 → 审批 interrupt；客户转人工进入独立工单生命周期 | `WAITING_APPROVAL` 不是动作完成；真实 ERP 写入与坐席运营 UAT 未验证。见 [HITL](docs/design/human-in-the-loop.md) · [Handoff](docs/human-handoff-operations.md) |

Agent Eval scripted baseline 衡量执行编排与治理，不衡量真实模型效果；115-case 数据 `human_confirmed_only=0`，整体 `INCONCLUSIVE`。**当前 649-query 正式指标：`NOT_VERIFIED`**（RAG benchmark gold 缺少人工相关性判断）。详见 [当前事实](docs/reference/current-state.md)、[生产准备度](docs/production-readiness.md) 及 [RAG 评测参考](docs/reference/rag-evaluation.md)。

### 常用验证与人审门禁命令

```bash
# 核心质量与契约门禁
make test
make lint
make audit-docs
make public-boundary
make agent-eval
make runtime-e2e       # 需要真实 PostgreSQL + Redis；缺失时失败，不会假装通过
make runtime-chaos     # 真实依赖的 worker crash/recovery 场景

# #107 人审门禁与 Judge 校准工具（PR #128 / #129 / #130；不预填或伪造人审标签）
python3 scripts/build_review_sheet.py --dataset tests/eval/agent_cases_v2.jsonl --out artifacts/review-sheets/formal-301-sheet.csv
python3 scripts/verify_human_review.py --dataset tests/eval/agent_cases_v2.jsonl --review <signed.csv> --verify-dataset-hashes
python3 scripts/calibrate_judge.py --dataset tests/eval/agent_cases_v2.jsonl --human-review <signed.csv> --judge-scores <judge.jsonl> --min-agreement <owner_val> --min-kappa <owner_val>
```

<details>
<summary>历史验证、评测与版本快照（2026-12-02 ~ 2026-12-07）</summary>

> **2026-12-06 V4.0 核心缺陷闭环（已合并 main，squash merge `3195454`）**：修复终态 Run 残留 checkpoint 污染同 Thread、HITL 未明确订单却创建退款审批（051）、跨领域订单+商品任务遗漏订单查询（074）、不可达故障 Fixture（044）、Redis 观测发布阻塞业务、Provider 空终态误判成功；新增正式评测 fail-fast（clean SHA + 冻结 Manifest + `semantic_hash` 审核范围 + 预注册阈值）。94 条独立集由 owner Xander 整批确认（**不是逐条人审，也不是密码学签名**）；其中 23 条经 owner 授权自动裁决修订为 exposed corrected-v2（`1f4cbacd…4f51a`），71 条保留原确认。正式 corrected-v2 94×3（282 trials；provider-run SHA `1008bc8`，聚合修复 `23b3bf8` 离线重评分）：Business Oracle 254/282=0.901、expected-outcome conformance 259/282=0.918、route 267/282=0.947、tool execution 486/486、0 未授权/重复/禁用副作用；首试 84/94、pass@3 92/94、pass^3 75/94。**2026-12-06 评测器精度修复**对同一 282 条已录轨迹离线重评分：Business Oracle **261/282=0.926**、多轮上下文断言 48/48（不是全部多轮业务成功）、pass^3 **80/94=0.851**，原始报告保留；并修复 **ERP 读取超时后仍创建退款审批**（`fault_fixture_004`，真实复跑 0 审批、degraded）。900 任务真实 PG/Redis/Celery 复测 900/900、0 CheckpointEpisodeMismatch、0 重复/未授权副作用。性能与消融见 [`V4-FINAL-CLOSEOUT-20261206.md`](docs/evaluation/independent-20261206/V4-FINAL-CLOSEOUT-20261206.md)。

> **2026-12-07 最终补差与冻结（已合并 main，squash merge `3195454`）**：MiniMax 在 `2026-12-07T02:24Z` 返回 `402 insufficient_balance_error`，新增真实模型对照改用 SiliconFlow `Qwen/Qwen3-8B`，与既有 MiniMax 结果不混算。Security-40 剩余项：`fault_fixture_004` 复跑 0 审批、`hitl_withdrawal_002` 复跑 0 挂起审批（残余仅多轮实体标签过严）；新增确定性响应守卫，6 条候选按 Xander 已授权自动裁决记录（`AUTOMATED`，非人审）。Context/Memory 阈值消融：Context 6,823→397 token（Δ6,426，`reference_id` 可恢复）；Memory 7,892→4,024 与 7,916→3,997（后者 window 答错，负结果保留）。真正冷缓存 App TTFT（exact L1，校验 `done.cached`）conc1/2/4 p50 3.88/4.76/4.98s、p95 ≤5.91s；exact 热缓存 4/4、TTFT p50 11.8ms。120 任务 1→4 worker 吞吐 0.3498→1.3176 task/s = **3.77×**、排队 p50 167.484→40.271s = **76% 下降**。详见 [`V4-FINAL-ADDENDUM-20261207.md`](docs/evaluation/independent-20261206/V4-FINAL-ADDENDUM-20261207.md)。

> **2026-12-05 证据定向治理（B+）**：301 条 V2 case 无法从仓库证据复现人工确认，统一降级为 `unknown_provenance`，**正式 human-confirmed 指标为 `NOT_MEASURED`**；真实 MiniMax 301 条诊断（4 批次）：Oracle 278/301、business_completed 243/301、route 294/301、tool success 416/416、0 未授权/重复副作用（非正式准确率）。入口见 [`docs/evaluation/final-governance-20261205/`](docs/evaluation/final-governance-20261205/)、[`RECHECK-20261206.md`](docs/evaluation/final-governance-20261205/RECHECK-20261206.md) 与 [`HUMAN-REVIEW-PACKAGE-20261206.md`](docs/evaluation/final-governance-20261205/HUMAN-REVIEW-PACKAGE-20261206.md)。

> **历史回归证据（旧数据集/旧语义）**：冻结 50 真实模型 Oracle 49/50（`a18fe3c…`、数据集 `42083d18…`），报告见 [`artifacts/evaluation/agent-eval-v2/frozen-50-20261202/report.json`](artifacts/evaluation/agent-eval-v2/frozen-50-20261202/report.json)；2026-12-03/04 复测与限制见 [RETEST-20261203.md](docs/evaluation/final-20261203/RETEST-20261203.md)、[EVIDENCE-INDEX.md](docs/evaluation/final-20261203/EVIDENCE-INDEX.md)；Gate11 恢复复测见 [`gate11-repeat-20261202.json`](artifacts/runtime/gate11-repeat-20261202.json)；RAG reviewed-gold 小集（`UNKNOWN_PROVENANCE`，16 条可测，MRR@8 BM25 0.5074 / Hybrid+rerank 0.4688 / Hybrid 0.3406 / Vector 0.1875，`publication_eligible=false`）见 [`artifacts/evaluation/rag-reviewed-gold/20261202T105057Z/report.json`](artifacts/evaluation/rag-reviewed-gold/20261202T105057Z/report.json)。

</details>

## 仓库目录地图（四层逻辑架构）

逻辑分层不改变顶层 Python 包路径，以避免破坏导入、Docker 构建、Alembic 迁移与契约测试；完整裁决见 [ADR-010](docs/decisions/010-layered-architecture-and-dsa-bounds.md) 与 [Architecture](docs/architecture.md#0-逻辑模块地图目录地图与核心数据结构边界)。

| 逻辑层/类别 | 职责 | 主要目录 |
|---|---|---|
| **Entrypoint** | 外部入口、协议与身份边界 | `api/`、`web/`、`auth/` |
| **Orchestration** | 路由、LangGraph 图状态、协作模式与领域角色 | `core/`、`router/`、`collaboration/`、`agents/` |
| **Capability** | 检索、LLM、工具、业务适配与媒体能力 | `rag/`、`llm/`、`tools/`、`erp/`、`cache/`、`knowledge/`、`integrations/`、`media/` |
| **Durable Runtime & Governance** | 耐久执行、持久化、审批、观测与治理 | `runtime/`、`db/`、`alembic/`、`alerts/`，以及 `core/` 下 `checkpointer.py`、`session/`、`hitl/`、`concurrency/`、`tool_result_cache.py`、`tool_result_store.py` |
| **Tests & Eval** | 测试、离线/真实 provider 评测与证据脚本 | `tests/`、`evaluation/`、`scripts/`、`artifacts/` |
| **Docs & Historical Archives** | 当前事实入口、设计文档与日期快照 | `docs/`（当前事实、ADR、guide、operations；`reports/`、`archive/`、`audit/` 等为历史归档） |

```text
customer-service-ai-agent/
├── agents/            # 领域角色与受限 ReAct
├── alembic/（8 个版本） # PostgreSQL / SQLite schema 迁移
├── api/ · auth/ · web/ # FastAPI 服务、JWT/Argon2id/RBAC、前端工作台
├── cache/ · erp/ · knowledge/ · llm/ · rag/ · tools/ · integrations/ · media/
├── collaboration/ · core/ · router/   # LangGraph 状态机、路由、HITL、会话与工具上下文
├── db/ · runtime/ · alerts/           # AgentRun 账本、Celery worker、告警
├── deploy/（compose/ · loki/ · nginx/） · monitoring/
├── evaluation/ · scripts/ · tests/ · artifacts/
└── docs/                              # 事实入口、ADR、设计、运维与历史快照
```

## 核心数据结构与效率边界

结构与最坏/摊销复杂度如下；精确 H1 合成基准、前后测量与限制见 [ADR-010](docs/decisions/010-layered-architecture-and-dsa-bounds.md)。这些是本地 Python 3.10 合成环境或进程内实现边界，不是生产 SLA，真实语料、流量与生产性能仍为 `NOT_VERIFIED`。

| 组件 | 数据结构与算法 | 复杂度 / 容量边界 | 证据 / 边界 |
|---|---|---|---|
| `BM25Retriever` | 每 collection 维护 term→doc 倒排表 `_postings`；查询只遍历 posting 候选，`metadata_filter` 在 Top-K 截断前应用，`heapq.nlargest` 保留同分原始顺序；删除增量更新 posting/DF/长度并在线墓碑过半时压缩 | 查询 O(C + M log K)（候选 C 最坏 O(N·Q)）；压缩摊销 O(N_slots + 活跃 term 数)；空间 O(distinct term-doc 数) | 原公开 API、`K1=1.5`、`B=0.75` 不变；PR #119 T02 H1 合成基准 N=5000 搜索 10.731→5.090ms/q、删除 18.53→4.95ms；非生产 SLA |
| `InMemoryToolResultCache` | `OrderedDict` + TTL；`max_entries=1024`（keyword-only）；`get` 命中 `move_to_end`，过期即删；`set` 满容先清过期再按 LRU 淘汰；`max_entries=0` 禁用、负数抛 `ValueError` | 读写平均 O(1)；容量压力 `set` 最坏 O(E)，E≤`max_entries`；进程内缓存，不跨 worker 共享 | PR #119 T03 H1 合成基准：5000 entries / 2118.1 KiB → 1024 entries / 498.6 KiB；非生产内存 SLA |
| `response_cache.py` L1/L2/L3 | L1 Redis MD5（按 intent TTL `SETEX`）；L2 Qdrant 向量检索（严格 `must` 过滤，embedding 不可用时 fail-closed 跳过）；L3 Jaccard 倒排索引（FIFO 上限默认 500，淘汰最旧约 5%） | L1 O(1) 键查找；L2 取决于 Qdrant 索引；L3 候选生成 O(查询 token posting 大小之和)；`get()` 顺序 L1 → L3 → L2 | 低层保留用于开发/评测，生产在线图受发布门禁约束；不宣称语义匹配安全或生产收益 |

## 文档与工程阅读路线

| 时间 | 阅读入口 |
|---|---|
| **5 分钟** | 本页[状态速览](#项目状态与验证边界速览)、[架构图](#架构概览)、[业务场景](#业务场景与评测)、[当前事实](docs/reference/current-state.md) |
| **15 分钟** | `make demo-offline`、[offline demo guide](docs/guides/offline-demo.md)、[配置参考](docs/reference/configuration.md) |
| **30 分钟** | [Architecture](docs/architecture.md) → [`api/`](api/) → [`core/graph_builder.py`](core/graph_builder.py) → [`runtime/`](runtime/) → [`core/session/`](core/session/) → [`tools/tool_registry.py`](tools/tool_registry.py) → [`evaluation/agent_eval/`](evaluation/agent_eval/) |

完整导航：[文档总索引](docs/README.md) · [入门与部署](docs/deployment.md) · [Architecture](docs/architecture.md) · [Runtime](docs/design/agent-runtime.md) · [Memory](docs/reference/memory-engineering-positioning-20261124.md) · [Tool governance](docs/design/tool-execution-boundaries.md) · [Security](docs/design/security.md) · [评测单一导航](docs/evaluation.md#15-单一导航入口--数据归属--当前口径--历史报告) · [Operations](docs/operations/distributed-runtime-runbook.md) · [Limitations](docs/limitations.md) · [Contributing](CONTRIBUTING.md)。

## 限制与数据来源

- 本仓库是独立维护的工程参考实现；不声称企业客户验收、真实生产流量或客户业务结果。
- 示例业务/商品/协议目录使用合成或明确授权可公开数据；数据来源、许可与例外见 [DATA_PROVENANCE.md](DATA_PROVENANCE.md)。
- 实际 ERP 写操作、生产多副本与容量、真实 provider 质量、独立人工金标、坐席通知/SLA 和历史会话 provenance 尚未全部验收；分项状态见 [Production Readiness](docs/production-readiness.md)。
- Run delivery 是 at-least-once；本地 CAS/ledger 不代表外部系统 exactly-once。MCP/A2A 不是安全边界；工业集成须使用批准目录、TLS 信任与凭证。

持续任务以 [GitHub Issues](https://github.com/Xander-Xai/Customer-Service-AI-Agent/issues) 为准；稳定版历史见 [GitHub Releases](https://github.com/Xander-Xai/Customer-Service-AI-Agent/releases)、tag 与 [版本变更历史](docs/reports/releases/changelog.md)。当前最新公开 release 为 `v1.4.1`（见 [v1.4.1 release notes](docs/reports/releases/v1.4.1.md) 与 [GitHub Releases](https://github.com/Xander-Xai/Customer-Service-AI-Agent/releases/tag/v1.4.1)，非生产验收）；Runtime version 与 Release/API version 独立管理。

## License

[Apache 2.0](LICENSE)。
