# 隔离 Compose 核心业务链路冒烟快照（2026-12-01）

> 带日期的本地隔离环境证据，不是生产验收。当前事实以
> [current-state](../../reference/current-state.md) 与实时 GitHub 元数据为准。

## 环境与边界

- Docker Compose 项目 `csai-iso`，配置文件
  `deploy/compose/docker-compose.yml` + `/tmp/opencode/csai/docker-compose.isolated.yml`；
  app / worker / beat / A2A peer 与 PostgreSQL、Redis、Qdrant 均处于 healthy。
- `docker exec csai-iso-app-1 curl http://localhost:8000/api/health` 返回 HTTP 200，
  `status=healthy`、`mode=prod`、`llm.key_usable=true`、`llm.key_valid=true`、
  `langgraph_checkpoint.backend=postgres`、`redis/database/qdrant connected=true`。
- 配置：`DEV_MODE=false`、`SESSION_STORAGE_BACKEND=redis`、
  `LANGGRAPH_CHECKPOINT_BACKEND=postgres`、`AGENT_RUN_THREAD_LOCK_BACKEND=redis`、
  `HITL_ENABLED=true`、`MCP_ENABLED=true`、`A2A_AFTERSALES_ENABLED=true`、
  `HUMAN_HANDOFF_ENABLED=true`；`ERP_MODE=mock`（合成 fixture，无真实 ERP）。
- 真实 provider 为 SiliconFlow，凭据只从 gitignored `secrets/provider.env` 读取，
  未打印或提交。下述回答来自合成业务数据，不代表真实客户或企业知识。

## 实测（复用已有 smoke 脚本，未新增基础设施）

命令：`docker exec -i csai-iso-app-1 python - < /tmp/opencode/csai/smoke.py`
（脚本为既有本地未提交工具，日志 `/tmp/opencode/csai/smoke-20261201.log`）。

| 场景 | Run 终态 | 观测到的证据 | 结论 |
|---|---|---|---|
| 异步 `/api/runs` 商品咨询 | `SUCCEEDED` | route=recommendation；响应为“处理出错，请重试” | 提交→worker→终态链路成立；**回答不可用**，worker 日志显示顺序协作 15s SLA 超时 |
| MCP 商品文档查询 | `SUCCEEDED` | route=usage_guide；响应为“处理出错，请重试”；日志只有工具注册行 | 注册成立；**业务查询未证明** |
| A2A 售后委派 | `SUCCEEDED` | route=return_policy，billing_agent 回答“未找到该订单的信息” | **委派未证明**；日志为 `erp_authz denied … unresolved_principal principal=2`（JWT 数字 sub 与 mock ERP 的 `user_001/user_002` 不匹配） |
| 人工转人工工单 | `SUCCEEDED` | `handoff_status=OPEN`，工单 `8186d761-3a90-4cf2-b2a2-0c316945e64d` | 工单创建闭环成立；领取/坐席回复/关闭未在本轮证明 |
| 高风险退款审批 | `SUCCEEDED` | `/api/approvals/by-run/{id}` → `total=0` | 模型未发起写操作，**未触发 interrupt**；审批机制由 CI 测试单独覆盖 |

补充验证：

- A2A peer 就绪：容器内
  `verify_business_a2a_peer()`（加载私有 `/run/csai-protocol/protocol.env`）退出码 0，
  证明鉴权、agent-card 发现与有界结果校验；不证明真实企业目录或退款资格。
- 幂等：同一 `Idempotency-Key` + 同一 server-issued `session_id/session_token`
  两次 `POST /api/runs` 均 202 且 `run_id` 相同；同 key 改 query 返回
  409 `IDEMPOTENCY_CONFLICT`。
- 失败分类：上述不可用回答的主因是真实 provider 延迟下的 15s 顺序 SLA 超时与
  环境侧 ERP principal 映射缺口；本轮未放宽 SLA、未改评分、未把 fixture 当成真实 ERP。

## 证据分层

- 本快照：`Verified (Local)`，真实 provider + 合成 fixture，无真实 ERP/坐席/生产流量。
- CI（同代码线）：`make runtime-e2e` / `make runtime-chaos` 覆盖 checkpoint 跨进程恢复、
  worker kill -9 恢复、重试/DLQ/重放、副作用去重；`make test-mcp` / A2A SDK lane 覆盖
  协议契约；HITL interrupt/resume、审批并发与 crash window 有 PostgreSQL 集成测试。
  这些不等于本轮 live HTTP 业务回答成功。
- 未验证：真实 ERP 写入与对账、企业目录/TLS、坐席领取/回复/关闭 UAT、
  生产多副本长期稳定、真实业务 SLA/成本。

## 结论

核心链路的**提交、执行、终态、幂等、工单创建与协议就绪**在隔离真实依赖环境成立；
**MCP 业务回答、A2A 业务委派、HITL live 审批与带答案的异步商品咨询未通过**。
按 [Issue #86](https://github.com/Xander-Xai/Customer-Service-AI-Agent/issues/86) 的
验收条件，本快照不构成 default-on 业务部署验收，也不构成生产验收。

## MiniMax 实栈切换（追加，2026-12-01）

- 将隔离 app/worker/beat 的 `OPENAI_BASE_URL` 改为 `https://api.minimaxi.com/v1`、
  `OPENAI_MODEL=MiniMax-M3.1-Flash`，`OPENAI_API_KEY` 使用 `MINIMAX_API_KEY`（不打印）。
  重启后 `/api/health` 为 healthy、`key_usable=true`；容器内确认 base/model 生效。
- 异步 Run 提交仍返回 202 并到达 `SUCCEEDED`；幂等键重放返回同一 `run_id`，
  同 key 换 query 返回 409。
- 但真实回答仍为「处理出错，请重试」：worker 日志为顺序协作 15s SLA 超时，
  并出现 `api.siliconflow.cn/v1/embeddings` 的 `401 Token is invalid`（embedding 通道
  仍沿用旧 key），因此 **live MiniMax 业务回答未通过**。
- 该实栈镜像未包含本会话的 `reasoning_effort=minimal` 客户端改动，思考通道未关闭；
  这是本地 live 冒烟的边界，不等于 host 侧评测结果（host 车道见
  [最小验收快照](2026-12-01-agent-eval-v2-minimal-acceptance.md) 的 MiniMax 节）。
