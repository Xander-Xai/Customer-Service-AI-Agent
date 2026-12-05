# Runtime / HITL / Security / MCP / A2A 证据汇总（2026-12-03）

> 范围：Phase 10 证据固化。本文只记录**本次实际执行**的命令与计数、**已有** artifact 的
> 准确内容，以及本地真实基础设施与合成 fixture 的边界。没有重新调用真实外部模型，
> 没有修改冻结评测代码，没有提交 commit。工作树为 dirty，未回滚他人改动。

- 仓库：`/home/dev/projects/customer-service-ai-agent`
- 分支：`main`
- HEAD：`7065afa8edd05ed8d853d7534c10526711d6bdf3`（dirty worktree）
- 执行时间（UTC）：2026-12-03T20:01Z 左右
- 未触碰：后台真实模型 eval 队列（`scripts/evaluate_agent_v2.py ... stability-30-v2`）

---

## 1. 环境与真实性边界

### 1.1 本次运行的实际基础设施

| 组件 | 实际值 | 说明 |
|---|---|---|
| PostgreSQL | 15.18 (`infra-postgres-1`, `0.0.0.0:5432->5432`) | 真实本地容器；库 `csai_runtime_test` |
| Redis | 7.4.9 (`infra-redis-1`, `0.0.0.0:6379->6379`) | 真实本地容器 |
| Python | 3.10.12 | |
| Celery | 5.6.3 | |
| SQLAlchemy | 2.0.35 | |
| Docker | **可用**（与任务描述“Docker 不可用”不符） | 见下方说明 |

**环境说明（必须如实记录）**：执行开始时宿主 `localhost:5432` / `localhost:6379` 上没有
监听进程；但仓库既有 `infra-postgres-1`（PG 15.18）与 `infra-redis-1`（Redis 7.4.9）
容器存在且为 stopped（约 1 小时前退出，端口绑定为 `5432/6379`）。本次只 `docker start`
了这两个既有容器以恢复任务要求的真实端点，未新建、未删除、未重启其它栈，也未影响后台
eval 进程。这与任务描述的“Docker 不可用”不一致，故在此明确标注。

### 1.2 本地真实 vs 合成

- **本地真实**：PostgreSQL 15、Redis 7、独立 OS 子进程、真实 Celery worker、
  LangGraph checkpoint 落库、`agent_runs` / `human_approvals` / `tool_side_effects`
  持久化账本、数据库级 CAS / 行锁 / 租约。
- **确定性合成（非外部真实）**：
  - 副作用 provider 为**确定性 fake**（Redis 计数器 + 真实 `ToolRegistry` /
    side-effect ledger），不是企业 ERP；
  - MCP 第三方 server 为本地 fake/stdio fixture；A2A peer 为合成只读售后 peer；
  - 未调用真实外部模型（MiniMax/OpenAI 等），未做真实 TLS、企业目录或坐席 UAT。
- **结论**：本文的“通过”仅代表**本地真实基础设施上的工程协议/并发/恢复语义**，
  不代表生产 ERP exactly-once、真实第三方 MCP/A2A、TLS 或生产容量。

---

## 2. 执行的命令与计数

### 2.1 全量 Runtime E2E 车道（真实 PG + Redis）

```bash
TEST_DISTRIBUTED_DB_URL="postgresql://postgres:postgres@localhost:5432/csai_runtime_test" \
TEST_REDIS_URL="redis://localhost:6379" \
python3 -m pytest tests/integration/runtime -q -p no:cacheprovider --tb=short
```

结果：**211 passed in 478.19s (0:07:58)**，0 failed / 0 skipped / 0 error。
（同 SHA 下的独立采集：`211 tests collected`。）

> 说明：全量运行 478s，未超过 9 分钟上限，因此**没有拆成两半**；未出现超时。
> 与历史记录 `gate11-repeat-20261202.json` 中的 `211 passed in 472.17s` 一致。

**两个刚修复的测试在全量运行中通过**；另单独复跑确认：

```bash
TEST_DISTRIBUTED_DB_URL="postgresql://postgres:postgres@localhost:5432/csai_runtime_test" \
TEST_REDIS_URL="redis://localhost:6379" \
python3 -m pytest \
  "tests/integration/runtime/test_cross_process_checkpoint.py::test_gate1_memory_backend_is_not_used_in_production_config" \
  "tests/integration/runtime/test_run_semantics.py::test_gate2_idempotency_scope_cannot_overflow_column" \
  -q --tb=short -p no:cacheprovider
```

结果：**2 passed in 0.90s**。

- `test_gate1_memory_backend_is_not_used_in_production_config`：子进程改用
  `DEV_MODE=true` 仅为让 `core.config` 导入期校验不提前中止；被测生产行为仍以
  显式 `dev_mode=False` 传入，断言 `LANGGRAPH_CHECKPOINT_BACKEND=postgres` 未放宽
  （`tests/integration/runtime/test_cross_process_checkpoint.py:106`）。
- `test_gate2_idempotency_scope_cannot_overflow_column`：4000 字符 key 追加
  per-invocation 后缀，避免在持久化本地库上与旧行冲突；被验证的“128 列宽不得溢出
  且仍按 user 隔离”语义不变（`tests/integration/runtime/test_run_semantics.py:153`）。
- 这两处均为**测试侧修正**，未改产品代码；不属于冻结评测代码。

### 2.2 聚焦 HITL + Security 车道

```bash
python3 -m pytest \
  tests/unit/test_hitl_risk.py \
  tests/unit/test_hitl_real_graph_gate.py \
  tests/security/ \
  -q --tb=line -p no:cacheprovider
```

结果：**55 passed, 5 warnings in 56.28s**（0 failed / 0 skipped）。
构成：`test_hitl_risk.py` 18 + `test_hitl_real_graph_gate.py` 10 +
`tests/security/test_agent_adversarial.py` 27 = 55。

### 2.3 单元 MCP / A2A 车道

```bash
python3 -m pytest tests/unit/ -k "mcp or a2a" -q --tb=line -p no:cacheprovider
```

结果：**439 passed, 3776 deselected, 1 warning in 11.60s**（0 failed / 0 skipped）。

### 2.4 集成 MCP / A2A 车道

```bash
TEST_DISTRIBUTED_DB_URL="postgresql://postgres:postgres@localhost:5432/csai_runtime_test" \
TEST_REDIS_URL="redis://localhost:6379" \
python3 -m pytest tests/integration -k "a2a or mcp" -q --tb=line -p no:cacheprovider
```

结果：**66 passed, 12 skipped, 327 deselected in 37.02s**（78 collected）。

**12 个 skip 的原因（非静默跳过）**：全部因为可选 A2A 1.x SDK 未安装
（`No module named 'a2a'` / `optional A2A 1.x SDK not installed`），分布为
`tests/integration/test_a2a_business_policy.py` 5 个、
`tests/integration/test_a2a_sdk_interop.py` 7 个。非 SDK 的 A2A 规则/策略用例与
MCP 契约用例均已实际运行并通过。

---

## 3. 已有 Runtime 证据 artifact 摘要

以下数值均**直接读取 artifact**，未凭记忆重算。

### 3.1 `artifacts/runtime/gate11-repeat-20261202.json`

- schema：`runtime-gate11-repeat-evidence/v1`；生成于 `2026-12-02T23:30:00Z`。
- 环境：WSL2，Python 3.10.12，`postgres:15`（隔离容器 :55432），
  `redis:7-alpine`（隔离容器 :56379），Celery 5.6.3，LangGraph 1.2.12，
  provider 为**确定性 fake side-effect**（Redis counter + 真实 ToolRegistry ledger）。
- 修复前：17 次运行，15 passed / **2 failed**；失败类 `CheckpointEpisodeMismatch`
  （`status=FAILED, attempt=2, error_type=permanent`）。
- 根因：LangGraph `step=-1` 输入 seeding checkpoint 被误判为 foreign/terminal。
- 修复：`runtime/bootstrap.py::invoke_graph_with_resume` 在无审批 resume 时把
  `step=-1` 输入 checkpoint 视为未执行 seed；`step>=0` 的严格拒绝不变。
- 修复后：40 次运行，39 passed / **1 failed**；`checkpoint_episode_mismatch=0`。
  残余 1 次为 worker-A 未在 90s 内执行副作用的 harness 启动时序 flake，
  **无重复副作用**（counter 从未 >1）。
- 全套记录：`211 passed in 472.17s`。
- 残余风险：harness 启动 flake 仍需在改动 worker 启动/租约/队列逻辑前复跑隔离战役。

### 3.2 `artifacts/runtime-diagnostics/`（本轮 20261203 文件）

这些是**修复前**两次失败运行的现场快照（`schema` 含 `phase` / `failure_text`），
用于定位问题，**不是当前代码的失败**：

- `suite-at_failure-...test_gate1_memory_backend_is_not_used_in_production_config-20261203T154154Z.json`
  与 `...T155507Z.json`：失败文本为生产启动校验在子进程内提前中止
  （`OPENAI_API_KEY`、`JWT_SECRET`、`LANGGRAPH_CHECKPOINT_BACKEND` 等未配置）。
- `suite-at_failure-...test_gate2_idempotency_scope_cannot_overflow_column-20261203T154219Z.json`
  与 `...T155508Z.json`：失败文本为
  `RunIdempotencyConflict: Idempotency key already belongs to a different request`
  ——持久化本地库上旧 key 行冲突。
- 同目录另有对应的 `suite-post_teardown-...` 快照，记录失败后清理前仍存在的
  `WAITING_APPROVAL` / `QUEUED` 非终态行，用于确认测试自身未污染全表扫描窗口。

上述两类问题已分别由 2.1 的两个测试侧修正解决；全量复跑 211 passed 为当前证据。

### 3.3 chaos / 恢复 JSON

`artifacts/runtime/chaos-*.json` 共 27 份（2026-10-02 至 2026-10-18）。以最新
`chaos-20261018T050627Z.json` 为例：

- `result: PASS`，`run_id=chaos-576e80f9`，独立 queue。
- 8 步：create_run → enqueue → **side_effect_applied（counter=1）** →
  checkpoint_persisted（2 个 checkpoint）→ **sigkill_worker_group** →
  reconcile_stale_running → recovered（`SUCCEEDED`, `attempt=2`, worker 切换）→
  **side_effect_deduplicated（counter=1, tool_invocations=2, ledger_hits=1）**。
- 代码溯源：`commit_sha=55667e41000a8ed2eb22f34e13424455f21aa4d0`，`dirty=false`，
  `publication_status=REPRODUCIBLE`；工具版本 Celery 5.6.3 / LangGraph 1.2.12。
- 边界：这是**旧提交**上的 chaos 证据，不覆盖当前 HEAD 的每一次改动；当前 HEAD 以
  2.1 全量 lane 为准。

### 3.4 其他 runtime artifact

- `artifacts/runtime/side-effect-commit-fencing-PREFIX-evidence.txt` /
  `-POSTFIX-sql.txt`：记录 `mark_succeeded` / `mark_failed` 的 owner + status +
  lease + fingerprint 谓词行为；POSTFIX 显示 stale owner 返回 False、无 owner
  fail-closed 抛 `PermanentError`。属旧的 SQL 级证据，当前由
  `test_side_effect_commit_fencing_pg.py` 覆盖。
- `artifacts/runtime/chaos-*.json` 中较新几份（2026-10-16/17）包含 recovery 细节，
  但均早于当前 HEAD。

---

## 4. 场景覆盖矩阵（按测试名核对）

标记：`I` = 真实 PG/Redis 集成，`U` = 单元/合成图，`S` = 仅本地 fake，`X` = 未覆盖。

| 场景 | 代表测试 | 级别 | 本轮结果 |
|---|---|---|---|
| 审批 **approved** | `test_hitl_approval_flow.py::test_full_approval_lifecycle_on_real_postgres`；`test_hitl_langgraph_interrupt.py::test_command_resume_executes_approved_action_exactly_once` | I | 全量通过 |
| 审批 **rejected** | `test_hitl_langgraph_interrupt.py::test_command_resume_rejection_executes_nothing`；`test_hitl_resume_fault_injection.py::test_rejected_resume_executes_nothing` | I | 全量通过 |
| 审批 **withdrawn**（客户撤销） | `tests/unit/test_hitl_approval.py::TestWithdrawal`（3 个）；`tests/unit/test_hitl_real_graph_gate.py::test_customer_cancellation_withdraws_pending_approval` | **U** | 通过（**仅单元，无 runtime 集成**） |
| **late / expired** 审批 | `test_hitl_approval_flow.py::test_ttl_blocks_approval_with_timezone_aware_clock`、`::test_consume_resume_on_expired_pending_returns_rejection`；`test_hitl_resume_fault_injection.py::test_expired_approval_executes_nothing`；`test_hitl_approval_crash_window.py::test_expired_approval_is_recovered_on_a_later_scan_after_a_crash` | I | 全量通过 |
| 过期后再提交（late commit） | `test_side_effect_commit_fencing_pg.py::test_expired_unclaimed_lease_cannot_be_resurrected_by_late_commit`、`::test_late_failure_callback_cannot_rewrite_a_succeeded_operation` | I | 全量通过 |
| **重复消息/重放**副作用 | `test_hitl_langgraph_interrupt.py::test_replayed_resume_does_not_duplicate_side_effect`；`test_hitl_resume_fault_injection.py::test_terminal_replay_does_not_duplicate_side_effect`、`::test_crash_after_side_effect_does_not_duplicate_on_redelivery`；`test_tool_idempotency.py::test_gate11_side_effect_tool_executes_exactly_once_across_worker_kill`；`test_side_effect_replay_identity_pg.py` | I | 全量通过 |
| **租约丢失 / 失效 worker** | `test_stale_worker_fencing_pg.py`（含 `test_side_effect_tools_recheck_ownership_before_executing`）；`test_duplicate_claim_lease_fencing_pg.py`；`test_side_effect_claim_lease_pg.py`；`test_worker_ownership_cas.py`；`test_industrial_fast_path_capacity_redis.py::test_fast_path_lost_lease_refuses_success` | I | 全量通过 |
| **checkpoint 恢复**（跨进程） | `test_cross_process_checkpoint.py`（3）；`test_worker_checkpoint_recovery.py::test_worker_crash_resumes_from_postgres_checkpoint`；`test_checkpoint_setup_and_session_delete.py`；`test_sse_checkpoint_serialization.py` | I | 全量通过 |
| 停滞 run 对账 / 审批不自动重投 | `test_stale_run_reconciliation_pg.py::test_waiting_approval_is_never_auto_redispatched`、`::test_stranded_run_reaches_terminal_state_after_reconcile` | I | 全量通过 |
| MCP 只读契约 / 高危写不暴露 / 超时 / 超大 / allowlist / fail-closed | `tests/integration/test_mcp_contract_e2e.py`、`test_mcp_product_documents_stdio.py`、`test_mcp_staging_cli.py` | I（fake stdio server） | 通过；第三方真实 server `NOT_VERIFIED` |
| A2A 业务策略（非 SDK） | `tests/integration/test_a2a_business_policy.py` 中不依赖 `a2a` 包的用例 | S（合成 peer） | 通过 |
| A2A 官方 SDK 互操作 | `tests/integration/test_a2a_sdk_interop.py`、`test_a2a_business_policy.py` 的 SDK 用例 | S | **12 skipped：`a2a` 包未安装** |
| 安全对抗（注入、越权、脱敏、缓存隔离） | `tests/security/test_agent_adversarial.py`（27） | U | 55 组合车道通过 |

---

## 5. 如实记录的缺口

1. **withdrawn（撤销）只有单元测试**：`tests/unit/test_hitl_approval.py::TestWithdrawal`
   与 `tests/unit/test_hitl_real_graph_gate.py::test_customer_cancellation_withdraws_pending_approval`
   使用合成/内存图，**不在** `tests/integration/runtime` 的真实 PG/Redis 全量车道内。
   跨进程撤销 + 并发决策 + 崩溃窗口未单独做 runtime 集成验证。
2. **“late approval”生产语义未验证**：本地覆盖的是 TTL 过期、过期后 `consume_resume`
   拒绝、过期扫描恢复、以及 late commit 不得复活/覆写。真实坐席在审批过期后才操作、
   跨用户审批的生产级验证仍属外部验收。
3. **A2A 官方 SDK 未安装**：12 个集成用例 skip，不能宣称 A2A SDK 互操作在当前环境通过。
4. **MCP/A2A 对端是本地合成 fixture**：不是真实第三方 MCP 生态、真实企业售后系统；
   `MCP_ENABLED` 默认关闭，写操作 MCP 工具未接入（缺幂等 ledger + 人工审批两道防线）。
5. **ERP / TLS / 坐席 UAT / 生产多副本容量**：仍为 Issue #100 外部验收，
   本地 CAS/ledger 不能声称外部 ERP exactly-once。
6. **Gate11 残余 harness 启动 flake**：修复后 40 次中 1 次 worker-A 未在 90s 内执行
   副作用；不是重复副作用，但改动 worker 启动/租约/队列前需复跑隔离战役。
7. **chaos 证据为旧提交**：最新 chaos JSON 的 `commit_sha=55667e4…`，不代表当前 HEAD；
   当前 HEAD 证据以本文 2.1 全量 lane 为准。
8. **环境描述偏差**：任务称“Docker 不可用且 :5432/:6379 已 live”，实际是容器
   stopped、宿主端口无监听；本次启动既有 `infra-*` 容器恢复端点。此差异已记录，
   不作隐瞒。

---

## 6. 结论

- 在真实本地 PostgreSQL 15.18 + Redis 7.4.9 上，Runtime E2E 全量 **211 passed**
  （478.19s），两个刚修复测试在全量及单独复跑中均通过。
- HITL+Security 聚焦车道 **55 passed**；单元 MCP/A2A **439 passed**；
  集成 MCP/A2A **66 passed / 12 skipped（缺 `a2a` SDK）**。
- 已有 `gate11-repeat-20261202.json` 准确记录“修复前 2/17 mismatch、修复后 0/40
  mismatch（39 pass + 1 worker 启动 flake）”，本轮全量复跑与该结论一致。
- 上述仅为**本地真实基础设施 + 合成外部对端**的工程证据；真实 ERP、企业 TLS、
  坐席 UAT、第三方 MCP/A2A 与生产验收仍由 **Issue #100** 跟踪，保持
  `EXTERNAL_BLOCKED / PRODUCTION NOT_VERIFIED`。
