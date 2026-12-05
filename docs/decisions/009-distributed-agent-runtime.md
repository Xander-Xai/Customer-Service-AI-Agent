# ADR-009: Distributed Agent Runtime Foundation（PostgreSQL + Redis + asyncio 分工）

**日期**：2026-10-02
**状态**：已采纳
**决策者**：项目负责人

## 背景

系统以 FastAPI + LangGraph 运行，生产用 gunicorn 多 worker、Docker Compose
多实例。此前若干运行时状态是进程内的：LangGraph 曾默认 `MemorySaver`、
Session 生产模板默认 memory、MessageBus/SharedBlackboard 是进程内对象、
同一 thread 的并发请求没有跨进程互斥。这导致多 worker 下 checkpoint 不共享、
会话分片、同 thread 并发写状态、worker 崩溃无法可靠恢复、重试可能重复副作用。

## 决策

采用「按状态生命周期分工」的 Distributed Runtime Foundation：

- **PostgreSQL** 承担 durable state：LangGraph checkpoint（`AsyncPostgresSaver`）、
  Agent Run metadata（`agent_runs`）、tool 幂等 ledger（`tool_side_effects`）、
  dead letter（`agent_dead_letters`）。
- **Redis** 承担 ephemeral coordination 与 broker：per-thread 分布式锁
  （`agent:thread-lock:{thread_id}`，owner + TTL + Lua compare-and-delete）、
  Session、Response cache L1、Celery broker。
- **Celery** 承担 background execution transport：`runtime.execute_agent_run`
  消费 `run_id`，`acks_late` + `reject_on_worker_lost` + `visibility_timeout`。
- **asyncio / 进程内** 承担 run-local 并发与通信：MessageBus、SharedBlackboard、
  SSE event queue、circuit breaker。
- 生产 + 多 worker 强制一致性 gate（postgres checkpoint + redis session +
  distributed lock + celery dispatch），否则启动 fail-fast。

## Celery transport 边界（为什么 payload 只放 run_id）

`Celery result backend != source of truth`；`AgentRun`（PostgreSQL）才是业务真相源
（`runtime/celery_app.py::task_ignore_result=True`）。

队列消息**只传 `run_id`**（`runtime/dispatch.py` → `apply_async(args=[run_id])`），
不把 `prompt` / conversation state / tool results 塞进 broker，理由：

- 避免 broker payload 膨胀（大 state 会拖慢 Redis 并增加序列化成本）；
- 避免把敏感对话状态复制到 broker（减少泄露面）；
- 避免 broker 事实源化（Redis 是 ephemeral，不能承担 canonical state）；
- worker 可从 DB 恢复完整上下文（崩溃/重投递时更一致）；
- 提高 retry / crash recovery 一致性（同一 run_id 重放读同一 DB 记录）。

## 理由

- PostgreSQL 有事务/唯一约束/持久化，适合 canonical 状态与幂等最后防线；
  Redis 有低延迟 TTL/原子操作，适合锁与会话；Celery 提供成熟的 at-least-once
  投递与 worker-lost 重投递；asyncio 零开销，适合 run-local。
- 替代方案：
  - 只用 sticky session：不能替代 durable state（实例重启/扩缩容即失效）。
  - 全量 Redis 化 Blackboard/MessageBus：无必要，且引入序列化与一致性成本。
  - 全局 `asyncio.Lock`：跨进程无效，是伪分布式。
  - 引入 Kafka/Temporal：当前规模不需要，增加运维复杂度。
  - 自研队列：Celery + Redis 已覆盖，重复造轮子。

## 影响

- 正面：多 worker/多副本下 checkpoint/session 共享、同 thread 串行、崩溃可恢复、
  副作用可去重；`THREAD_BUSY` 提供明确并发契约。
- 负面：新增 PostgreSQL/Redis 依赖与迁移；生产配置更严格（fail-fast 可能阻断
  配置错误的启动）；异步 Run 路径引入 Celery（本 PR 保留为既有能力，不扩展）。

## 失败语义

- **Worker 崩溃**：未 ACK 任务经 Redis `visibility_timeout` 重投递，lease 过期后
  被新 worker 接管；失败节点可能重执行 → 节点/副作用需幂等。
- **PostgreSQL 不可用**：生产 checkpoint 初始化 fail-fast，不回退 MemorySaver；
  Run/幂等写入失败则请求失败（不静默降级）。
- **Redis 不可用**：生产 Session 初始化 fail-fast；锁后端不可用 fail closed
  （`THREAD_LOCK_UNAVAILABLE`，不静默并发）。
- **锁超时**：返回 `THREAD_BUSY`（HTTP 409），不悄悄并发执行。
- **重复 tool call**：ledger `(tool_name, operation_key)` 唯一约束 + claim 原子语义，
  第二次返回已保存结果。

## 后续落地（本轮已实现，原"未来工作"部分条目已完成）

- **cross-process SSE event bridge**：Redis Stream `agent:run:{run_id}:events` +
  `GET /api/runs/{run_id}/events`（支持 `Last-Event-ID` 断点续读）。
- **DLQ 运维闭环（replay）**：`RunService.requeue_dead_letter` +
  `scripts/replay_dead_run.py`；重放复用原 run_id 以保住工具幂等键。
- **retry 强化**：三层区分（LLM node retry / run retry / 工具认领租约），
  上限 `AGENT_RUN_MAX_ATTEMPTS`，耗尽进 DLQ。
- **断点续跑语义修正**：`ainvoke(None, cfg)` vs `ainvoke(state, cfg)`。
- **thread lease 执行期间续租**（DB lease + Redis TTL 同时续）。

## 仍未实现（保持为未来工作）

独立 Agent Worker Pool 自动扩缩、backpressure/admission control、
broker-native DLX、Kubernetes/HPA、multi-region。

**2026-12-05 superseding note**: the DLQ alert expression and `/metrics`
exposure are now VERIFIED_LOCAL (real Prometheus FIRING). Alertmanager
webhook/SMTP delivery, full-stack end-to-end and Grafana rendering remain
`NOT_VERIFIED`. This note supersedes the older "DLQ 告警未实现" wording only
for the local expression/exposure layer.
见 [docs/design/async-agent-worker-architecture.md](../design/async-agent-worker-architecture.md)。
完整设计见 [docs/design/agent-runtime.md](../design/agent-runtime.md)。

## 修订（2026-10-18，PR #11 / Issue #12、#13、#14）

以下是对本 ADR 失败语义的**收窄与纠正**，不改变总体决策：

- **#12（副作用操作身份）**：`build_replay_stable_operation_key` 的 `ordinal` 曾是
  「节点内该工具调用序号」（位置），不是身份。**Part B**：计数器跨 LLM 轮次单调递增
  （此前每轮重置，两轮同名同参写会误合并/误拒绝）。**Part A（本轮修复）**：身份改为
  **内容寻址**——`run_id + node_id + agent + tool_name + 内容指纹 + 同内容出现序号`，
  或调用方显式 `logical_operation_id`（首选）。同一笔写重排换槽位不再换键；参数相同的
  有意重复靠出现序号区分。残余：参数须跨重放确定；端到端 exactly-once 仍 NOT PROVIDED。
- **#13（非 PostgreSQL claim）**：无行级锁的方言上，ledger 的**接管**路径 fail-closed
  返回 `in_progress`（首次插入仍由唯一约束互斥）；生产由 `validate_app_database_dsn`
  拒绝非 PostgreSQL 应用库，堵住「PG checkpoint + SQLite 应用库」。
- **#14（审批恢复崩溃窗口）**：`consume_resume` 与 `mark_resumed_running` 之间崩溃不再
  永久滞留——`peek_resume` 只读重建已消费的终态决策，reconciler 经
  `list_resumable_waiting_approval_runs` 重新投递；重复恢复由 `mark_resumed_running`
  的 CAS + ledger 去重。**不**对仍等待人工决策的 run 自动重发。

失败语义相应更新：**WAITING_APPROVAL 中「决策已落定」的 run 现可自动收敛**；
**非 PostgreSQL 方言的接管不再交出执行权**。完整证据见
[docs/audit/2026-10-18-issue-12-13-14-remediation.md](../audit/2026-10-18-issue-12-13-14-remediation.md)。

## 来源文档

- [docs/design/agent-runtime.md](../design/agent-runtime.md)
- [docs/design/distributed-agent-runtime.md](../design/distributed-agent-runtime.md)
- [docs/design/runtime-state-ownership.md](../design/runtime-state-ownership.md)
- `DISTRIBUTED_RUNTIME_AUDIT.md`
