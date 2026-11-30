# 存量架构审计（Brownfield Architecture Review）— 2026-11-30

> **快照**：本地工作树 `fix/database-reliability-governance` @ `d334ff1a22d417f1caf852d53992916e25d1f67d`；
> 远端 `origin/main` 为 `ce418cbd07c75924e43b8813df796563463179e6`（本地可能滞后，未逐文件对比）。
> 审计时间 `2026-11-30T10:19Z`。仅只读审计，未修改业务代码。
>
> **方法论说明**：`improve-codebase-architecture`（Matt Pocock Skills）在本机未安装
> （`~/.agents/skills`、`~/.config`、仓库 `.claude/skills` 均无），故按「结构事实 → 证据 →
> 影响 → 最小修复」的等价只读方法执行。结论与 AGENTS.md 的分级（L0–L3）对齐。

---

## 0. 结论先行

- **不需要框架级架构迁移。** 现有主架构（LangGraph 路由式编排 + 同步快路径/异步耐久路径共享单图单 checkpoint + 副作用 ledger/HITL + 状态所有权分离）是自洽的，且 #75/#76/#80/#89 正在治理，**本轮不重复**。
- 真正影响可维护性/可靠性的是**局部耦合与重复**：图构建器跨模块访问私有成员、模式结果合并逻辑双份且语义已分叉、API 与 Worker 两套「初始状态 + 续跑」实现、安全风险判定有多条分叉实现、若干死代码/失效配置旋钮。
- 上述均为 **L0–L2** 的定点重构；唯一涉及 **L3** 的是「统一副作用/高风险判定」这一安全路径。均不需要新框架、新服务或新边界。

---

## 1. 当前架构与模块依赖

### 1.1 运行时两条入口、一条流水线

```mermaid
flowchart LR
  subgraph 同步快路径
    A1[POST /api/chat, /stream] --> A2[api/app.py::_run_graph_inner]
    A2 --> A3[thread_lock<br/>core/concurrency/distributed_lock]
    A3 --> A4[_pending_steps + ainvoke(None/state)]
  end
  subgraph 异步耐久路径
    B1[POST /api/runs] --> B2[AgentRun 落库 QUEUED]
    B2 --> B3[Celery worker]
    B3 --> B4[runtime/executor.py::execute_run]
    B4 --> B5[AgentRuntime.run<br/>runtime/bootstrap.py]
    B5 --> B6[invoke_graph_with_resume]
  end
  A4 --> G[ServiceContainer.graph_app<br/>core/graph_builder.py::build_graph]
  B6 --> G
  G --> S[(同一份 AgentState + 同一 checkpointer)]
```

- 图节点固定为：`check_cache → classify_query → {sequential|parallel|consultation|hierarchical|react} → human_approval_gate → quality_gate → (mode_upgrade_retry → human_approval_gate) → final_response`（`core/graph_builder.py:560-630`）。
- 五个模式标识是兼容保留；实现已收敛为 `RoutingMode` / `ParallelMode` / `SupervisorWorkersMode`（`collaboration/modes.py`），`SequentialMode=RoutingMode`、`ReActMode(RoutingMode)`。**这是已完成治理，不再提出。**

### 1.2 分层与依赖方向（实测）

- **模块级 import 环：0 个**（AST 分析 `core/ agents/ runtime/ collaboration/ tools/ api/ cache/ rag/ llm/ erp/ auth/ router/ integrations/` 等）。
- 存在**函数内延迟导入形成的运行期环**：`core/container.py:276`（函数内）`from core.graph_builder import build_graph` ↔ `core/graph_builder.py:26`（模块级）`from core.container import ServiceContainer`。模块级无环，但 `graph_builder` 在导入期强依赖容器具体类。
- 少量「core/agents → runtime」模块级边：`core.graph_builder → runtime.context`、`core.concurrency.distributed_lock → runtime.errors, runtime.thread_lock`、`agents.response_agent → runtime.context`。均为窄接口（ContextVar/锁/错误），属**可接受**，不建议为「层洁癖」拆改（见 §4）。

### 1.3 核心文件的真实职责面

| 文件 | 行数 | 承担职责（实测） |
|---|---|---|
| `core/container.py` | 1195 | 配置探测、LLM/Vision/Token、RAG 种子+BM25 重建、ERP 授权包装、工具注册、MCP 适配器生命周期+事务回滚、A2A 注册、缓存+后台清理任务、Prompt、Agents、Router、checkpoint 生命周期、建图、服务注册表、关闭 |
| `core/graph_builder.py` | 663 | 图节点闭包：直接读容器私有成员、编排、缓存、HITL、质量升级、handoff、终态标记 |
| `runtime/executor.py` | 1179 | Run 状态机、租约/fencing、失败分类、DLQ、审批恢复、事件发布 |
| `core/config.py` | ~92KB | 全量配置常量（多处以不同默认值重复读取同一环境变量） |

---

## 2. 已确认架构问题清单

> 每条：**证据（file:line）→ 实际影响 → 最小修复 → 风险 → 收益**。按建议处理顺序排列。
> 所有「不影响」或「已完成」的项目在 §5 单列，避免重复治理。

### A. 图构建器跨模块访问协作者私有成员（跨层耦合）

- **证据**：`core/graph_builder.py:108`（`c._init_router()`）、`:121`（`c.router._rule_classify_and_score(...)`）、`:296-297`/`:462-463`（`c._init_agents()`）、`:308-310`/`:415`/`:426`（`c.orchestrator._modes`）、`:411`（`c.response_agent._evaluate_quality(...)`）。这些成员在 `core/container.py`、`collaboration/orchestrator.py:86`、`agents/response_agent.py:345`、`router/query_router.py:303` 均为下划线私有。
- **影响**：容器/编排/路由的任何内部重命名或替换都会静默打断图；测试被迫 patch 私有成员（`tests/unit/test_handoff_graph.py:52`、`test_graph_quality_upgrade.py:67-68`、`test_collaboration_modes.py:836` 等），说明这是被固化下来的耦合，而非一次性取巧。模块级 `from core.container import ServiceContainer`（`graph_builder.py:26`）只用于类型注解，却造成导入期强依赖。
- **最小修复**：在 `ServiceContainer`/`Orchestrator`/`QueryRouter`/`ResponseAgent` 上各暴露一个稳定公开方法（如 `ensure_ready()`、`get_mode(name)`、`rule_classify_and_score()`、`evaluate_quality()`），图只调用公开 API；`ServiceContainer` 的导入改为 `TYPE_CHECKING` 或 Protocol。**不新增抽象层，只加薄公开转发**。
- **风险**：低（L1，纯重命名/转发 + 回归测试）。
- **收益**：解开图对 DI 内部实现的直接依赖，后续容器/编排改动不必再改图与测试。

### B. 「模式结果 → 图状态」合并逻辑双份且语义已分叉

- **证据**：`_execute_collaboration`（`core/graph_builder.py:338-354`）与 `_mode_upgrade_retry_node`（`:441-453`）各自把 7 个字段（`response/agents_used/tool_executions/pending_actions/erp_read_status/degraded_reason/collaboration_mode`）从 `mode.execute()` 结果抄进 state。已分叉：
  - `response`：前者 `result.get("response","")` 无条件写（空串会清空 state，`:338`）；后者真值判断 + 兜底文案 + 额外 `degraded_reason`（`:449-453`）。
  - `agents_used`：前者 `result.get("agents_used", [])`（存在但为 `None` 时写入 `None`，`:340`）；后者 `list(... or [])`（`:442`）。
  - 后者**无异常兜底**（`:434` 直接 await），前者有（`:322-335`）。
- **影响**：这正是历史上「模式返回值漏字段 → 高风险动作被静默丢弃」这一 P0 缺陷的同类土壤（见 `current-state.md` ReActMode 丢 `pending_actions`）。两处独立演进，任一处漏抄字段都会导致 HITL/回执丢失，且只在特定分支（质量升级）复现。
- **最小修复**：抽一个模块内私有函数 `_merge_mode_result(state, result, *, mode_name)`，两个节点都调用；空响应/异常兜底作为参数或该函数内统一策略。**不新增类/协议**。
- **风险**：低（L1，可用现有图回归覆盖：`tests/unit/test_graph_quality_upgrade.py`、`test_hitl_real_graph_gate.py`）。
- **收益**：消除一整类「字段漏传」缺陷，降低 HITL 误丢风险。

### C. API 快路径与 Worker 路径存在两套「初始状态 + 续跑」实现

- **证据**：
  - 初始状态两份：`api/app.py:178-194` 与 `runtime/bootstrap.py:271-287`，13–14 个键逐字相同；分叉点在 `episode_run_id`（api=`None`，`api/app.py:180`；worker=`get_current_run_id()`，`bootstrap.py:273`）与尾部 `multimodal_content` 块位置。
  - 续跑两份：api 用 `_pending_steps` + 手写分支 `ainvoke(None|state)`（`api/app.py:227-255`，含无 config 的 `AttributeError` 回退 `:253`）；worker 用 `invoke_graph_with_resume`（`runtime/bootstrap.py:124-}`，含 run 身份/`CheckpointEpisodeMismatch` 校验）。
- **影响**：两处都要记住「`ainvoke(None)` 才是续跑、`ainvoke(state)` 是重跑」这一实测语义（`api/app.py:211-216` 与 `bootstrap.py:136-141` 各写一遍）。任一处语义修改需双改；api 的 `to_thread(invoke)` 回退路径本身就是分叉证据。新字段（如 `retrieval_degraded`，见 J）极易只加在一侧。
- **最小修复**：把初始状态构造抽成单一工厂（如 `core/state.py::new_turn_state(...)`），两处调用；快路径续跑复用 `runtime.bootstrap` 的 resume 判定（`_pending_steps` 已是其薄包装）。保留各自不同的锁/工业准入策略（api 持锁、worker 由 executor 持锁）。
- **风险**：中（L2，触及同步快路径；需 `tests/unit/test_handoff_graph.py`、`tests/test_episode_checkpoint_ownership.py`、api 集成回归）。
- **收益**：状态 schema 与续跑语义单一来源，杜绝「一侧加字段、另一侧丢」。

### D. `ServiceContainer` 是职责过载的组装根（god-object）

- **证据**：`core/container.py` 1195 行、16 个 `_init_*/_build/close` 方法（`:269-1121`），横跨 LLM、RAG+BM25、ERP 授权、工具注册、**MCP 适配器事务回滚**（`:664-812`，subtle 生命周期代码）、A2A、缓存+后台任务、Prompt、Agents、Router、checkpoint、建图、服务注册表、关闭。
- **影响**：单片高爆炸半径；MCP 回滚这种高风险逻辑埋在 DI 容器里，难以单独测试；`_init_rag_and_tools`（`:521-662`）同时做种子、BM25、ERP tools、A2A、MCP 五件事。
- **最小修复（分阶段，非重写）**：把内聚的初始化搬成模块级工厂函数（如 `core/bootstrap/rag.py`、`core/bootstrap/mcp.py`、`core/bootstrap/agents.py`），容器只保留「顺序 + 装配 + 生命周期」。**不新增运行期边界、不新增抽象基类**，只是文件拆分。
- **风险**：中（L2；建议只在确有改动需求时按域逐个搬，禁止一次性大挪）。
- **收益**：评审单元变小，MCP/BM25 等高风险生命周期可独立测试。
- **说明**：这条**不建议因行数多就做**；仅作为「下次触碰 MCP/RAG 时顺带抽」的候选。见 §6。

### E. 副作用/高风险判定存在多条分叉实现（安全路径，最需注意）

- **证据**：canonical 为 `core/hitl/risk.py:74-133`（`classify_risk`/`requires_approval`）。在此之上出现独立谓词：
  - `core/hitl/gate.py:63`（`should_propose_approval`）、`:112`（`is_ungoverned_side_effect`）；
  - `agents/base_agent.py:82`（`_should_gate_tool`）、`:176`（`_is_durable_side_effect`）、`base_agent.py:947`（内联裸判 `is_side_effect(...) is True`）；
  - `tools/tool_registry.py:441`（`_ungoverned_side_effect_refusal`）；
  - `evaluation/agent_eval/harness.py:839-844`（整条流水线自实现）；
  - `core/standalone_agent_loop.py:16-36`（另一套 `side_effect/high_risk` 布尔模型）。
  - **语义分叉实例**：`gate.is_ungoverned_side_effect` 在异常时返回 `True`（拒写，`gate.py:144-146`），而 `base_agent._is_durable_side_effect` 在异常时返回 `False`（不视为耐久写，`base_agent.py:179-183`）。
- **影响**：这是「该不该审批 / 该不该拒写」的安全判定，分叉即安全语义可能不一致；同一工具在不同入口可能得到不同治理结论。
- **最小修复**：把「是否耐久副作用」「是否需审批」收敛为 `core/hitl/risk.py` 的单一谓词，`base_agent`/`tool_registry` 改调用；`evaluation` 侧如刻意隔离依赖，则加注释与契约测试锁定「镜像一致」，而非静默漂移。`standalone_agent_loop` 明确标注「未接线参考实现」或删除。
- **风险**：中（L3，安全/审批路径；需 `tests/unit/test_hitl_*`、`test_tool_execution_reliability.py`、真实图闸门回归）。
- **收益**：安全判定单一真相源，杜绝入口间不一致。

### F. 异常分类与退避公式重复（4 套分类器、4 套退避）

- **证据**：canonical `runtime/errors.py:127-166` + `runtime/retry.py:19-36`。独立实现：
  - `agents/base_agent.py:371-408`（`process_with_retry`：仅 `ConnectionError/TimeoutError/OSError` 为 transient，**所有 `httpx.HTTPStatusError` 判 permanent**，与 `runtime/errors.py:150-155` 把 429/5xx 判 transient 相悖；且 `RETRY_MAX_DELAY=10` 于 `base_agent.py:58`，而 `core/config.py:363` 默认 30）。
  - `llm/client.py`（httpx 专用，自带退避 `:170-177`）；`erp/kingdee_real_adapter.py:42-68`（`Exception` 全重试、无 cap）；`core/standalone_agent_loop.py:180`（仅读重试、写不重试）。
- **影响**：Agent 内部重试与 Run 级重试采用不同「可重试」定义；一次 5xx 可能在内部被判 permanent 而不让 Run 级重试；退避基线上限不一致。
- **最小修复**：`base_agent.process_with_retry` 改用 `runtime.errors.is_retryable/classify_exception` 与 `runtime.retry.compute_backoff`，或**显式注释**「Agent 内层策略有意不同于 Run 层」并加契约测试；ERP/LLM 适配器保留传输层专属退避但复用 cap 常量。
- **风险**：中（L2，行为变化；需 `test_tool_execution_reliability.py` 与 runtime 故障用例）。
- **收益**：重试语义一致、可解释。

### G. 死代码 / 失效兼容 shim / 无效配置旋钮

- **证据（已双向 grep 验证无 live 源码引用）**：
  - 死模块：`core/tool_result_summary.py`（整模块从未被导入）。
  - 死方法：`runtime/run_service.py:923::resume_after_approval`、`core/protocols.py:159::get_tools_for_llm`、`core/protocols.py:188::get_context_messages`（协议声明无实现）、`core/session/session_manager.py:1131-1167` 的 8 个 `*_sync` 包装（仅测试用）、`rag/knowledge_base.py:8` 与 `rag/__init__.py:6` 重复定义 `CosmeticsKnowledgeBase`。
  - 失效配置：`core/config.py:318-326` 的 `CACHE_L1_MAX/CACHE_L2_MAX/CACHE_TTL/CACHE_SEMANTIC_THRESHOLD_SHORT/LONG` 均无源码消费（`CACHE_L2_MAX` 全仓 0 引用）；`core/container.py:1079` 的 `_services["ab_tester"]` 无读者。
  - RAG 兼容 shim `QdrantKnowledgeBase.query/search/query_multiple`（`rag/qdrant_knowledge_base.py:513/530/554`）仅 `scripts/` 与测试引用，业务不得调用（已有测试反向锁定）。
- **影响**：协议里声明了不存在的接口、配置面板上拧了没反应的旋钮，误导维护者与运维；扩大攻击/理解面。
- **最小修复**：删除无引用死模块/死方法/失效配置；`*_sync` 包装如无外部消费者则删；保留确有 checkpoint/导入兼容需要的别名并在注释标「保留原因 + 移除条件」。
- **风险**：低（L0/L1）。
- **收益**：缩小表面、消除无效开关。

### H. 配置重复读取 / 硬编码维度漂移

- **证据**：`DEV_MODE` 两次读取（`core/config.py:27` 与 `:664`）；`EMBEDDING_API_KEY` 两次（`:531` 与 `:1850`）；`EMBEDDING_DIM` 可配（`:539`）但在 `core/config.py:589`、`cache/response_cache.py:195`、`rag/qdrant_knowledge_base.py:82`、`rag/local_provider.py:139` 硬编码 1024；`CACHE_TTL_POLICY` 三份（`config.py:295`、`cache/cache_policy.py:96`、`cache/response_cache.py:183`）；`LOG_FORMAT` 默认值不一致（`core/logger.py:261` = `"text"`，`core/config.py:1705` = `""`）。`AGENT_RUN_DISPATCH` 在 `:802` 与 `:850` 各赋值一次（后者有意覆盖，注释已说明，但易误读）。
- **影响**：改 `EMBEDDING_DIM` 会让 Qdrant collection、缓存 L2、KB 校验、local provider 失配；`DEV_MODE`/`LOG_FORMAT` 双读易漂移。
- **最小修复**：`EMBEDDING_DIM` 单一来源并让其余处 import；`DEV_MODE` 保留一个常量；`LOG_FORMAT` 统一默认；`CACHE_TTL_POLICY` 引用单一来源。
- **风险**：低（L1）。
- **收益**：消除「改了没生效 / 改一处坏一处」。

### I. `AgentState` 未声明 `retrieval_degraded`，且模式层不透传（契约漏洞）

- **证据**：`agents/base_agent.py:614` 写入 `state["retrieval_degraded"]=True`，`core/outcome.py:238-239` 读取它；但它**不在** `core/state.py::AgentState`，且 `collaboration/modes.py` 的 `_read_path_signal`（`:27-38`）只搬 `erp_read_status/degraded_reason`，不搬 `retrieval_degraded`。另 `core/outcome.py:124` 读 `degradation_reason`，全仓无人写。
- **影响**：检索降级在模式边界被丢弃，`outcome` 可能永远判不出「检索降级」；与 architecture.md §5.1「未声明键不保证跨节点传播」的既有结论一致，属**真实潜隐缺陷**而非文档问题。
- **最小修复**：要么在 `AgentState` 声明并让 `_read_path_signal` 透传；要么删除 `outcome.py` 的读取。二选一并加回归。
- **风险**：低（L1）。
- **收益**：outcome 判定与状态契约自洽。

### J. Redis 客户端构造分散（14 处）

- **证据**：`core/container.py:179-192`、`:150-177`、`core/tool_result_cache.py:142`、`core/tool_result_store.py:108`、`core/session/session_manager.py:545`、`runtime/events.py:108`、`runtime/thread_lock.py:152`、`core/token_quota.py:127/176`、`api/middleware/__init__.py:29`、`core/concurrency/fast_path_admission.py:89`、`core/session/ownership.py:30`（每次新建、无池）、`api/routes/runs.py:284`（无超时）、`auth/service.py:50`（自带默认 URL）。
- **影响**：超时/失败策略不一致（部分无 `socket_timeout`），无统一连接池，`ownership.py` 每调用新建连接。
- **最小修复**：加一个薄工厂（如 `core/redis.py::build_client(kind=...)`），各点复用；保留异步/同步两类。
- **风险**：低（L1/L2）。
- **收益**：超时与失败策略一致、减少连接泄漏面。

### K. 仓库卫生（非架构缺陷，但影响审计与工具）

- `.worktrees/memory-resource-governance-20261127/` 是**嵌在仓库内**的 git worktree（已被 `.gitignore` 忽略），全量 grep/AST 扫描会命中重复代码，易造成误判或误改。
- 本地存在 90+ 分支、多个 `preserve/*` 历史分支（AGENTS.md 已有清理规程）。
- **建议**：把 worktree 移到仓库外部；分支清理按 AGENTS.md 流程执行。**属治理动作，非代码重构。**

---

## 3. 建议保留的现有设计（不要动）

1. **Hybrid：快路径 inline + 长任务 durable，共享同一份图与同一 checkpointer**（`architecture.md §2`）。
2. **`AgentState` 单一 TypedDict 定义**（`core/state.py`）——保留「单一定义点」，问题 I 只是要把字段补全。
3. **四类状态所有权分离**：checkpoint / session / response cache / tool-result store（`architecture.md §7`）。
4. **生产 fail-closed**：checkpoint/session 初始化失败拒绝回退 MemorySaver/内存（`core/container.py:341-360`、`:87-99`）。
5. **`runtime/statuses.py::ALLOWED_TRANSITIONS` 作为 Run 状态机唯一真相源**（含 `ADMINISTRATIVE_TRANSITIONS`）。
6. **副作用 ledger（内容寻址 `build_replay_stable_operation_key`）+ HITL 闸门 + owner CAS + fencing** 组合治理（`architecture.md §6`）。
7. **协作模式已收敛**：`RoutingMode/ParallelMode/SupervisorWorkersMode` 三实现 + 兼容标识；`SequentialMode` 只是别名。**不要再拆回五个实现。**
8. **延迟/局部导入重依赖**（MCP、`langgraph.types.Command` 等）——这是有意的可用性/启动权衡，不要为「纯模块图」而改回顶层导入。
9. **`runtime/errors.py` 作为规范错误分类器**——保留，并把 §F 的其它实现向其收敛（而不是反过来）。
10. **当前 0 个模块级 import 环**——保持。

---

## 4. 明确判定为「无需处理」的观察（避免过度治理）

- `core/agents → runtime.context` 等窄依赖：不是环、不放大爆炸半径，属「runtime 是最底层执行上下文」的合理方向。**不建议**为此做层迁移。
- API 持锁抛 `ThreadBusyError(409)`、Worker 失败则 `defer` 重排（`core/concurrency/distributed_lock.py:102-180` vs `runtime/executor.py:310-343`）：**两种 busy 策略是有意不同**，不是缺陷；只可抽共享的 acquire 底层，保留各自策略。
- `core/graph_builder.py:26` 的容器导入：改为 `TYPE_CHECKING` 即可（并入问题 A），不必拆除。
- `ServiceContainer` 行数本身：**不作为重写理由**（遵循用户约束与 AGENTS.md）。

---

## 5. 已有治理成果（本轮不重复提出）

- **#75/#76**：三类执行实现收敛、五种兼容标识、ReAct 执行策略、ResponseAgent 确定性后处理的裁决 —— 已合并，**不再提「合并/裁剪协作模式」**。
- **#80**：生产在线图禁用生成式响应缓存、缓存资格门禁 —— 已完成，**不再提缓存重设计**。
- **#89**：丢失副作用回执窗口测试 —— 已完成。
- **DB reliability**（当前分支 `fix/database-reliability-governance`，`cdecf02`/`bcf4aa6`）：DSN 校验与连接池边界 —— 进行中，**不再提连接池治理**。
- **#87 MCP/A2A 默认接入、#93 工业 provider 准入（DRAFT）、#94 Agent Eval V2（OPEN）** —— 进行中，不介入、不重复。

---

## 6. 按收益与风险排序的候选重构任务

| # | 任务 | 收益 | 风险/级别 | 依赖 | 建议 |
|---|---|---|---|---|---|
| B | 统一「模式结果→图状态」合并函数 | 高（封死字段漏传/HITL 误丢类缺陷） | 低 L1 | 无 | **优先** |
| E | 收敛副作用/高风险判定为单一谓词 | 高（安全语义一致） | 中 L3 | 需安全回归 | **优先** |
| G+H | 死代码/失效配置清理 + 配置单一来源 | 中（缩小面、消除无效旋钮） | 低 L0/L1 | 无 | **优先** |
| A | 图构建器改用公开 API、去私有访问 | 中高（解耦 DI 内部） | 低 L1 | 无 | 次优先 |
| C | 抽统一初始状态工厂 + 复用续跑判定 | 中高（双入口单一语义） | 中 L2 | A 完成后更顺 | 次优先 |
| I | `retrieval_degraded` 声明并透传（或删读） | 中（outcome 正确） | 低 L1 | 无 | 次优先 |
| F | 异常分类/退避向 `runtime/errors.py` 收敛 | 中（重试一致） | 中 L2 | 安全回归 | 观察后做 |
| D | 按域把 ServiceContainer 初始化抽成工厂 | 中（可测性） | 中 L2 | 触碰 MCP/RAG 时顺带 | 有条件 |
| J | 统一 Redis 客户端工厂 | 低中（一致性） | 低 L1 | 无 | 可延后 |
| K | worktree 移出仓库 / 分支清理 | 低（工具卫生） | 低 | 治理流程 | 可延后 |

---

## 7. 最多三个优先执行任务（建议人工择一/多）

1. **B — 单点合并模式结果（L1）**：新增 `_merge_mode_result(state, result, *, mode_name)`，替换 `core/graph_builder.py:338-354` 与 `:441-453`；以 `tests/unit/test_graph_quality_upgrade.py`、`tests/unit/test_hitl_real_graph_gate.py` 保证 `pending_actions/tool_executions` 不丢。**直接加固既有 P0 防线。**
2. **E — 统一副作用/高风险判定（L3，需专门回归）**：将 `agents/base_agent.py:176-186` 与 `core/hitl/gate.py:112-146` 的「耐久副作用」谓词收敛到 `core/hitl/risk.py`，消除异常时 `True`/`False` 相反语义；`tool_registry`/`base_agent` 调用同一实现；`evaluation` 侧加一致性契约测试或显式标注镜像。
3. **G+H — 低风险卫生清理（L0/L1）**：删除已验证无引用的死模块/方法/失效配置（`tool_result_summary.py`、协议中无实现的 `get_tools_for_llm/get_context_messages`、`*_sync` 包装若无外部消费者、`CACHE_L2_MAX` 等），并把 `EMBEDDING_DIM`/`DEV_MODE`/`LOG_FORMAT` 收敛为单一来源。

> 说明：任务 A/C 价值同样高，但 C 会影响同步快路径，建议在 B 落地、A 完成公开 API 后再做，以缩小单次改动面。

---

## 8. 是否需要进一步架构迁移：**否**

- **结论**：不需要框架、服务或边界层面的架构迁移。当前主架构与 #75 的「架构决策冻结」一致，剩余问题是**局部重构与卫生**（L0–L2），外加一条安全语义收敛（L3，内部重构）。
- **不应做**：引入新 Agent 框架/新编排模式/新远端边界；把协作模式拆回多实现；为「目录整齐」重写容器；把响应缓存重新设为在线默认。
- **应做**：按 §7 的前三项定点治理，每项同 PR 更新对应 current 文档与回归；遵守 AGENTS.md 的 L0–L3 验证分级与「同 SHA CI」要求。
- **停止点**：本报告完成即停，等待人工从 §6/§7 选择要执行的任务；本轮不修改业务代码。

---

### 附：主要证据索引

- 图与耦合：`core/graph_builder.py:26,108,121,296-310,338-354,411-453,462-463,560-630`
- 容器职责：`core/container.py:87-99,269,341-360,521-662,664-812,901-1017,1121-1195`
- 编排/模式：`collaboration/orchestrator.py:86-92,125-204`；`collaboration/modes.py:27-38,129-192,195-305,308-480,529-557`
- 双入口：`api/app.py:135-255`；`runtime/bootstrap.py:104-200,243-303`
- 安全判定分叉：`core/hitl/risk.py:74-133`；`core/hitl/gate.py:63-146`；`agents/base_agent.py:82,176-186,947`；`tools/tool_registry.py:441-464`；`evaluation/agent_eval/harness.py:839-844`
- 错误/退避：`runtime/errors.py:127-166`；`runtime/retry.py:19-36`；`agents/base_agent.py:55-58,371-408`；`llm/client.py:170-177,320-469`；`erp/kingdee_real_adapter.py:42-68`
- 状态契约：`core/state.py`（全）；`core/outcome.py:124,238-239`；`agents/base_agent.py:613-614`
- 配置：`core/config.py:27,318-326,531,539,589,664,802,850,1705,1850`；`cache/cache_policy.py:93-104`；`cache/response_cache.py:183-195`；`rag/local_provider.py:139`；`rag/qdrant_knowledge_base.py:82`
- 死代码/兼容：`core/tool_result_summary.py`；`core/protocols.py:159,188`；`runtime/run_service.py:923`；`core/session/session_manager.py:1131-1167`；`rag/knowledge_base.py:8`；`rag/__init__.py:6`；`rag/qdrant_knowledge_base.py:513,530,554`
- 模块环分析：AST 脚本结果 —— 模块级环 0；运行期延迟环 `container ↔ graph_builder`。

---

## 定向重构回执（2026-11-30，基于本报告 §7）

分支 `refactor/arch-convergence-20261130`（基于 `origin/main` `ce418cbd`），独立提交：

| Task | 提交 | 变更 | 回归 |
|---|---|---|---|
| Task 1 模式结果合并 | `1df1f06` | `core/graph_builder.py::_merge_mode_result` 成为唯一合并入口；两节点语义分叉（`agents_used=None`、retry 无异常兜底、空响应策略）收敛为显式参数 | `test_graph_quality_upgrade.py`（+`TestMergeModeResultContract`）、`test_hitl_real_graph_gate.py` |
| Task 2 风险判定收敛 | `9e1c324` | `core/hitl/gate.py` 新增 `has_durable_run_context` / `declared_side_effect(unknown=)`；审批、无治理拒绝、写失败传播共用原语但保留各自处置；`is_ungoverned_side_effect` 对未知分类改为 fail-closed 拒绝 | `test_hitl_fail_closed.py`（+`TestUnifiedRiskPrimitives`）、`test_hitl_gate.py`、`test_realtime_write_boundary.py`、`test_side_effect_*`、`security/test_agent_adversarial.py` |
| Task 3 状态/配置治理 | `9f3f6bd` | `retrieval_degraded` 声明+透传；`core/state.py::build_initial_state` 统一双入口初始状态；`DEV_MODE` 单一解析；`EMBEDDING_DIM` 成为 collection/cache/KB 维度权威；删除未写入的 `degradation_reason` | `test_outcome_contract.py`（+`TestStateContract`）、`test_erp_read_contract.py`、`test_api_routes.py`、`test_app_factory.py`、`test_doc_consistency.py` |
| 格式 | `16cc392` | `ruff format` | `make lint`（ruff check + format --check）通过 |

**保留未做（登记为剩余技术债，低收益）**：
- `core/tool_result_summary.py` 经复核是 `docs/design/context-engineering.md` 记录的可选 seam，**不删除**。
- `evaluation/agent_eval/harness.py:839` 的判定镜像未合并（避免触碰进行中的 Agent Eval V2 / PR #94），继续保留「镜像 + 契约测试」。
- `ServiceContainer` 按域拆分（§6 D）、异常分类向 `runtime/errors.py` 收敛（§6 F）、统一 Redis 工厂（§6 J）留待后续，不在本轮扩大范围。
- 失效配置常量（`CACHE_L2_MAX` / `CACHE_SEMANTIC_THRESHOLD_*`）未删：`.env.example` 与 compose 仍引用，删除需同步更新部署模板并过 `audit_doc_consistency`，属 L0 文档联动，单独处理。
