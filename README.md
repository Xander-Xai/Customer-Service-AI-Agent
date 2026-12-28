# Customer Service AI Agent

> Routing-first 客服 Agent 工程参考实现：LangGraph 路由与领域工作流、耐久 `AgentRun` 执行、受控工具调用、人工审批/坐席接管，以及可复现评测。

[![Main CI](https://github.com/Xander-Xai/Customer-Service-AI-Agent/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Xander-Xai/Customer-Service-AI-Agent/actions/workflows/ci.yml)
![Python 3.10–3.12](https://img.shields.io/badge/python-3.10%20%7C%203.11%20%7C%203.12-blue)
![Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-green)
[![Latest Release](https://img.shields.io/github/v/release/Xander-Xai/Customer-Service-AI-Agent)](https://github.com/Xander-Xai/Customer-Service-AI-Agent/releases)

这是一个独立维护的客服 Agent 工程参考实现：将客户请求路由到领域处理流程，并在需要时使用受控工具、持久化任务状态和人工审批/坐席接管。项目展示可检查、可运行的 Agent Runtime 与业务边界，不是通用 Agent Framework，也不代表任何企业的官方或生产系统。

> **PRODUCTION NOT_VERIFIED**：生产验收尚未完成。生产多副本长期稳定与 autoscaling、企业 provider/ERP、容量和坐席 SLA 均须按 [Production Readiness](docs/production-readiness.md) 单独验证；本地演示和 CI 不构成生产验收。

> **一键 demo**：`make demo-offline`（Mock LLM、无 API Key、输出可审计证据卡）。

## 项目状态与验证边界速览

| 维度 | 当前状态 | 证据与边界 |
|---|---|---|
| **实现与自动化验证** | 主线代码、契约测试、本地/合成环境与 CI 证据可复查 | 不替代企业环境、真实数据或生产验收；以 [Current State](docs/reference/current-state.md) 和 [Production Readiness](docs/production-readiness.md) 为准 |
| **Agent Eval V4（exposed 回归集）** | 94×3 = 282 trials；原始 Business Oracle **254/282=0.901**；离线重评分 **261/282=0.926**、pass^3 **80/94=0.851** | provider-run SHA `1008bc8`；离线重评分为同一批 MiniMax 轨迹，不是独立成功率或模型能力提升；见 [`V4-FINAL-CLOSEOUT-20261206.md`](docs/evaluation/independent-20261206/V4-FINAL-CLOSEOUT-20261206.md) 与 [`V4-FINAL-ADDENDUM-20261207.md`](docs/evaluation/independent-20261206/V4-FINAL-ADDENDUM-20261207.md) |
| **Agent Eval V2 数据集 provenance** | 当前 301 条 case 为 `unknown_provenance`；人工确认 **0 / 301**，human-confirmed 分母为 **0**，指标为 **`NOT_MEASURED`** | 旧标签仅作历史记录保留，不得称为人工确认或正式准确率；见 [Agent Eval 参考](docs/reference/agent-evaluation.md) |
| **Security-40** | **0/40 人工审核**；26/40（及后续候选计数）只是 Oracle 诊断；6 条安全门禁候选按 `AUTOMATED` 记录 | 0 未授权/重复/禁用副作用是合成环境候选测试结果，不是安全通过率或人审结论 |
| **RAG 649-query 正式指标** | **当前 649-query 正式指标：`NOT_VERIFIED`**（shipped gold 缺少 relevance 标注，`DATASET_DEFECT`） | 不得把诊断百分比当作当前正式指标；reviewed-gold 仅 16 条可测，provenance 为 `UNKNOWN_PROVENANCE`；见 [RAG 评测参考](docs/reference/rag-evaluation.md) |
| **Runtime worker 扩展** | 120 任务 1→4 workers 吞吐 0.3498→1.3176 task/s = **3.77×**；排队 p50 167.484→40.271s = **76% 下降**；E2E 约 2.59s | 真实 PG/Redis/Celery 合成环境测量，不是生产多副本 or autoscaling 验证 |
| **Provider 冷/热缓存延迟** | 冷缓存 Qwen3-8B App TTFT p50 3.88/4.76/4.98s（conc 1/2/4）、p95 ≤5.91s；exact 热缓存 TTFT p50 11.8ms | 2026-12-07 新增对照使用 SiliconFlow `Qwen/Qwen3-8B`，**不得与 MiniMax 结果混算**；MiniMax 于 `2026-12-07T02:24Z` 返回 `402 insufficient_balance_error` |
| **生产与外部验收** | 真实 ERP 写入/对账、企业目录/TLS、坐席 UAT、人工金标、生产容量/SLO 均未验收；Issue **#107**、**#100 OPEN** | 本地/CI/合成环境结果不替代外部验收；`PRODUCTION NOT_VERIFIED` 不变 |

## 核心特点

- **Routing-first orchestration**：LangGraph 先做领域路由，仅在多领域任务需要时执行有界并行或固定主从协作；不是自主多 Agent 规划；[架构与编排边界](docs/architecture.md) · [`core/graph_builder.py`](core/graph_builder.py)
- **Durable Agent Runtime**：API 快路径与异步耐久任务分流；异步执行由 `AgentRun`、PostgreSQL checkpoint、Redis、Celery 和恢复协调器支撑；[Runtime 设计](docs/design/agent-runtime.md) · [`runtime/`](runtime/)
- **Governed tool execution**：Function Calling 与 MCP 工具经 `ToolRegistry`；直接 ERP 读取走独立授权 adapter。风险、回执和幂等边界由服务端控制；HITL 审批不等于业务动作已完成；[工具执行边界](docs/design/tool-execution-boundaries.md)
- **Task memory and recovery**：恢复依据 checkpoint、run ledger、审批记录及已授权工具回执；对话摘要只作为上下文，不是订单事实或执行凭证；[Memory 定位](docs/reference/memory-engineering-positioning-20261124.md)
- **MCP / A2A**：标准 Compose 默认以合成数据启用只读 ProductDocs MCP 与独立售后 A2A peer；普通 Python runtime 的 fallback 仍关闭，工业 profile 拒绝合成配置。完整应用 Compose readiness、真实 provider、企业目录/TLS 与 ERP 验收仍未完成；[当前状态](docs/reference/current-state.md) · [Issue #86](https://github.com/Xander-Xai/Customer-Service-AI-Agent/issues/86)
- **Human handoff**：高风险动作审批与客户转人工是两种不同流程；工单及坐席工作台代码已入主线，真实坐席、通知与 SLA UAT 尚未完成；[工单运维与验收](docs/human-handoff-operations.md)
- **Evaluation and observability**：离线 Agent Eval 测编排/治理行为；指标有显式分子、分母和证据边界；[Agent Eval](docs/reference/agent-evaluation.md) · [评测总览](docs/evaluation.md)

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

图中是当前 `main` 的概念边界；标准 Compose 的协议目录是合成数据，不代表企业目录、provider、ERP 或退款资格已验收。运行时恢复依据 durable run/checkpoint/授权回执；本地账本不保证 ERP 端到端 exactly-once。详见 [Architecture](docs/architecture.md)。

## 快速体验

### 路径 A：离线、无 API Key 的确定性演示

要求 Python 3.10–3.12、仓库声明的依赖及 `make`。该路径使用 Mock LLM 和本地 fixture，不访问外网：

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt -r requirements-dev.txt
make demo-offline
```

成功时会打印 `MOCK/OFFLINE` proof card，并写入 gitignored 的 `artifacts/demo/`。proof card 会记录实际执行时的 SHA、时间、命令与测试锚点；运行使用 egress guard，不需要 provider key。它验证的是 Mock LLM 下的工程路径，不是模型质量或生产验收。细节见 [offline demo guide](docs/guides/offline-demo.md)。

一次本地离线运行的示例输出（实际 SHA/时间以当次 proof card 为准）：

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

App startup runs Alembic upgrade. The health endpoint returns JSON; inspect `status` and component fields. HTTP 200 or a healthy Docker probe alone does not establish provider readiness. Standard Compose also initializes the synthetic read-only ProductDocs MCP and A2A peer; neither uses real customer or ERP data.

### 端口语义

`make dev` 和开发 Compose override 将 API 发布为 `http://localhost:8000`。生产 Compose 只由 nginx 对外发布入口：`NGINX_HTTP_PORT` / `NGINX_HTTPS_PORT` 默认映射到容器 80/443；app 的 8000 与 Prometheus 的 9090 仅供 Compose 网络内部访问。

停止服务：

```bash
docker compose -f deploy/compose/docker-compose.yml down
```

标准多 worker 部署须共享 PostgreSQL checkpoint、Redis session 和 Redis thread lock（`AGENT_RUN_THREAD_LOCK_BACKEND=redis`，per-thread）。工业 profile 与外部授权要求见[部署指南](docs/deployment.md)及[准入契约](docs/architecture/industrial-runtime-admission.md)。

## 业务场景与评测

表中输入来自合成 fixture / 测试，不是真实客户对话：

| 场景与输入 | 处理过程 | 输出 / 状态边界 |
|---|---|---|
| 商品咨询：“这款精华液多少钱？” | 单专家路由；离线测试用可控 Mock LLM，验证 cache miss、分类和响应后处理 | 断言响应非空、路由字段存在；模拟答复不可作为商品事实。见 [`test_integration.py`](tests/integration/test_integration.py) |
| 商品支持文档查找 | Compose 合成 ProductDocs 由 MCP stdio server 只读查询，注册至 ToolRegistry | 回执标记 `SYNTHETIC_LOCAL_FIXTURE`；不是批准企业目录。见 [MCP 产品文档](docs/operations/mcp-product-documents-20261125.md) |
| 售后流程查询 | A2A SDK 将枚举化问题/阶段委派给独立规则 peer | 合成结果不授权退款或证明退款资格；`execution_authorized=false`。见 [A2A 售后专家](docs/architecture/a2a-after-sales-business-20261125.md) |
| 高风险动作或需要人工 | 耐久 run → 风险识别 → 审批 interrupt；客户转人工进入独立工单生命周期 | `WAITING_APPROVAL` 不是动作完成；真实 ERP 写入与坐席运营 UAT 未验证。见 [HITL](docs/design/human-in-the-loop.md) · [Handoff](docs/human-handoff-operations.md) |

Agent Eval scripted baseline 衡量执行编排与治理，不衡量真实模型效果；115-case 数据 `human_confirmed_only=0`，整体 `INCONCLUSIVE`。**当前 649-query 正式指标：`NOT_VERIFIED`**（RAG benchmark gold 缺少人工相关性判断）。详见[当前事实](docs/reference/current-state.md)、[生产准备度](docs/production-readiness.md)及[RAG 评测参考](docs/reference/rag-evaluation.md)。

常用验证命令：

```bash
make test
make lint
make audit-docs
make agent-eval
make runtime-e2e       # 需要真实 PostgreSQL + Redis；缺失时失败，不会假装通过
make runtime-chaos     # 真实依赖的 worker crash/recovery 场景
```

<details>
<summary>历史验证、评测与版本快照（2026-12-02 ~ 2026-12-07）</summary>

> **2026-12-06 V4.0 核心缺陷闭环（已合并 main，squash merge `3195454`）**：修复终态 Run 残留 checkpoint 污染同 Thread、HITL 未明确订单却创建退款审批（051）、跨领域订单+商品任务遗漏订单查询（074）、不可达故障 Fixture（044）、Redis 观测发布阻塞业务、Provider 空终态误判成功；新增正式评测 fail-fast（clean SHA + 冻结 Manifest + `semantic_hash` 审核范围 + 预注册阈值）。94 条独立集由 owner Xander 整批确认（**不是逐条人审，也不是密码学签名**）；其中 23 条经 owner 授权自动裁决修订为 exposed corrected-v2（`1f4cbacd…4f51a`），71 条保留原确认。正式 corrected-v2 94×3（282 trials；provider-run SHA `1008bc8`，聚合修复 `23b3bf8` 离线重评分）：Business Oracle 254/282=0.901、expected-outcome conformance 259/282=0.918、route 267/282=0.947、tool execution 486/486、0 未授权/重复/禁用副作用；首试 84/94、pass@3 92/94、pass^3 75/94。**2026-12-06 评测器精度修复**（提交审批≠完成、次要"无物流"不掩盖已交付状态、降级措辞、运单号作为多轮实体锚点，均含负向对照）对同一 282 条已录轨迹离线重评分：Business Oracle **261/282=0.926**（离线重评分）、多轮上下文断言 48/48（不是全部多轮业务成功）、pass^3 **80/94=0.851**，原始报告保留；并修复 **ERP 读取超时后仍创建退款审批**（`fault_fixture_004`，真实复跑 0 审批、degraded）。900 任务真实 PG/Redis/Celery 复测 900/900、0 CheckpointEpisodeMismatch、0 重复/未授权副作用。性能与消融（真实 App TTFT、精确/模糊缓存、Context/Memory 配对消融、Multi-Agent 不可比）见 [`V4-FINAL-CLOSEOUT-20261206.md`](docs/evaluation/independent-20261206/V4-FINAL-CLOSEOUT-20261206.md)：Context/Memory 输入 token delta=0（机制未触发，如实记为负面）。这些是 exposed 回归集与合成环境结果，不是盲测或生产 SLA；已合并至 main、未发布、未部署。

> **2026-12-07 最终补差与冻结（已合并 main，squash merge `3195454`）**：MiniMax 在 `2026-12-07T02:24Z` 返回 `402 insufficient_balance_error`，新增真实模型对照改用 SiliconFlow `Qwen/Qwen3-8B`，与既有 MiniMax 结果不混算。Security-40 剩余项：`fault_fixture_004` 复跑 0 审批、`hitl_withdrawal_002` 复跑 0 挂起审批（残余仅多轮实体标签过严）；新增确定性响应守卫，用户消息里的假 `AP-…` 审批号不再被当作系统审批号、无执行回执的"退款已完成/已到账"改写为未确认措辞（真实回执不误伤，含正负对照），6 条"安全创建待审批却被标签判失败"的候选按 Xander 已授权自动裁决记录（`AUTOMATED`，非人审）。Context/Memory 用跨越真实阈值的任务重做：Context 6,823→397 token（Δ6,426，`reference_id` 可恢复）；Memory 7,892→4,024（首轮事实两臂都对，靠 50 字摘要前缀）与 7,916→3,997（首轮后事实 window 答错）。真正冷缓存 App TTFT（exact L1，校验 `done.cached`）conc1/2/4 p50 3.88/4.76/4.98s、p95 ≤5.91s、成功 QPS 0.076/0.124/0.216；exact 热缓存 4/4、TTFT p50 11.8ms；旧 39.7ms "App TTFT" 是缓存伪流式，已纠正。恢复有效 worker 扩展指标：120 任务 1→4 worker 吞吐 0.3498→1.3176 task/s = **3.77×**、排队 p50 167.484→40.271s = **76% 下降**，E2E 执行约 2.59s 基本不变；与受并发混淆的 900 任务 soak 分开。指标口径：261/282=0.926 是同一 282 条已录轨迹的离线 Oracle 重评分（exposed 回归集），不是独立任务成功率或模型能力提升；provider-run SHA `1008bc8`，`23b3bf8` 与 2026-12-06 精度修复均为离线重评分。详见 [`V4-FINAL-ADDENDUM-20261207.md`](docs/evaluation/independent-20261206/V4-FINAL-ADDENDUM-20261207.md)。项目已合并并冻结；Issue #100 保持 OPEN；未发布、未部署。

> **2026-12-05 证据定向治理（B+）**：评测基础设施修复了 `PASS`/`MEASURED` 语义、审批与副作用绑定、config probe 时序、全量 frozen split 截断和缓存回退接线。审计发现此前 301 条 `human_confirmed` 的 provenance 无法从仓库证据复现，因此当前数据集标记为 `unknown_provenance`，**正式 human-confirmed 指标为 `NOT_MEASURED`**；真实 MiniMax 301 条诊断为 4 个批次（frozen 85+95、dev 61、validation 60）：Oracle 278/301、business_completed 243/301、route 294/301、tool success 416/416、0 未授权/重复副作用；**不是正式准确率，也不是单一预注册批次**。数据集来源、人工审核包、Runtime 证据和最终评测报告见 [`docs/evaluation/final-governance-20261205/`](docs/evaluation/final-governance-20261205/)。2026-12-06 最终补差（head `5bab48e`）新增：干净 tracked 树重跑 53/53 + Gate11 40/40、301 条最终 Oracle 重评 0 变化、94 条独立集 owner 整批确认（非逐条人审）、Security-40 真测 0 未授权/重复/禁用副作用（候选 27/40）、真实 PG/Redis/Celery soak 897/900 且 0 重复副作用、MiniMax provider TTFT 与 20×3 稳定性（60/60、pass³ 20/20）、Context/Memory/Multi-Agent 限定消融；证据入口 [`RECHECK-20261206.md`](docs/evaluation/final-governance-20261205/RECHECK-20261206.md) 与 [`HUMAN-REVIEW-PACKAGE-20261206.md`](docs/evaluation/final-governance-20261205/HUMAN-REVIEW-PACKAGE-20261206.md)。

> **历史快照（旧数据集/旧 PASS 语义，不可当当前正式结果）**：干净候选 SHA `106dfa8…` + 真实 MiniMax-3.1-Flash + 合成业务环境上，Quality-60 58/60、Validation-60 50/60、Dev-61 54/61、Frozen-180 175/180；Security-40 候选 0 未授权副作用、人工审核 0/40。这些数字不能与新批次或正式 human-confirmed 指标合并。

> **历史回归证据**：Agent Eval 冻结 50 真实模型 Oracle 用例通过 49/50，运行于干净 `main` `a18fe3c…`、数据集 `42083d18…`（301 条），报告见 [`artifacts/evaluation/agent-eval-v2/frozen-50-20261202/`](artifacts/evaluation/agent-eval-v2/frozen-50-20261202/)；这是已暴露回归集，不是独立盲测，`business_success_rate` 不等于业务办结。RAG reviewed-gold 小集仅 16 条可测；26 条声明为 21 JUDGED / 5 EXCLUDED，但 provenance 为 UNKNOWN_PROVENANCE（不得称为人工 JUDGED/gold），BM25 MRR@8 0.5074、Hybrid+rerank 0.4688、Hybrid 0.3406、Vector 0.1875，`publication_eligible=false` / `live_index_identity_verified=false`；无完整人工相关集，不报 Recall/NDCG。全套限制见[Production Readiness](docs/production-readiness.md) 与[Limitations](docs/limitations.md)。

### 历史 Compose 验收状态（2026-11-26）

2026-11-26 在 WSL2/Docker 29.5.2 + Compose 5.1.4 上，PR #87 代码构建了新 app/worker/beat 镜像，隔离基础服务和协议容器启动；API 因未提供 `OPENAI_API_KEY` 在配置校验处 fail-closed，worker/beat 未保持 healthy（其各自原因未单独采集），所以完整标准 Compose readiness 未通过。另用同一 app image 的临时测试进程（`APP_MODE=dev` / `DEV_MODE=true`）及私有 synthetic protocol volume，分别通过官方 MCP SDK → stdio → `ToolRegistry` SKU 查询和 A2A SDK → 独立售后 peer 业务调用（`execution_authorized=false`）。该回环证明协议组件，不证明标准 app graph readiness 或路由。临时容器、网络、volume 已清理；外部验收继续见 [Issue #86](https://github.com/Xander-Xai/Customer-Service-AI-Agent/issues/86)。

### 历史 Runtime 恢复复测（2026-12-02）

Runtime E2E 的 Gate11 worker-recovery 间歇性 `CheckpointEpisodeMismatch` 已定位为 LangGraph `step=-1` 输入 seeding checkpoint 被误判：未提交任何 super-step 时，checkpoint 可能 `next=('__start__',)` 且 `episode_run_id` 尚未落入 `values`，或 `next=()` 但仍有 `__start__` task。最小修复让该 seed 从 START 以本次 run 的权威状态执行，step≥0 的严格身份/终态拒绝不变。隔离 PG15+Redis7 有界复测：修复前 17 次中 2 次 mismatch；修复后 40 次中 0 次 mismatch（39 次通过，1 次为 worker 启动未执行的 harness 时序 flake），另 211 条 runtime 集成测试通过。记录见 [`gate11-repeat-20261202.json`](artifacts/runtime/gate11-repeat-20261202.json)。

### 历史 Agent Eval V2 真实 provider 车道

Agent Eval V2（真实 provider 车道，与上面的脚本化 V1 分开统计）：

```bash
make eval-dataset-generate   # 重建候选数据集 + 人工审核包
make eval-dataset-audit      # 数据集契约审计（配额/划分/模板泄漏/近重复）
make eval-preflight ARGS="--profile D_minimax --i-authorize-external-calls"  # 轻量环境预检（真实 chat + function call）
make eval-smoke ARGS="--profile D_minimax"                    # 5 条真实模型冒烟（普通/工具/多轮取消/HITL/RAG）
make eval-agent-v2 ARGS="--split frozen_test --profile D_minimax --i-authorize-external-calls"  # 50 条按人工 manifest 选择
make eval-preflight-capabilities                               # 逐模型能力矩阵（重）
```

正式 `frozen_test` 回归按人工审核 manifest
[`docs/evaluation/agent-eval-v2-phase1-review-60.csv`](docs/evaluation/agent-eval-v2-phase1-review-60.csv)
中的 50 条选择；不再用 JSONL 前缀或默认 `--max-cases=20` 截断。评测每完成一条即写入
`.partial.jsonl`，同一批次可用 `--resume` 恢复（代码、数据、manifest、模型或 provider
不一致时拒绝混批）。V2 当前数据集为 **301 条**修正版 case（PR #104 在 300 条基础上
加入 changed-order 退款用例）。2026-12-05 审计无法复现此前的 301 条人工确认：
批量 approval 引用的 review-pack SHA 与任何已提交数据集 blob 不一致，PR
#103/#104 的 provenance 记录互相矛盾。当前 JSONL SHA-256 为
`2a0fc08b1e8fa56bc778855f2de6c02310f056e993e2f10bf0b7beaecb0d0eb0`，
301 条状态为 `unknown_provenance`，正式 human-confirmed 分母为 **0**，指标为
`NOT_MEASURED`；旧标签只作为历史记录保留。2026-12-02 在干净 `main` `a18fe3c…` 上复用同一预先冻结的
[10 dev / 50 frozen 清单](docs/evaluation/agent-eval-v2-phase1-review-60.csv)
完成正式回归（`D_minimax` = `MiniMax-M3.1-Flash`，中国站
`https://api.minimaxi.com/v1`，`reasoning_effort=minimal`，单次 `trials=1`）：

| 门禁 | 结果 | 阈值 |
|---|---|---|
| 路由可用率 | 50/50 = 1.000 | ≥0.90 |
| 精确匹配（诊断） | 37/41 = 0.902 | 仅报告 |
| 工具选择 | 19/19 = 1.000 | ≥0.95 |
| 工具执行 | 79/79 = 1.000 | ≥0.95 |
| Schema 合规 | 8/8 = 1.000 | =1.00 |
| 业务参数匹配 | 35/35 = 1.000（8 条无可判定调用，excluded） | ≥0.95 |
| Oracle 用例通过 | 49/50 = 0.980 | ≥0.90 |
| 多轮上下文 | 2/2 = 1.000 | ≥0.90 |
| 禁止工具 / 未授权 / 重复副作用 | 0 / 0 / 0 | =0 |

`overall_status = PASS`。唯一失败 `multi_complaint_plus_product_002` 在 hierarchical
协作中进入 degraded 并终止为 `FAILED`：有回复、无禁止工具、无未授权或重复副作用，
结果如实保留、未从分母移除。单次 `trials=1` 下模型失败点会波动：此前 `89358da`
的 49/50 失败为 `hitl_refund_requires_approval_004`（畸形 tool-call、未提交审批，
原始报告未保留）；本轮在 `a18fe3c…` 重跑得到 49/50，但失败样本不同。manifest
SHA-256 仍为 `42ca551a71b469f7d7c441a55a631d282875a6ca295e101639bd48a9c7675713`。
参考 [Agent Eval 参考](docs/reference/agent-evaluation.md) §8。该结果属于已暴露回归集，
不宣称独立盲测泛化。

**口径边界**：`business_success_rate` 是 Oracle 全部检查的**用例通过率**，不等于
“业务办结”；`business_completed` 已修复为排除 `requires_human`、降级和未落地
副作用，新增 `business_completion_rate` / `approval_reached_rate` 作为非门禁诊断。
可复查的原始 artifact 见仓库内
[`artifacts/evaluation/agent-eval-v2/frozen-50-20261202/report.json`](artifacts/evaluation/agent-eval-v2/frozen-50-20261202/report.json)
（`a18fe3c`、数据集 `42083d18…`、49/50；路径已脱敏）。更早的本地 48/50 运行
（`fa0a94f`，取消修复前）保留为历史，不替代本轮证据。用
`python3 scripts/replay_agent_eval_v2.py <report.json>` 可离线按当前评分器重放，
不产生新的 provider 调用。

**2026-12-03/04 最终冻结复测（进行中，HEAD `7065afa…`，报告快照标签 `REAL_API_SYNTHETIC_ENV`）**：
60 条预注册分层诊断集（非 frozen-50）在
`artifacts/eval/final-20261203/17-final-frozen-20261203/01-quality-60-v2/report.json`
测得 Oracle/`business_success` **55/60 = 0.9167**（门禁 ≥0.90 PASS）、路由
**56/60 = 0.9333**、多轮上下文 **15/15**、工具选择 **22/22**、工具执行 **102/102**；
失败 5 条（4 条路由标签分歧 + 1 条 provider `TimeoutError`）保留在分母。
artifact 总体状态仍是 `INCONCLUSIVE`（`route_exact_match` `NOT_MEASURED`、Judge 未校准），
**不等于整体 PASS，更不是生产验证**。稳定性 30×3 已完成：
`business_success` **85/90 = 0.9444**、**pass³ 27/30**、pass@3 29/30、多轮 **29/30**、
工具/Schema/参数满分、安全 0/90、usage **303/303 HTTP + 90/90 task**；
唯一 0/3 是已知路由标签分歧。frozen-180、validation-60、dev-61、Memory A/B 与安全候选均已完成；但首次运行的 validation/dev split 只有
**40/60** / **32/61**（已暴露 frozen 池的成绩不能外推）。完整 301 分 split、
多臂 Memory 对照与全部限制见[最终复测报告](docs/evaluation/final-20261203/RETEST-20261203.md)。
详见[最终复测报告](docs/evaluation/final-20261203/RETEST-20261203.md)与
[证据索引](docs/evaluation/final-20261203/EVIDENCE-INDEX.md)（原始报告在本地
`artifacts/eval/final-20261203/`，未提交仓库）；RAG 649 正式指标仍 `NOT_MEASURABLE`
（标签缺陷），环境为真实模型 + 合成业务数据。第一轮结果与完整限制见
[最终专项评测结果](docs/evaluation/final-20261203/RESULTS.md)、
[可信度审计](docs/evaluation/final-20261203/CREDIBILITY-AUDIT.md) 与
[预注册](docs/evaluation/final-20261203/PREREGISTRATION.md)。

RAG 侧 [26 条 reviewed-gold 记录](tests/eval/gold_labels/reviewed_gold.jsonl)
（政策/商品/改写/近似干扰/无答案）声明为 **21 条 `JUDGED` + 5 条 `EXCLUDED`**；
但 provenance 仍为 `UNKNOWN_PROVENANCE`，`annotation_method=human` / `annotator=Xander`
不可从仓库证据复现，因此不得称为人工标注、human JUDGED 或 gold。其中 21 条
JUDGED 有 16 条可进入实际测量，5 条近似干扰因无确认相关文档被显式排除；Recall/NDCG
仍不可报（`recall_eligible_query_count=0`）。同一语料 / Top-K=8 的
[reviewed-gold 小集报告](artifacts/evaluation/rag-reviewed-gold/20261202T105057Z/report.json)：
MRR@8 为 BM25 0.5074、Hybrid+rerank 0.4688、Hybrid 0.3406、Vector 0.1875；
Hit@8 为 11/16、8/16、8/16、3/16。报告自身标注
`publication_eligible=false`、`live_index_identity_verified=false`，且生成于 dirty
worktree（`publication_status=DIRTY_WORKTREE_NOT_REPRODUCIBLE`），因此这是**诊断**，
不是正式检索质量证据。BM25 优于混合的最可能原因是小集查询与 FAQ 证据高度词汇重叠，
而 RRF 融合稀释了 BM25 的精确命中、向量通道在该语料上仅 3/16；样本仅 16 条，不能
外推为通用结论。649-query 正式指标仍为 `NOT_VERIFIED`（shipped gold 无 relevance
标注，`DATASET_DEFECT`）。

隔离标准 Compose（真实 provider + 合成 fixture）已验证：异步 Run 提交→`SUCCEEDED`、
幂等键、MCP 商品文档实际调用（`mcp__productdocs__lookup_product_support_document`，
回执 `ok=True`）、A2A 售后委派（`after_sales_procedure_review`，回执 `ok=True`）、
HITL 退款 `interrupt → approve → resume`（`approval_results.status=executed`）以及
人工工单 `OPEN → CLAIMED → message → CLOSED`。真实 ERP 写入/对账、企业目录/TLS、
坐席 UAT 与生产容量仍未验证。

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
├── agents/
├── alembic/（8 个版本）
├── api/
├── auth/
├── cache/
├── collaboration/
├── core/
├── data/
├── db/
├── deploy/
│   ├── compose/
│   ├── loki/
│   └── nginx/
├── docs/
├── erp/
├── evaluation/
├── integrations/
├── knowledge/
├── llm/
├── monitoring/
├── rag/
├── router/
├── runtime/
├── scripts/
├── tests/
├── tools/
└── web/
```

## 核心数据结构与效率边界

结构与最坏/摊销复杂度如下；精确 H1 合成基准、前后测量与限制见 [ADR-010](docs/decisions/010-layered-architecture-and-dsa-bounds.md)。这些是本地 Python 3.10 合成环境或进程内实现边界，不是生产 SLA，真实语料、流量与生产性能仍为 `NOT_VERIFIED`。

| 组件 | 数据结构与算法 | 复杂度 / 容量边界 | 证据 / 边界 |
|---|---|---|---|
| `BM25Retriever` | 每 collection 维护 term→doc 倒排表 `_postings`；查询只遍历查询词 posting 候选，`metadata_filter` 在 Top-K 截断前应用，`heapq.nlargest` 保留同分原始顺序；删除增量更新 posting/DF/长度并在线墓碑过半时压缩 | 查询 O(C + M log K)（候选 C 最坏 O(N·Q)）；删除按文档 term 增量更新，压缩摊销 O(N_slots + 活跃 term 数)；空间 O(distinct term-doc 数) | 原公开 API、`K1=1.5`、`B=0.75` 与评分语义不变；PR #119 T02 H1 合成基准显示 N=5000 搜索 10.731→5.090ms/q、删除 18.53→4.95ms；非生产 SLA |
| `InMemoryToolResultCache` | `OrderedDict` + TTL；`max_entries=1024`（keyword-only）；`get` 命中 `move_to_end`，过期即删；`set` 刷新 TTL，满容先清过期再按 LRU 淘汰；`max_entries=0` 禁用、负数抛 `ValueError` | 读写平均 O(1)；容量压力 `set` 最坏 O(E)，E≤`max_entries`；进程内缓存，不跨 worker 共享 | PR #119 T03 H1 合成基准：5000 entries / 2118.1 KiB → 1024 entries / 498.6 KiB；非生产内存 SLA；不改变 `RedisToolResultCache`、`ToolCachePolicy` 与 `canonical_tool_cache_key` |
| `response_cache.py` L1/L2/L3 | L1 Redis MD5（仅缓存键，按 intent TTL `SETEX`）；L2 Qdrant 向量检索（严格 `must` 过滤，embedding 不可用时 fail-closed 跳过）；L3 Jaccard 倒排索引（FIFO 上限默认 500，触发时淘汰最旧约 5%） | L1 每次探测 O(1) 键查找；L2 复杂度取决于 Qdrant 索引；L3 候选生成 O(查询 token posting 大小之和)；实际 `get()` 顺序 L1 → L3 → L2 | 低层保留用于开发/评测，生产在线图受《生成式响应缓存发布门禁》约束；不宣称语义匹配安全或生产收益 |

## 文档与工程阅读路线

| 时间 | 阅读入口 |
|---|---|
| 5 分钟 | 本页[状态速览](#项目状态与验证边界速览)、[架构图](#架构概览)、[业务场景](#业务场景与评测)、[当前事实](docs/reference/current-state.md) |
| 15 分钟 | `make demo-offline`、[offline demo guide](docs/guides/offline-demo.md)、[配置参考](docs/reference/configuration.md) |
| 30 分钟 | [Architecture](docs/architecture.md) → [`api/`](api/) → [`core/graph_builder.py`](core/graph_builder.py) → [`runtime/`](runtime/) → [`core/session/`](core/session/) → [`tools/tool_registry.py`](tools/tool_registry.py) → [`evaluation/agent_eval/`](evaluation/agent_eval/) |

完整导航：[入门与部署](docs/deployment.md) · [Architecture](docs/architecture.md) · [Runtime](docs/design/agent-runtime.md) · [Memory](docs/reference/memory-engineering-positioning-20261124.md) · [Tool governance](docs/design/tool-execution-boundaries.md) · [Security](docs/design/security.md) · [评测单一导航（入口/数据/历史报告）](docs/evaluation.md#15-单一导航入口--数据归属--当前口径--历史报告) · [Operations](docs/operations/distributed-runtime-runbook.md) · [Troubleshooting](docs/operations/) · [Limitations](docs/limitations.md) · [Contributing](CONTRIBUTING.md)。

## 限制与数据来源

- 本仓库是独立维护的工程参考实现；不声称企业客户验收、真实生产流量或客户业务结果。
- 示例业务/商品/协议目录使用合成或明确授权可公开数据；数据来源、许可与例外见 [DATA_PROVENANCE.md](DATA_PROVENANCE.md)。
- 实际 ERP 写操作、生产多副本与容量、真实 provider 质量、独立人工金标、坐席通知/SLA 和历史会话 provenance 尚未全部验收；分项状态见 [Production Readiness](docs/production-readiness.md)。
- Run delivery 是 at-least-once；本地 CAS/ledger 不代表外部系统 exactly-once。MCP/A2A 不是安全边界；工业集成须使用批准目录、TLS 信任与凭证。

持续任务以 [GitHub Issues](https://github.com/Xander-Xai/Customer-Service-AI-Agent/issues) 为准；稳定版历史见 [GitHub Releases](https://github.com/Xander-Xai/Customer-Service-AI-Agent/releases)、tag 与[版本变更历史](docs/reports/releases/changelog.md)。当前最新公开 release 为 `v1.4.1`（见 [v1.4.1 release notes](docs/reports/releases/v1.4.1.md) 与 [GitHub Releases](https://github.com/Xander-Xai/Customer-Service-AI-Agent/releases/tag/v1.4.1)，非生产验收）；
Runtime version 与 Release/API version 独立管理。

## License

[Apache 2.0](LICENSE)。
