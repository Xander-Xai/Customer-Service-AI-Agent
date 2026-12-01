# 阶段 1：最小阻断修复与评测集抽样（执行记录）

> **HISTORICAL PLAN SNAPSHOT (2026-11-29)**
> 这是带日期的执行记录，记录作者当时的工作单，**不是当前架构权威**。

> 执行日期：2026-11-29—30
> 工作副本：`/home/dev/projects/csa-agent-eval-v2`（分支 `feat/agent-eval-v2-acceptance`）
> 基线提交：`05569a4`（工作副本中存在未提交的 V2 SQL ledger oracle / tool metrics 改动）
> 状态：执行中（本文档为唯一的进度记录，勾选项反映真实完成状态）

## 0. 范围与硬约束

本阶段只做三件白名单修复 + 一次评测集抽样，不做全仓架构巡检、不做目录重构、不新增抽象层、不做"坏味道"清理。

| 约束 | 落地方式 |
| --- | --- |
| 不新增覆盖率型单元测试 | 每个白名单缺陷最多 1 个针对性回归测试 |
| 不跑全量 pytest / 649 条 RAG 评测 | 只跑受影响模块的定向测试 |
| 不重新生成 Agent Eval 候选数据 | 直接复用 `tests/eval/agent_cases_v2.jsonl`（300 条已人工确认） |
| shell 命令超时 ≤180s | 每条命令显式 `timeout 180` |
| 同一错误连续失败 2 次即停 | 记录为阻塞项，不继续重试 |
| 不得自行标记 `human_confirmed=true` | 抽样只做筛选与清单，勾选状态留给人工 |

## 1. 起点事实（已核实）

- 路由现状：`router/query_router.py` 的 `INTENT_AGENT_MAP` 共 14 个键，`order_status`/`return_policy`/`billing`/`order_query` → `billing_agent`，**没有任何键指向 `aftersales_agent`**；`core/container.py:943` 已实例化 `aftersales_agent`，因此该 Agent 在实时执行图中不可达。
- 重映射风险实测（对冻结的 300 条 V2 用例、1113 个 route-combo）：只改 `order_status` 破坏 188 个；`order_status`+`return_policy` 破坏 238 个；整组改到 `aftersales_agent` 破坏 0 个但会让 `billing_agent` 失去入口。
- 结论：**不改动任何既有映射**，改为新增一个仅由规则触发的意图 `after_sales_service → aftersales_agent`，并用「在 300 条用例中命中数为 0」的词表（`保修`/`寄修`/`以旧换新`/`上门取件` 等）避免改变既有判定；`售后流程` 在 5 条 `protocol_a2a_after_sales` 用例中出现，排除不用。
- 评测契约耦合：`evaluation/agent_eval/v2_cases.py` 的 `VALID_ROUTES` 是显式字面量；`VALID_AGENT_KEYS` 当前显式排除 `aftersales_agent`（注释说明其"被实例化但不可达"）；`evaluation/agent_eval/v2_oracle.py` 的 `route_matches_expectation` 用 `INTENT_AGENT_MAP.get(case.expected_route)` 反查 Agent。路由一旦变化，这三处必须同步。
- HITL 现状：`tools/hitl_staging_tools.py:122` 的 `register_hitl_staging_tools` 只被评测 harness 与测试调用，**`core/container.py` 从不调用** → 实时应用没有任何写工具；`core/config.py`（约 888-915 行）定义 `HITL_ENABLED`/`HITL_HIGH_RISK_TOOLS`/`HITL_MEDIUM_RISK_TOOLS`/`HITL_HIGH_AMOUNT_THRESHOLD`/`HITL_APPROVAL_TTL_SECONDS`/`HITL_REVIEWER_ROLES`；默认 `HITL_ENABLED=false` + 高风险工具为空 + 金额阈值 0.0 → 闸门实际不拦截任何操作。
- 审批链路配置不一致：`deploy/compose/docker-compose.yml` 只向 app（225-227 行）和 worker（394-396 行）透传 `HITL_ENABLED`、`HITL_HIGH_RISK_TOOLS`、`HITL_HIGH_AMOUNT_THRESHOLD`，**漏传** `HITL_MEDIUM_RISK_TOOLS`、`HITL_APPROVAL_TTL_SECONDS`、`HITL_REVIEWER_ROLES` → 审批中断/恢复在 app 与 worker 两侧可能读到不同配置。
- 容器编排：缺 `POSTGRES_PASSWORD`（postgres 服务必填，`.env` 中不存在）与 `GRAFANA_PASSWORD`（monitoring 编排文件）；宿主机 80/8000 端口已被占用 → nginx 发布端口冲突。

## 2. 任务清单

### 任务 1：`aftersales_agent` 在实时执行图中可达

- [x] `router/query_router.py`：新增规则意图 `after_sales_service`（`INTENT_AGENT_MAP` + `_RULE_PATTERNS` + `SCENE_MAPPING` + `_INTENT_PRIORITY`），既有 14 条映射保持不变。
- [x] `collaboration/orchestrator.py`：把 `aftersales_agent` 纳入两个 consult_map；并行/升级路径保留主责 Agent。
- [x] `evaluation/agent_eval/v2_cases.py`：`VALID_ROUTES` 增加 `after_sales_service`，`VALID_AGENT_KEYS` 增加 `aftersales_agent` 并更新注释。
- [x] 针对性回归测试（1 个）：验证新意图命中 `aftersales_agent` 且既有映射未变；router + orchestrator 63 passed，V2 dataset + Oracle 57 passed。
- [x] 文档：在 §4 追加当前修复说明（原始 P1-04 发现保留为历史事实）。

### 任务 2：HITL 工具接线与审批链路配置一致

- [x] `core/config.py`：新增 `HITL_STAGING_TOOLS_ENABLED` 显式开关，默认关闭。
- [x] `core/container.py`：开关开启时注册本地 staging HITL 工具；默认仍不注册 staging 写工具。
- [x] `.env.example` + `docs/reference/configuration.md`：记录开关默认值、工具边界和审批参数。
- [x] `deploy/compose/docker-compose.yml`：app 与 worker 两侧统一透传 `HITL_MEDIUM_RISK_TOOLS`、`HITL_APPROVAL_TTL_SECONDS`、`HITL_REVIEWER_ROLES` 与 staging 开关；渲染配置确认两侧键值相同。
- [x] 针对性回归测试（1 个）：默认关闭时不注册、开启后注册；`tests/unit/test_hitl_fail_closed.py` 18 passed。

### 任务 3：`docker compose` 启动与核心服务健康检查

- [x] 记录缺失的外部环境变量（精确到变量名与所在服务），不臆造真实密钥。
- [x] 用临时本地测试配置通过 Compose 插值：`.env` 原本缺少 `POSTGRES_PASSWORD`（postgres）与 `GRAFANA_PASSWORD`（grafana）；`ADMIN_PASSWORD` 已配置。临时测试值放在 `/tmp/opencode`，未写入仓库 `.env`。
- [x] 首次生产模式启动定位到真实 Compose 漏项：app 默认 2 个 Gunicorn worker，但 app environment 未设 `AGENT_RUN_THREAD_LOCK_ENABLED`，尽管 worker 已开启 Redis 锁。先写回归测试并观察到缺键失败，再补 `AGENT_RUN_THREAD_LOCK_ENABLED=true`；`test_compose_scale_contract.py::test_multiworker_app_enables_the_shared_redis_thread_lock` 通过。
- [x] 使用独立 Compose project `phase1test`（独立测试 volumes）、本地自签 TLS（gitignored）和端口 `18081/18444/13000/19093` 启动全栈。PostgreSQL、Redis、Qdrant、app、worker、beat、A2A peer 的 Docker health 均为 `healthy` 且 restart count 为 0；nginx 可访问，Prometheus、Grafana、Alertmanager 处于 Up。
- [x] 记录应用层就绪边界：测试 profile 使用 `DEV_MODE=true` + 明确占位 LLM key，`/api/health` 的 HTTP 响应为 200，但 JSON `status=unhealthy`（`llm.key_usable=false`，运行 `RuleBasedLLM`）。这是 Compose/Docker liveness 与本地依赖联通证据，**不是有效 provider 或生产 readiness 验收**。
- [x] 首次使用“看起来有效”的假 provider token 时启动探针向 SiliconFlow 收到 401；立即切换到明确占位 key 与 dev fallback，后续验证不再触发 provider 请求。没有使用或记录真实 provider 凭据。
- [x] 最终用独立 project 避免复用旧的 postgres volume；未删除或覆盖旧项目数据。Compose 全栈 Docker healthchecks 通过；应用语义 health 保持 provider 未配置状态。

### 任务 4：60 条代表性用例抽样与人工评审清单

- [x] 从 300 条已确认用例中抽样：单意图及领域路由 20 / 多轮·多意图·跨 Agent 10 / 工具调用及业务执行 15 / HITL 与人工接管 5 / 异常·越权·拒答·降级 10。
- [x] 分组：10 条 dev-debug + 50 条 frozen-acceptance；每个 source family 只属于一个原始 split，样本校验无 family 跨组。
- [x] 标记 10 条关键用例做 3 次稳定性运行。
- [x] 生成 `docs/evaluation/agent-eval-v2-phase1-review-60.md` 与 `.csv`，逐项包含用户输入、初始业务状态、期望路由、期望工具与关键参数、禁止操作、业务结果断言；60 条 review 状态均为 `pending`。
- [x] 期望工具与参数取自已批准用例及 `eval-fixtures/v2-2026-11-28` 合成 fixture，不来自 LLM 回答。
- [x] 未改写或新增源数据集审批状态；抽样脚本对全部 300 条校验当前 content hash 与审批账本相符。

## 3. 待确认 / 风险

- `core/config.py` 与 `deploy/compose/docker-compose.yml` 在主工作副本（`fix/database-reliability-governance`，含未提交的数据库可靠性改动）中同样被修改；后续合并需要人工对齐，避免冲突。
- 当前 Docker healthchecks 已在本地 dev profile 全栈通过；真实 provider readiness 未验证，测试 placeholder 下 `/api/health` JSON 明确报 `unhealthy`。

## 4. 续做指引

1. 从本文件的任务清单第一个未勾选项继续；每完成一项立即勾选并补写"实际改动 + 验证命令 + 结果"。
2. 每次 shell 命令加 `timeout 180`；同一错误连续两次失败即停止并在第 3 节记录阻塞原因。
3. 收尾必须跑：受影响模块定向测试、lint、`make audit-docs`，并把结果写入本文件第 5 节。

## 5. 当前验证结果与待办

- Compose 插值：通过（仅本地临时补入缺失密码）；app/worker 渲染出的六项 HITL 策略环境键一致。
- Compose 全栈：PostgreSQL、Redis、Qdrant、app、worker、beat、A2A peer 的 Docker health 为 healthy（restart count 0）；nginx、Prometheus、Grafana、Alertmanager 为 Up。
- 应用层 readiness：`https://127.0.0.1:18444/api/health` 返回 HTTP 200，body `status=unhealthy`，原因是明确占位 LLM key 被拒绝、运行 `RuleBasedLLM`。Compose 的 Docker healthcheck 只判 HTTP 状态码，因此容器被标记 healthy；这不等于有效模型/provider ready。
- 定向测试：`test_query_router_coverage.py` + `test_collaboration_orchestrator.py`：63 passed；V2 dataset + Oracle：57 passed；`test_hitl_fail_closed.py`：18 passed。
- 抽样：脚本生成 60 条；配额 10 dev / 50 frozen，类别配额合计 20/10/15/5/10，场景族无跨组，10 条 stability key，60 条人工状态全部 pending。
- `make audit-docs`：通过，检查 77 个 active documents。
- 定向 Ruff：所有本任务变更的 Python 文件通过。
- `make lint`：全仓检查失败，剩余 7 个 lint findings 均在本任务未修改的既有文件：`core/shared_blackboard.py`（2）、`db/database.py`（1）、`evaluation/agent_eval/metrics.py`（1）、`scripts/probe_model_capabilities.py`（1）、`tests/integration/fresh_db_migrate.py`（1）、`tests/unit/test_modules.py`（1）。本任务新增脚本发现的 2 个 lint 项已修复。
- 定向最终复跑：`tests/unit/test_query_router_coverage.py`、`test_collaboration_orchestrator.py`、`test_hitl_fail_closed.py`、`test_agent_eval_v2_dataset.py`、`test_agent_eval_v2_oracle.py`：138 passed。
- Compose 漏项回归：`test_compose_scale_contract.py::TestComposeConfigSucceeds::test_multiworker_app_enables_the_shared_redis_thread_lock`：1 passed（此前先以缺键失败，再修正 app environment）。
- 生成器复跑仍输出 60 条；CSV 校验：10 dev / 50 frozen、五类配额 20/10/15/5/10、10 个稳定性标记、60 条均 `pending`、没有 source family 跨组、用户输入均非空。
- Docker daemon 后续清理了本地镜像；按命令超时约束重建 app images 两次均因 Debian apt 下载超过 180s 而停止。此前成功全栈结果已记录；当前无本任务容器运行，临时密码/测试覆盖文件已删除，独立测试 volume 未保留。
- 若需要 API 语义 health 为 healthy，必须在当前本机配置真实有效 provider key，或批准一个本地 provider stub；placeholder key 不可冒充真实 provider。全量 pytest / 649 条 RAG eval 未运行。
