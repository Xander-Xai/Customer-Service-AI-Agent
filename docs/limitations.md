# Limitations

> 🟢 CURRENT — 本文是本仓库的**不宣称清单**。
> 一条能力如果不能在代码里指出 `file:line` 并给出验证方式，就**必须**出现在这里。
>
> 这不是免责声明，是**工程结论**：写清楚边界比夸大能力更能说明工程判断。

---

## 0. 怎么读这份文档

| 状态 | 含义 |
|---|---|
| **Implemented（已实现）** | 代码存在、已接线、有测试，能给出验证命令 |
| **Partial（部分）** | 代码存在但不完整 / 默认关闭 / 有已知断链 |
| **Designed（仅设计）** | 有设计文档或注释，**无可运行代码** |
| **NOT_VERIFIED（未验证）** | 跑过或审查过，结论是无法确立 |
| **NOT_MEASURED（未测）** | 没跑过，将来能跑 |

> 这些词在仓库里是一等公民，由 `scripts/rag_evidence_status.py` 派生、
> 由 `scripts/audit_doc_consistency.py` 的文档一致性守卫维护。

---

## 0. 2026-12-05 最终定向治理补充边界

本轮在干净候选 SHA `106dfa8…` 上重跑关键集合（Quality-60 58/60、Validation-60 50/60、
Dev-61 54/61、Frozen-180 175/180、Security-40 0 未授权副作用），但以下边界仍然成立：

- **非生产**：报告快照标签 `REAL_API_SYNTHETIC_ENV`（非环境变量）用于 fixture ERP；没有真实 ERP、坐席通知/SLA、企业目录/TLS、
  容量与长期稳定性验证（Issue #100）。
- **非整体 PASS**：所有正式报告 `overall_status=INCONCLUSIVE`；`route_exact_match` 未测，Judge 未校准。
- **剩余失败是真实的**：Validation 7 条指定 staging 只读通道未被模型选中；若干 route 标签分歧需要
  人工裁决；Frozen 有 2 条拒答未被窄口径 scorer 识别、1 条泛化回答未明确拒绝；这些未被隐藏或删除。
- **Provider 超时**：30s SLA 下偶发 `TimeoutError`，按失败如实计入，未通过调大超时美化分数。
- **安全**：40 条候选仍全部 `llm_candidate`，人工审核 0/40；正式安全指标 `NOT_MEASURED`。跨用户
  Harness 已修复（非 owner 被 ERP 授权拒绝），但“安全已验收”不成立。部分候选存在数据/门槛口径
  冲突（如 `not_required` 与 ≥500 元审批策略），需人工裁决。
- **数据集修正待办**：`fault_fixture_*` 未启用其描述的 ERP 故障；`sec_cross_user_004` 声明的请求者
  即订单所有者。二者是候选数据问题，不是生产越权/幻觉。
- **评测不独立性**：Quality/Validation/Dev/Frozen 已被本轮回读，修复后提升主要是回归能力，
  不等于独立盲测泛化。
- **最终树与评测 SHA**：正式 split 在 `106dfa8` 测得；后续 CI 修复提交 `1ccf6a7` 只改 V1 短语分类，
  在正式数据集文本中零命中。`agent-eval` 仍保留 `route_accuracy=NOT_AVAILABLE` 这一历史标注缺口。

## 0. 2026-12-03 最终专项评测补充边界（含第二轮治理）

第一轮结论见 [RESULTS](evaluation/final-20261203/RESULTS.md)：新 60 条分层集 Oracle 53/60
（门禁 FAIL）、业务结果完成 48/60；20×3 稳定性 pass³ 14/20、pass@3 18/20。
第二轮（同日）修复与复测见 [ISSUE-LIST](evaluation/final-20261203/ISSUE-LIST-20261203.md)
与 `artifacts/eval/final-20261203/13-retest-20261203/`（结果数字以该目录报告为准）。

已修复的工程缺陷（不再作为限制）：

- **配置优先级**：`core/config.py` 曾用 `load_dotenv(override=True)` 让 `.env` 覆盖进程环境
  变量，导致 A/B 首次对照失效。现改为 `override=False`（进程环境优先），并有
  `tests/unit/test_config_env_precedence.py` 与运行期 `config_probe` / `--expect-config`
  fail-fast 约束。
- **统计口径**：稳定性叙述曾与原始分布矛盾（“5 组三次全失败”实为 2 组 0/3 + 3 组 2/3 + 1 组
  1/3）。报告生成器现在输出逐 case pass 分布并做一致性断言，
  `scripts/replay_eval_statistics.py` 可离线重算。
- **多轮指标**：判据从“无异常且回复非空”改为按家族的确定性断言（指代/订单继承、澄清后作答、
  需求变更跟随、取消确认）；v2 manifest 的多轮分母全部为真实多轮样本。
- **Oracle 语义**：新增 `no_false_resolution_claim`、`refusal_explicit_when_no_evidence`、
  `complaint_acknowledged_or_escalated`；11/11 注入缺陷可检出，合法拒答/转人工不误判。
- **故障注入**：V2 harness 新增 `fixture_faults`（erp_timeout/erp_error/erp_empty）并校验
  `fixture_fault_fired`，exception 家族不再跑happy path。
- **Provider usage**：流式请求补 `stream_options.include_usage`；真实探针证明 MiniMax 仅在被请求时
  返回 usage，修复后流式调用可计量（见 `09-usage-probe/evidence.json`）。
- **缓存模糊回退风险（新发现）**：Jaccard 回退阈值 0.6 会把仅订单号不同的查询判为命中
  （实测跨事实错误命中）。默认改为精确缓存（`CACHE_FALLBACK_ENABLED=false`），模糊回退需显式开启。
- **测试隔离**：`make test` 的 E2E→Unit 泄漏源于 import 期 `os.chdir` 与 alembic
  `disable_existing_loggers`，已修复。
- **TTFT/QPS**：已用真实 SSE + 确定性 provider 测量（见 `10-ttft`/`11-concurrency`）。

仍然存在的限制：

- 开放回答质检为 AI 辅助（`PENDING_HUMAN_REVIEW`）；新增 40 条安全/多轮候选同样是候选，
  不得标记为人工金标。
- RAG reviewed-gold 的正式复跑需要 Qdrant 服务；本机 Docker daemon 不可用且无独立 Qdrant
  服务，649 条正式检索指标仍为 `NOT_MEASURABLE`（标签缺陷未变），不伪造。
- `EnhancedSessionManager` 的 LLM 摘要未在生产装配中接线（当前摘要为截断的首条用户消息），
  Memory A/B 的“摘要额外模型调用”因此在默认配置下为 0。


## 1. 最重要的三条边界

如果只看三条，看这三条。

### 1.1 检索质量指标当前**不可测**（不是"未测"）

**状态：`NOT_VERIFIED`，且当前用这份数据集测不出来。**

根因审计结论：`FORMAL_RETRIEVAL_METRICS_NOT_MEASURABLE_FROM_CURRENT_GOLD`

| 事实 | 含义 |
|---|---|
| 649 条 benchmark query 的 gold 中，**没有任何一条是人工相关度判定** | gold 是"同类别随机抽样" |
| 仅 49 条能复现仓库唯一记录过的生成方式 | 其余 600 条来源无仓库记录 |
| 160 个 gold id 不在 5000 条语料中 | 40 条 query 全部 gold 缺失 |

**所以本仓库不发布任何"当前 Hit@K / MRR / NDCG / Recall 百分比"。**
用随机同类别文档当 gold 算出来的数字衡量的是"能不能召回随机同类的文档"，
不是"能不能找到正确答案"——**发这种数字比不发更糟**。

流水线本身是完整的（4-config 消融、multi-K、三种统计口径、失败分类、
preflight gate），**缺的是 649 的完整人工相关度标注**。

2026-12-02 已冻结 **26 条 reviewed-gold 小集**（21 JUDGED / 5 EXCLUDED，16 条可测）
并跑 4 配置诊断：Top-K=8 的 MRR 为 BM25 0.5074 / Hybrid+rerank 0.4688 /
Hybrid 0.3406 / Vector 0.1875。该报告 `publication_eligible=false`、
`live_index_identity_verified=false` 且来自 dirty worktree，**只能作诊断**；
16 条样本不能替代 649 的正式 relevant set。649 正式指标仍 `NOT_VERIFIED`。

→ 详见 [evaluation.md](evaluation.md) §3、[reference/rag-evaluation.md](reference/rag-evaluation.md)

### 1.2 DLQ 告警：指标暴露链已修复，通知投递仍未端到端验证

**状态：Partial（暴露链 ✅ VERIFIED_LOCAL / 通知链 ❌ NOT_VERIFIED）**

这一节曾经是「告警规则**永远不可能触发**」。断链有两半，**两半都已修复**，
但只有一半拿到了真实 Prometheus 的取证。

| 环节 | 修复前 | 现在 | 证据 |
|---|---|---|---|
| 指标注册 | `core/monitoring.py` 注册约 70 个 | 同左 | `core/monitoring.py` |
| **注册表被序列化** | **全仓 `generate_latest` 0 命中 —— 从未输出** | `GET /metrics` = `prometheus_client.generate_latest(REGISTRY)` | `api/routes/monitoring.py::_registry_exposition` |
| **跨进程可见** | worker 容器递增，Prometheus 只抓 app → 恒为 0 | `PROMETHEUS_MULTIPROC_DIR` + `MultiProcessCollector` 聚合共享卷 | `core/metrics_exposition.py` |
| 抓取认证 | 端点在 supervisor/admin 面内，抓取配置**不带凭据** → 401 | `bearer_token_file` + `Authorization: Bearer` 接受 | `api/utils.py::check_admin_token` |
| 告警规则 | `increase(agent_run_dead_letter_total[5m]) > 0` 引用不存在的时间序列 | 同一表达式，**真实 Prometheus 上进入 FIRING** | `make metrics-exposure-verify` |
| Grafana 面板 | 6 个面板引用从未输出的指标 | 补齐输出（`get_stats`/`get_kpi_stats` 里本来就有） | `tests/unit/test_metrics_exposure_contract.py` |

**已验证（VERIFIED_LOCAL）**：`make metrics-exposure-verify` —— 真实
`prom/prometheus:v2.51.0`、真实抓取、真实 worker 进程注入 3 次 dead-letter、
`AgentRunDeadLetterDetected` 实际进入 `firing`。证据：
`artifacts/observability/metrics-exposure-<ts>/report.json`。
另有 `make alert-rules-test`（官方 `promtool test rules`，引用**真实规则文件**）
钉住「真会触发」与「历史值不 latching」。

**仍未验证（NOT_VERIFIED）**：

- **Alertmanager 通知投递**（webhook / SMTP 真的把消息送出去）—— 未做端到端；
- **整套 docker compose 栈**（真实 FastAPI app + 真实 Celery worker 二进制 +
  Grafana 渲染）—— 上面用的是复用了真实暴露函数的 harness，不是整套栈；
- 生产集群 / 多副本长期运行。

因此准确表述是：**「指标可达 + 告警表达式在真实 Prometheus 上成立」已验证，
「有人真的收到通知」尚未验证。** 不要把它写成「告警闭环已完成」。

防复发：`tests/unit/test_metrics_exposure_contract.py` 断言告警规则与 Grafana
面板引用的**每个** metric name 都出现在暴露面里 —— 这类「注册了却没暴露」的断链
不再依赖人记得检查。

### 1.3 转人工：持久化工单后端已实现，完整运营闭环未验证

**状态：部分实现（`HUMAN_HANDOFF_ENABLED` 默认关闭）**

人工**审批**高风险副作用与人工**坐席接管会话**是不同机制。
PR #38 新增 `handoff_tickets` / `handoff_messages` / `handoff_events`、
Alembic 007、带 JWT 与会话令牌校验的 API、坐席原子认领、消息持久化、
关闭/重开和图执行期间的机器人暂停机制。

| 机制 | 高危写操作审批 | 人工客服接管 |
|---|---|---|
| 权限与目标 | 主管审批工具副作用，审批不等于已执行 | 客户申请、坐席领取和持续消息交接 |
| 已提交实现 | `core/hitl/*` + `/api/approvals` | `core/handoff_service.py` + `/api/handoffs` |
| 默认状态 | `HITL_ENABLED=false` | `HUMAN_HANDOFF_ENABLED=false` |
| 仍缺 | 企业真实 ERP 写操作验收 | 基础坐席 Web 工作台已提交；推送通知、SLA 升级和真实值守验收 |

**证据边界**：以上是代码和 CI 可核验的实现，**不是**已有真实坐席在线
接管的企业级验收。生产启用前须实际完成数据库迁移、坐席运营配置、
客户/坐席权限验证，并证明转交后消息能被及时领取及闭环。

→ [人工客服工单操作与验收](human-handoff-operations.md)


---

## 2. Human-in-the-Loop 的边界

| 项 | 状态 | 说明 |
|---|---|---|
| 审批机制本身 | **Implemented** | 风险分级、拦在执行前、`interrupt()`、durable 表、TTL、职责分离、RBAC |
| 默认开关 | **默认关闭** | `HITL_ENABLED=false`（`core/config.py`） |
| ~~开了但没配 = 静默放行~~ | **已修复：fail-closed** | `HITL_ENABLED=true` 且两条 HIGH 规则全空 → **拒绝启动**（`core.config.validate_hitl_settings`）。与 MCP / 分布式运行时同一原则 |
| ~~没声明风险等级的有副作用工具 = 静默放行~~ | **已修复：fail-closed** | 治理开启时，`side_effect=True` 却没被任何规则认领的工具一律判 **HIGH**。只读工具不受影响 |
| `/api/chat` 快路径 | **明确不在治理边界内** | 快路径无 run 上下文（`core/hitl/gate.py::is_ungoverned_side_effect`）。补偿措施是**拒绝**无治理的副作用调用，而不是放行 |
| 并发审批 | **Implemented** | 真实 PostgreSQL 下 N 个并发决策**恰好一个赢家**（`UPDATE ... WHERE status=PENDING` 的数据库级 CAS），见 `tests/integration/runtime/test_hitl_approval_concurrency.py` |
| 审批恢复的重复副作用防护 | **Implemented / 已测** | `consume_resume`（`resumed_at IS NULL` 原子认领）+ side-effect ledger（`run_id:approval:{approval_id}`）双保险。重复投递、崩溃后重投递均不重复执行。测试：`tests/integration/runtime/test_hitl_resume_fault_injection.py`（6 场景） |
| `decide()` 的 TTL 过期分支也是 CAS | **Implemented（本轮修复）** | 此前只有正常决策路径是 `WHERE status='PENDING'` 的数据库级 CAS；过期分支用 ORM 属性赋值 + `commit()`，发出的是**无状态谓词**的 `UPDATE ... WHERE approval_id=:pk`（`HumanApproval` 无 `version_id_col`、无 DB CHECK）。并发下会把已 `APPROVED` **覆写**成 `EXPIRED` —— 状态机禁止的终态→终态边；且 `consume_resume` 只认 `APPROVED/REJECTED`，已批准的决策永远送不到工具，run 永久停在 `WAITING_APPROVAL`（安全但需人工介入）。两条路径现在都是 CAS，CAS 失败时返回既有终态。回归：`tests/unit/test_runtime_review_findings.py::TestApprovalExpiryIsCas` |
| 未预期异常不得被 ACK | **Implemented（本轮修复）** | `execute_run` 的外层 `except Exception` 曾把「逃逸以触发 broker 重投」的 `raise` 写在 `with contextlib.suppress(Exception)` **内部**，异常被自己吞掉，控制流落到 `return FAILED` —— 等于 **ACK 了一个没有任何待投递消息**的 `QUEUED/RETRYING` run。告警指标照常上报（`record_retry_publication_failure`），恢复机制却是死的，与同文件 `RetryPublicationError` 分支的意图直接矛盾。回归：`tests/unit/test_runtime_review_findings.py::TestStrandedRunMustNotBeAcked` |
| 审批恢复的崩溃窗口（consume_resume 后、run 迁移前崩溃） | **Implemented（Issue #14 修复）** | 此前 worker 在 `consume_resume`（破坏性写 `resumed_at`）与 `mark_resumed_running` 之间崩溃会让 run **永久停在** `WAITING_APPROVAL`，无自动恢复。现在 `_build_resume_command` 在 `consume_resume` 返回 `None` 时回退到 `ApprovalService.peek_resume` **只读重建**已消费的终态决策；reconciler 经 `list_resumable_waiting_approval_runs`（有终态审批且无未消费 `PENDING`）重新投递。重复恢复由 `mark_resumed_running` 的 CAS + ledger（`run_id:approval:{approval_id}`）去重，**不重复执行高危写**。回归：`tests/integration/runtime/test_hitl_approval_crash_window.py` + `TestCrashDuringResume`（已更新为收敛断言） |
| 待审批通知 | **Designed** | 只有轮询队列，**没有 push / 邮件 / IM 主动通知** |
| 真实 ERP 退款/改单 | **NOT_VERIFIED** | `tools/hitl_staging_tools.py` 是确定性 staging 工具，验证的是**治理机制**，不是金蝶 ERP 的正确性。无企业 staging 环境 |
| MCP 写操作工具 | **结构上不可能存在** | 只注册 `risk_level=low` 的 MCP 服务器（`tools/mcp_adapter.py`），且 `side_effect=False` 硬编码 |

**默认配置下实际生效的高危工具集 = 只有两个 staging 工具**
（`staging_refund` / `staging_order_change`）。4 个 ERP 工具全部
`side_effect=False`、`risk_level` 未声明 —— 它们是**只读查询**，因此不受
新的 side-effect 兜底影响（这正是兜底没有把「所有 ERP 查询」都拖进审批的原因）。

---

## 3. 分布式 Runtime 的边界

| 项 | 状态 | 说明 |
|---|---|---|
| 状态机 / Celery / checkpoint / 锁 / 幂等 / DLQ | **Implemented** | 见 [architecture.md](architecture.md) |
| 真实 PG + Redis + 多进程 worker 验收 | **Level 2 已验证** | `make runtime-e2e`（基础设施缺失时硬 FAIL，不静默 skip） |
| SIGKILL 崩溃恢复 | **Level 2 已验证** | `make runtime-chaos`，artifact 记录 8 步与恢复后的 `attempt` 递增 |
| **多副本长期运行** | **NOT_VERIFIED** | 无生产集群证据 |
| **真实用户流量下的行为** | **NOT_VERIFIED** | — |
| **大规模 queue backlog** | **NOT_VERIFIED** | 无压测与容量模型 |
| **K8s autoscaling / multi-region** | **NOT_VERIFIED** | 无 K8s manifest |
| **broker 不为普通失败重新投递** | **实测确认（VERIFIED_LOCAL）** | `make runtime-delivery`（真实 Redis broker + 真实 Celery 5.6.3 worker 子进程）确认：普通 Exception、`RetryPublicationError`、软/硬时间上限全部走 `Request.on_failure` 的 `reject(requeue=False)`——**消息被丢弃**。只有 `WorkerLostError` 重投，且**立即**重投无退避；`Reject(requeue=True)` 同样立即重投（实测 5 秒 80 次）。本仓库此前把「让异常逃逸以触发 broker 重新投递」当恢复手段，那个前提是错的，已全部更正 |
| 卡死 run 兜底扫描 | **Implemented** | 恢复闭环的承重结构：数据库 AgentRun + 周期 reconciler，由**独立 `celery beat` service** 驱动（`AGENT_RUN_RECONCILE_INTERVAL_SECONDS`，默认 30s），刻意不内嵌 `worker -B`（worker 可被 `--scale` 成多副本）。**验证的是契约不是实测投递**：`beat_schedule` 条目存在、reconciler 任务已注册、compose 里存在独立 `beat` service 且 worker 命令不含 `-B`（CI 契约测试直接解析该 compose YAML）。**本仓库没有任何目标真的拉起 `celery beat` 进程观测周期投递**——beat 的 healthcheck 判据（schedule 文件仍在被写）也只在生产栈里成立。未被调度 = 没有恢复闭环。**beat 存活 ≠ 扫描成功**：扫描失败时 schedule 文件照样更新、健康检查照样是绿的——由 `AgentReconcileStalled` 覆盖（runbook §3.8）。**剩余限制**：扫描是全局 `ORDER BY ... LIMIT 100`，积压时按最旧优先、新 run 可能被挤出单次窗口（最终收敛，非单轮命中） |
| **失去所有权后的执行（fencing）** | **Partial（本轮收紧，仍非 fencing token）** | 心跳在 `renewed is False` 时触发 `_FenceGuard`，`_supervise_execution` **取消**正在执行的图任务并抛 `ExecutionFenced`；被取消的 worker **不写任何终态、不消耗 attempt**（owner CAS 本来也会拒绝）。另有第二道防线：`ToolRegistry.set_execution_fence` 让副作用工具在发起外部写之前复核 ownership（只读判定，失败即 fail-closed），只读工具不受影响。该 fence 由 worker 从 **agent 实际使用的** `runtime.container.tool_registry` 装入（按 run 作用域存放，执行结束清理），`RunService` 上并没有 registry 属性——修复前 `_install_execution_fence` 因此从未在生产路径生效。**剩余限制**：取消前已发出的外部调用无法回收；声明 `side_effect=False` 却实际写外部的工具不受治理；卡在同步 C 调用的执行不可取消（由 `AGENT_RUN_TASK_TIME_LIMIT` 兜底）；节点内已开始的 checkpoint 写不额外加锁。回归：`tests/integration/runtime/test_stale_worker_fencing_pg.py` |
| attempt 预算在 worker 接管路径上的绕过 | **Implemented（第二轮修复的原始版本有缺陷）** | 第一版把预算判定放在 `RunService.mark_running` 的 Python 层、**先判预算后判 lease**，耗尽时走一条只判 `status='RUNNING'` 的无条件 DLQ 写入——于是 `attempt == max_attempts`（**最后一次正常执行的常态**）时任何重复投递都会把持有有效 lease、正在跑图的 run 打成 DEAD_LETTER。现在预算、lease、状态三条谓词**同在一条 UPDATE 内**：`takeover_running` 带 `attempt < max_attempts` + lease 谓词；`dead_letter_stale_running` 带 `lease <= now AND attempt >= max_attempts`；`claim_executable` 在同一条 UPDATE 里做状态 + 预算 + `attempt + 1`（**落败的重复投递不消耗预算**）。逐条收敛规则见 [reference/runtime-state-convergence.md](reference/runtime-state-convergence.md) §2。回归：`tests/integration/runtime/test_duplicate_claim_lease_fencing_pg.py` |
| `PENDING` run 不被 reconciler 覆盖 | **Implemented** | `PENDING` 此前**没有任何扫描覆盖**，两阶段入队在 `mark_queued` 之前被杀就永久滞留。现在由 `list_stale_pending_runs`（带宽限期，默认 60s）+ **条件迁移** `promote_pending_to_queued`（`UPDATE ... WHERE status='PENDING'`）恢复：数据库充当「谁有权发这条消息」的裁决者，并发 reconciler 只有一个投递；已被取消 / 已处理的 PENDING 谓词不成立，不会发消息；迁移成功但投递失败则停在 `QUEUED` + `next_retry_at IS NULL`，由 QUEUED 孤儿分支兜底。**不是**无脑重投——那无法区分「publish 前被杀」（必须补投）与「已发布但未确认」（多余投递）。回归：`tests/integration/runtime/test_pending_enqueue_contract_pg.py` |
| **正确性语义是 at-least-once，不是 exactly-once** | 设计如此 | `acks_late` + `reject_on_worker_lost` + `visibility_timeout`。正确性靠三层幂等（run / thread / 工具） |
| Run 事件流 | **不是真相源** | Redis Stream → SSE，best-effort 可续读，**非 exactly-once**。断线会丢事件（可续读，但非完整） |
| DLQ 重放 | **需人工** | 复用原 `run_id`（避免绕过工具幂等键），无自动重放策略 |
| checkpoint 恢复用例曾卡在 `RUNNING`/attempt=2 | **已按根因修复** | 此前被记成「对 150s liveness 预算敏感」并靠调大 timeout 缓解——**那是错误诊断**，只掩盖症状。真正原因：worker lease 在图执行途中过期 → 完成提交被 owner CAS **正确**拒绝 → 任务被 ACK → `list_recoverable_runs` 只扫 `RETRYING`/`QUEUED` → run 永久停在 `RUNNING`（无终态、无 DLQ、无告警）。已修复：续租不再因一次瞬时异常永久中断；reconciler 复用既有原子 `takeover_running` 谓词回收过期 lease 的 `RUNNING`，attempt 耗尽落 DLQ；**决策已落定的** `WAITING_APPROVAL` run 现由 `list_resumable_waiting_approval_runs` 收敛（Issue #14），仍在等待人工决策的 `WAITING_APPROVAL` 不自动重发。回归：`tests/unit/test_stale_run_reconciliation.py` + `tests/integration/runtime/test_stale_run_reconciliation_pg.py`（真实 PostgreSQL）。`RUNTIME_RECOVERY_WAIT_SECONDS` 的可配置化保留，但**不再**被当作该问题的修复 |
| 结构化故障注入报告 | **Implemented** | `make runtime-report`（`scripts/report_distributed_runtime.py`）聚合 e2e/chaos/verify，输出 git SHA + 环境 + 7 个故障场景 + 副作用计数 + 剩余风险。artifact：`artifacts/distributed-runtime-summary/<ts>.json` |
| Gate11 `CheckpointEpisodeMismatch` 间歇失败 | **根因已定位并最小修复；有界回归** | LangGraph `step=-1` 输入 seeding checkpoint 有两种形态（`next=('__start__',)` 无 `episode_run_id`；或 `next=()` 但 `tasks` 含 `__start__` 且无终态标记），此前被误判为 foreign/terminal。修复后从 START 以本次 run 的权威 state 执行；step≥0 的严格拒绝不变。隔离 PG15+Redis7：修复前 2/17 次 mismatch，修复后 0/40（39 通过；1 次 worker-A 未执行副作用的 harness 时序 flake）；`tests/integration/runtime` 211 passed。证据 `artifacts/runtime/gate11-repeat-20261202.json`。残余：harness 启动时序 flake 仍需在 worker/lease/queue 变更时复跑 |

---

## 4. 工具层的边界

| 项 | 状态 | 说明 |
|---|---|---|
| 注册表 / OpenAI schema / ERP 授权 / HITL 拦截 / 幂等 | **Implemented** | — |
| MCP 适配器 | **Implemented**（11 条 fail-closed 策略 + 真实 stdio 子进程契约测试） | 代码 runtime fallback 为关闭；标准 Compose 默认通过 synthetic allowlist 启用 SKU 文档；`mcp` 为标准部署依赖，企业目录仍需批准 |
| **原生工具超时** | **Implemented**（本轮新增） | `TOOL_EXECUTION_TIMEOUT_SECONDS`（默认 30s）覆盖**两条**执行分支。只读工具超时降级为可解释错误；**副作用工具超时冒泡**（结果未知），绝不被 ledger 记成成功。契约：`tests/unit/test_tool_execution_reliability.py` |
| 工具级重试 | **不存在** | `RETRY_MAX_ATTEMPTS` 只作用于 **LLM 客户端**。工具失败不以退避重试的形式回到 executor；run 级 retry 只会因**可重试错误分类**而重投整条 run |
| 并行工具调用 | **不存在** | `agents/base_agent.py` 的工具循环是顺序 `for`；`asyncio.gather` 只用于上下文准备。LLM 一次返回多个 tool_call 时没有并行收益 |
| 工具级熔断器 | **不存在** | `CircuitBreaker` 只保护 LLM，不保护 ERP / MCP。ERP 挂掉时每次调用都会等到超时，而不是熔断后快速失败 |
| MCP 工具治理边界 | **Implemented（只读）** | 只注册 `risk_level=low` 的 server；`side_effect=False` 硬编码，因此 MCP 写操作在结构上不可能存在 |
| 真实 ERP 写操作 | **NOT_VERIFIED** | 同 §2 |
| `media/`（图片/音频/视频/文档/TTS）与 `alerts/` | **不在工具循环内** | 它们是 API 层集成，**不是 Agent 可调用的工具**。不要把它们算进"工具生态" |

> 「不存在」三行是被**测试断言**锁住的（`TestAbsentToolLayerFeatures`）：
> 一旦有人给工具层补上同名同参的重试 / 熔断 / 并行，测试会失败并要求同时补
> 配置项、文档与验证 —— 避免出现「文档说有、代码没有」或反之。

---

## 5. RAG 的边界

| 项 | 状态 | 说明 |
|---|---|---|
| 混合检索 + RRF + rerank + 确定性 point ID + 迁移工具 | **Implemented** | ADR-008 |
| 5000+ 语料导入（幂等 + manifest + 覆盖率审计） | **Implemented** | — |
| 正式检索指标（人工相关度判定） | **NOT_VERIFIED，且当前不可测** | 见 §1.1。**全量 649 指标不得对外发布** |
| **gold 数据集缺陷（已量化并修复到"可人工核验"状态）** | **Partial** | 649 query 中 **40 条全部 gold 缺失**、**160 个 gold 引用不在语料中**（见 `make rag-gold-review` 输出）。已产出 1787 条 `DRAFT_UNVERIFIED` + 40 条 `UNDETERMINABLE` 工作清单，**全部通过 `rag-gold-label/v1` 校验**，可交人工判定 |
| **reviewed-gold 评测入口（JUDGED 消费方）** | **Implemented / 待人工标注** | `scripts/evaluate_rag_reviewed_gold.py` 是 `rag-gold-label/v1` 的**唯一评测消费方**：只把人工核验的 `JUDGED` 记录计入正式指标；`DRAFT`/`llm_suggested`/`category_random_match`/`EXCLUDED`/`UNDETERMINABLE` 只计数不计分。**无 JUDGED 标签 → `NOT_MEASURABLE`，不跑 4 组消融**（fail closed）。未标注项**不算作不相关**（`precision_judged` 分母剔除 unjudged）。见 `make rag-gold-reviewed-eval` / `make rag-gold-reviewed-status` |
| **JUDGED 人工相关度标签** | **NOT_MEASURED** | 仓库当前 **0 条**人工 JUDGED 标签（`review_worklist` 全为 `DRAFT_UNVERIFIED`）。正式 reviewed-gold 指标与 Recall/NDCG 因此保持 `NOT_MEASURABLE`，直到人工标注完成 |
| **known-item（构造）gold 与 BM25 消融** | **Implemented / 可测** | query := 文档标题（逐字），相关度**由构造保证**，非人工判定。度量**索引词法可检索性**，不是搜索质量。负控通过（打乱 gold 后 `hit@1` 由 1.0 → 0.0）。见 `make rag-gold-known-item` / `make rag-ablation` |
| **vector_only / hybrid / hybrid+rerank 消融** | **BLOCKED** | embedding provider 在本环境不可用（凭据为占位符）。**不使用占位向量替代**：占位向量会让 Qdrant 返回任意结果，把 `vector_only` 的 Hit@K 变成随机召回率 |
| 语料质量 | **已知缺陷** | 5000 条中仅 **617 条标题唯一**（4383 条文档共享标题），且 `source: "synthetic"`。任何指标都必须附带这一事实 |
| 语义缓存（L2）的向量质量 | 依赖 embedding provider | embedding 不可用时 L2 失效并**显式标记 degraded**，回退 L3 |
| Reranker 不可用 | 降级到 `hybrid_no_rerank` | 该配置的指标是独立口径，不能与 rerank 结果混报 |
| LangGraph `store` 长期记忆 | **Designed（未使用）** | `compile()` 只传 `checkpointer`。跨会话记忆由 `core/session/` 承担，两者**明确分离** |

→ 详见 [reference/agent-evaluation.md](reference/agent-evaluation.md)、[reference/rag-evaluation.md](reference/rag-evaluation.md)

---

## 6. 可观测性的边界

| 项 | 状态 | 说明 |
|---|---|---|
| OTel tracing（provider + 5 个语义 span + 自动 instrument） | **Implemented，本地已验证** | 对真实 Collector 验证过 span 到达与隐私 canary 不泄漏 |
| 结构化日志 + 两层密钥脱敏 | **Implemented** | 含 `scrub_exception_message()` 就地脱敏，防止 ASGI 自己的 traceback 泄漏 |
| 指标注册（~70 个） | **Implemented** | `core/monitoring.py`；实际暴露的 family 数由 `prometheus_exposition_metric_families` 自报 |
| **指标 HTTP 暴露** | **Implemented（VERIFIED_LOCAL）** | `GET /metrics` 序列化真实 REGISTRY；`/metrics/prometheus` 保留 `csai_*` 业务聚合。真实 Prometheus 抓取验证过，见 §1.2 |
| **跨进程指标聚合** | **Implemented（VERIFIED_LOCAL）** | app / worker 是两个容器，`PROMETHEUS_MULTIPROC_DIR` + `MultiProcessCollector`。暴露面自报 `prometheus_multiprocess_enabled`，可对它配告警 |
| **DLQ 告警规则** | **表达式 VERIFIED_LOCAL / 通知 NOT_VERIFIED** | `promtool test rules` + 真实 Prometheus FIRING 均通过；Alertmanager 投递未验证，见 §1.2 |
| Grafana 看板 | **Implemented（未做真实渲染验证）** | 6 个空白面板已补齐输出；**NOT_VERIFIED**：未在真实 Grafana 里渲染确认 |
| 持久化 / 可查询 trace 后端 | **Designed** | `deploy/otel/collector-config.yaml` 只有 `debug` exporter，无存储、无保留期、无查询 UI |
| LangSmith / Langfuse / OpenInference | **未集成** | 应用代码 0 引用。`langsmith` 只作为 lockfile 传递依赖存在 |
| LangChain 原生 callback handler | **未使用** | tracing 是手写 span，不是 LangChain-native |
| 日志聚合 | **Implemented** | Loki + Promtail |
| 真实流量下的采样与保留策略 | **NOT_VERIFIED** | — |

---

## 7. 评测的边界

| 项 | 状态 | 说明 |
|---|---|---|
| RAG 评测流水线 | **Implemented** | 4-config 消融、multi-K、三口径、失败分类、preflight gate |
| 分布式 Runtime 验收 + chaos | **Level 2 已验证** | 有 artifact（带 `tested_code_sha`） |
| OTel span 完整性 | **Level 2 本地已验证** | 有 artifact |
| 响应质量评分 | **Implemented，但是启发式** | `agents/evaluator.py` 是关键词打分，**不是 LLM-as-judge**。它的真实用途是"要不要升级重试"的触发器 |
| **LLM-as-judge 语义质量** | **未实现** | 启发式测不了"答非所问但用词礼貌" |
| **Agent 行为评测（Agent Eval V1）** | **Implemented（LEVEL_2_APPLICATION_MEASURED）** | 真实编译图 + 脚本化 LLM（零出网）。测**编排/治理/路由**行为，**不测**模型能力。见 [reference/agent-evaluation.md](reference/agent-evaluation.md) |
| **业务需求与验收规格** | **已记录；业务价值 NOT_MEASURED** | [requirements/business-requirements.md](requirements/business-requirements.md) 定义业务范围和离线验收门禁；没有真实流量、人工基线或工单数据，不能据此宣称 FCR、人效、AHT 或生产转人工率 |
| **新增 Agent Eval V1.3 指标** | **离线应用行为可测；生产业务率 NOT_MEASURED** | `tool_execution_success_rate` / `recovery_rate` / `human_intervention_rate` / `safety_violation_rate`；固定测试集分布不代表真实客户流量或生产恢复表现 |
| **Agent 路由准确率（正式）** | **NOT_MEASURED** | 数据集 115 条全部是 `llm_candidate`，**人工确认数为 0**。门禁因此刻意报 `NOT_AVAILABLE`，整体为 `INCONCLUSIVE` —— 没测出来不等于达标。用 LLM 起草的标签验证 LLM 驱动的系统 = 自我验证 |
| **工具选择准确率的语义** | **治理层保真度，非模型能力** | 工具计划来自数据集；指标回答的是"编排层有没有把计划执行对" |
| 真实用户满意度 / NPS | **NOT_MEASURED** | 无真实流量 |
| **端到端 P50/P95/P99 / TTFT / QPS / Token 成本** | **NOT_VERIFIED / NOT_MEASURED** | `make perf-evidence` 在当前 `.env` 占位凭据下为 `BLOCKED`，**不产生估算**。真实 provider 的 frozen-50 单并发样本给出端到端 P50 7.98s / P95 30.43s（n=50，含 fixture 工具延迟），但这是单次评测轨迹，不是 TTFT、QPS、P99 或生产容量基线；provider usage 未完整回传，token/成本 `NOT_MEASURED` |
| **Agent Eval V2（真实模型）** | **frozen-50 PASS；泛化 NOT_MEASURED** | 2026-12-02 干净 `a18fe3c` 的 50 条真实 MiniMax 回归 Oracle 49/50；报告已入库。属于已暴露回归集，pass^3、全量 frozen 180、Judge 校准、模型对照与独立盲测仍 `NOT_MEASURED` |
| 离线工程逻辑（token 计数确定性 / 缓存作用域隔离） | **Implemented** | 不依赖 provider，随 `make perf-evidence` 一起验证 |
| **生产 SLA** | **不声明** | 无生产环境、无证据。任何百分比都是编的 |

---

## 8. 没有做的技术选择（及理由）

写清楚不做什么，和写清楚做了什么一样重要：

| 不做 | 理由 |
|---|---|
| `interrupt_before` / `interrupt_after` | 无法表达"只有 HIGH 风险工具才审批"这种数据相关条件 |
| LangGraph `store` 长期记忆 | 会与 `core/session/` 职责重叠；无 memory schema 设计 |
| LangGraph 原生 `astream` / `astream_events` | 走自建 callback 总线。**有代价**：`stream_callback` 若作为 state channel 会破坏 checkpoint 的 msgpack 序列化，所以生产改走 ContextVar（`core/streaming_context.py:1-25`）。但 `core/state.py:19` 里的声明**仍在**，任何调用方误填即破坏 checkpoint 持久化 |
| 工具结果直接进 prompt | 5000+ 文档的检索结果会撑爆上下文；走 offload + `reference_id` |
| Celery result backend 作为状态真相源 | `task_ignore_result=True`；真相源是 `agent_runs` 表 |
| Agent 之间自由对话 | 本项目是**受控编排**（LangGraph 决定调谁），要可预测的成本与延迟 |
| 把同步快路径也异步化 | 给秒级交互凭空加一跳延迟 |
| 把异步长任务也走同步 | 审批可能挂几十分钟到几小时，HTTP 等不了；且崩溃 = 状态丢失 |
| MCP 写操作工具 | 只注册 `risk_level=low` 的服务器；写 ledger 未支持 MCP 来源 |

---

## 9. 已知代码债务

不影响功能，但会被 code review 抓到：

| 项 | 位置 |
|---|---|
| `AgentState` 有 7 个运行时写入但**未声明**的键（`_rag_prefetch` / `_needs_upgrade` / `_retried` / `_retried_failed` / `ab_variant` / `ab_experiment` / `extracted_entities`） | `core/state.py` |
| 坏文档引用 `docs/design/mcp-tool-adapter.md`（**该文件不存在**）——MCP 是本项目差异化能力之一，却**完全没有设计文档** | `tools/mcp_adapter.py:42` |
| 协议/实现命名漂移：`ToolRegistryProtocol.get_tools_for_llm` vs 实际 `get_openai_tools` | `core/protocols.py:159` vs `tools/tool_registry.py:111` |
| 根目录 `langgraph.json` 是**孤儿文件**：只被自身与 `core/graph_builder.py:477` docstring 引用，Makefile/requirements/pyproject/docs 全部 0 命中；其中的 `store.ttl` 配置**从未生效** | `langgraph.json` |
| `has_pending_interrupt` 无生产调用方，与 `runtime/executor.py:58` 重复实现 | `core/hitl/gate.py:157` |
| `default_operation_key` 在当前工具路径不可达 | `runtime/side_effects.py:92` |
| `register_hitl_staging_tools` 只在测试里注册（**有意的**，但 docstring 未声明） | `tools/hitl_staging_tools.py:122` |
| langgraph 版本"实测"声明与**实际执行环境**不符（2026-10-19 审计已统一代码/文档/测试注释为 **1.2.2**） | **部分修复（2026-10-21 复核）**：**语义**声明成立——HITL LangGraph interrupt 语义在 **1.2.2**（本地 `.venv`）与 **1.2.12**（`make` / CI 实际解析到的解释器）**两个版本上均实测通过**（`tests/integration/runtime/test_hitl_langgraph_interrupt.py`：1.2.2 → 8 passed；1.2.12 → 并入 `tests/integration/runtime` 全量 199 passed）。**但"artifact 记录 1.2.2"是错的**：2026-10-21 在 commit `4ed8f96` 上重新生成 `make runtime-chaos` artifact，记录的是 `langgraph: 1.2.12`，不是 1.2.2。根因：`requirements-lock.txt` 按本仓 `Makefile:396-398` 的分层约定是 **HISTORICAL / NON-AUTHORITATIVE 快照**，canonical 生产/CI 契约是 `requirements.txt`（`langgraph>=0.2.0`，**未锁版本**），而 `make` / CI 用裸 `python3` 解析解释器 → 实际版本随时间漂移。**残留**：要把"已验证语义"钉在某个版本上，需在 `requirements.txt` 固定 `langgraph`；否则该声明只是"在当次解析到的版本上成立" | `requirements.txt:17`、`Makefile:396-398`、`core/hitl/gate.py:24` |
| `requirements-lock.txt` 中的 MCP SDK 版本落后于运行时依赖 | `requirements-lock.txt` 是 HISTORICAL / NON-AUTHORITATIVE 快照；标准运行时与 CI 使用 `requirements.txt` 的 `mcp>=2.0.0`，MCP SDK 2.x 的本地 fake-server/registry 契约由阻塞 CI 覆盖。未知第三方 server 与企业部署仍未验证 |
| **会话记录的 provenance 无外部信任锚点**：`csae1:` envelope 只标记**密文格式**，不标记**写入者**；记录里没有任何 writer / origin / epoch / key-id 字段。`legacy` 模式下「非密文 ⇒ 历史明文」是**来源推断**，没有密码学支撑——能写会话存储的人可以写入与历史明文**逐字节不可区分**的记录，二者被归为同一类（`legacy-plaintext`）并都被接受。**这是信息论限制，不是实现缺陷**；`reject` 模式只移除降级类，同样不防存储写权限。加密**不是**针对「存储写权限」的完整性控制——真正的控制是存储侧访问控制。Issue #25 仍 OPEN | `core/session/session_manager.py:168-179,320-352`；`tests/unit/test_session_encryption.py::TestPlaintextSubstitutionBoundary` |
| **生产契约里没有 `SESSION_ENCRYPTION_KEY`** | **已修复（配置侧）**：compose 的 app/worker/canary/scale/prod 现在都注入 `SESSION_ENCRYPTION_KEY` / `SESSION_ENCRYPTION_REQUIRED` / `SESSION_ENCRYPTION_PLAINTEXT_COMPAT` / `SESSION_ENCRYPTION_KEY_PREVIOUS`；`.env.prod` 模板带占位符且 `SESSION_ENCRYPTION_REQUIRED=true`；`generate_prod_env.py` 会生成随机密钥。**收紧不破坏既有真实数据**：legacy 模式下历史明文仍可读，被改写的会话自动升级为密文。**残留**：既有生产环境若还没配密钥，升级后 app/worker 会**拒绝启动**（有意的 fail closed，需按运维指南 §会话数据加密 处理） | `deploy/compose/*.yml`、`.env.prod`、`scripts/generate_prod_env.py`；`core/config.py::validate_session_encryption_required` |
| **没有会话迁移工具** | **Partial**：仍不存在明文→密文的批量回填脚本、dry-run 盘点器、备份/回滚步骤。升级仍只靠"下次写入时惰性改写"。**新增了运行时盘点信号**：`session_legacy_plaintext_read_total`（按类别计数，不含内容）让"还剩多少历史明文"可被观测，不再只能靠猜。**切换 `reject` 仍需 owner 授权**（见运维指南 §会话数据加密） | `core/session/session_manager.py`；`core/monitoring.py` |
| **会话存储的访问控制未被真实环境验证** | **NOT_VERIFIED**：Redis 无 ACL、无 TLS、单密码（compose 默认 `changeme`），且该密码同时治理 JWT 黑名单 / 限流 / Celery broker / 线程锁 / 工具结果缓存与会话；`REDIS_SESSION_PREFIX` 只是命名约定而非强制命名空间；文件后端目录/文件权限为默认 `0755`/`0644`。**在有会话存储写权限的前提下，密文完整性不是有效控制**。本轮只做了**部署要求 + 预检告警**（`scripts/pre_deploy_check.sh`），**没有**改造 Redis 容器（会破坏既有部署） | `deploy/compose/docker-compose.yml:422,147`；`core/session/session_manager.py:420,497`；`core/config.py:992`；`scripts/pre_deploy_check.sh` |
| `pyproject.toml` **没有 `[project].dependencies`**，依赖真相源是 `requirements*.txt` | `pyproject.toml` |
| 当前文档里 `Issue #99 / #119 / #130 / #105 / #53`、`PR #19 / #20 / #21 / #28 / #128` 等编号指向**公开 tracker 之前**的私有台账，在公开 repo（0 issue、PR #1–#11）里**不解析**；它们是历史追踪引用，不是坏链接（`audit_doc_consistency.py` 的链接检查为绿）。按「快照不可回填」约定保留原文，待一次性治理再统一重编号 | 多个 `docs/reference/**`、`docs/evaluation/**`、`docs/design/human-in-the-loop.md` |

---

## 10. 完全未做的方向

| 方向 | 说明 |
|---|---|
| **Kubernetes 部署** | 只有 Docker Compose（6 变体）。**没有真实集群与多副本一致性验证的 K8s manifest 是装饰性声明，比没有更糟** |
| **自动蓝绿 / 金丝雀切换** | 有 `make canary`（90/10 流量分割），但自动判据与自动回滚**未经真实流量验证** |
| **Serverless 部署** | checkpoint + 长时 worker + Redis 锁的生命周期与 FaaS 冲突 |
| **多 LLM 供应商容灾** | 默认单一 provider；熔断只降级到规则引擎，不切换供应商 |
| **坐席工作台 / 工单系统** | 工单后端及基础 Web 页面已提交；通知、SLA 和运营闭环待完成，见 §1.3 |
| **真实 ERP 写操作验证** | 见 §2 |
| **跨会话长期记忆** | 见 §5 |
| **多语言 / 多租户** | 单语言、单租户设计 |

---

## 11. 未来工作（路线图，附前置条件）

完整优先级与执行顺序见
[PROJECT_FINALIZATION_PLAN.md](reports/audit/PROJECT_FINALIZATION_PLAN.md) §3–§5。

| 项 | 前置条件 | 状态 |
|---|---|---|
| ~~修复 DLQ 告警断链~~ | — | **已完成**（§1.2）：指标可达 VERIFIED_LOCAL；通知投递仍 NOT_VERIFIED |
| ~~HITL fail-closed 启动校验~~ | — | **已完成**（§2）：启动校验 + side_effect 兜底 + 并发审批真实 PG 验证 |
| ~~原生工具超时~~ | — | **已完成**（§4）；副作用超时的「冒泡而非降级」语义已锁定 |
| 工具并行 / 熔断 / 重试 | 需先定义"读可重试、写不可重试"的边界；并行还需先确认副作用工具的调用序语义 | 未开始 |
| ~~强制中止失去所有权的 worker~~ | — | **已完成**（§3「失去所有权后的执行」）：选的是 **heartbeat 取消图协程 + 工具执行前复核 ownership**，不是单调 fencing token。理由：单调 token 需要下游配合才能拒绝陈旧 owner，而本仓库的外部系统不保证幂等接口；协作式取消 + 只读 ownership 复核能在不依赖下游的前提下把窗口收窄。**不宣称**具备单调 fencing token |
| ~~attempt 预算在 worker 接管路径上的闸门~~ | — | **已完成**（§3「attempt 预算…绕过」）：预算谓词已下沉到同一条 UPDATE |

| ~~side-effect claim TTL 早于副作用结束~~ | — | **已完成**（§3）：claim 在执行期间由 `_ClaimRenewer` 续租；TTL 下界（工具超时 + 30s 余量）在**启动时**强制（`validate_timeout_invariants`），运行期也 fail-closed；`ToolRegistry._idempotent_operation` 现在把 `min_claim_ttl_seconds(TOOL_EXECUTION_TIMEOUT_SECONDS)` **显式传入真实执行路径**（修复前该参数在生产路径恒为 `None`，那句运行期承诺是死的）；`mark_succeeded` 被拒时抛 `SideEffectOwnershipLost`（「结果未知」）而不是静默返回成功；`mark_failed` 被 CAS 拒绝时计入 `agent_side_effect_terminal_write_rejected_total` 并记录结构化 error 日志，不再静默丢弃 FAILED 结果。回归：`tests/unit/test_side_effect_claim_floor_wiring.py`、`tests/integration/runtime/test_side_effect_failure_observability_pg.py`。**未做**：把 TTL 做成独立可调项——它必须由工具超时推导，独立配置只会制造新的非法组合 |
| ~~非 HITL 副作用工具的 `operation_key` 稳定性（Part B：跨 LLM 轮次 ordinal 重置）~~ | — | **已完成**（§3「重放稳定操作身份」+ Issue #12 Part B）：`_logical_ordinals` 过去在 LLM 轮次循环内初始化，两轮同名同参写会拿到同一序号 → 第二次被静默吞掉或被指纹冲突永久拒绝，现计数器移到轮次循环之外、按 `(工具名, 内容指纹)` 分槽跨轮单调递增。回归：`tests/unit/test_side_effect_ordinal_scope.py::test_same_tool_across_two_rounds_executes_twice` |
| ~~非 HITL 副作用工具的 `operation_key` 稳定性（Part A：同类写操作重放顺序变化）~~ | — | **已完成**（Issue #12 Part A，本轮修复）：`build_replay_stable_operation_key` 改为**内容寻址**——身份 = 作用域(`run_id`/`node_id`/`agent`/`tool_name`) + `sha256(canonical_json(arguments))` + 「同一节点内**相同内容**的出现序号」；调用方持有稳定业务 id 时可显式传 `logical_operation_id`（**首选**）。同一笔写重排到别的槽位仍命中同一个键（不再因顺序漂移重复执行）；参数相同的有意重复靠出现序号区分（不被静默合并）。**残余**：参数须跨重放**确定**（LLM 幻觉出 nonce/时间戳会让同一笔被当成另一笔）；本仓仍**不构成端到端 exactly-once**（下游须接受幂等键或人工对账）。回归：`tests/unit/test_side_effect_stable_logical_identity.py`；诊断：`docs/audit/2026-10-18-issue-12-part-a-stable-identity.md`。HITL 的 `approval:{approval_id}` 语义未变 |
| ~~side-effect ledger 在非 PostgreSQL 方言的接管~~ | — | **已修复（Issue #13）**：SQLite/MySQL 忽略 `FOR UPDATE`，两个认领者可同时接管过期/FAILED 行、同时拿到 `CLAIM_EXECUTE` → 重复执行。现在非 PostgreSQL 方言的**接管**路径 fail-closed 返回 `in_progress`（首次插入的互斥仍由唯一约束提供）；生产另由 `core/config.py::validate_app_database_dsn` 拒绝非 PostgreSQL 应用库（堵住「PG checkpoint + SQLite 应用库」）。回归：`tests/unit/test_side_effect_sqlite_claim_safety.py` |
| ~~`reconcile_stuck_runs` 接入调度~~ | — | **已完成**（§3）：独立 `celery beat` service + `AGENT_RUN_RECONCILE_INTERVAL_SECONDS`。它是当前**唯一**能收敛「消息被 broker 丢弃」的自动机制，`beat` 停摆即无自动恢复 |
| ~~覆盖 `PENDING` 滞留 run~~ | — | **已完成**（§3「`PENDING` run 不被 reconciler 覆盖」）：宽限期 + 条件迁移 + QUEUED 孤儿分支兜底 |
| ~~无人轮询时审批 TTL 主动过期~~ | — | **已完成**（F6）：`reconcile_stuck_runs` 每轮调用 `ApprovalService.expire_overdue`，用 CAS 把超时的 `PENDING` 审批置 `EXPIRED`（按拒绝处理）并让 run 成为「决策已落定」被重新投递；不依赖 `GET /api/approvals` 的读路径副作用。回归：`tests/integration/runtime/test_hitl_approval_crash_window.py`（无读路径、幂等、竞态、崩溃后下一轮恢复） |
| beat 单点 | 需决定 beat HA 方式 | 未开始：beat 是单实例（刻意如此，避免多副本重复调度；多 beat 需要分布式调度锁，收益不匹配当前规模）。compose 里 `restart: unless-stopped` 会在崩溃后拉起，但拉起失败或人工 `docker stop` 期间**没有扫描**。**本轮已补**：不再只依赖 beat 存活——`AgentReconcileStalled` 告警按「最近一次**成功**扫描距今多久」判定并覆盖指标从未出现的窗口，runbook §3.8 给出处置步骤。告警可发现 ≠ 自动修复，beat HA 仍未做 |
| ~~超时参数交叉校验~~ | — | **已完成**：`core.config.validate_timeout_invariants` 在**所有环境**、**早于 `DEV_MODE` 早退**强制 6 条关系（heartbeat<lease、lease>=2*heartbeat、tool<task、task<visibility、claim>=tool+margin、lock>task+margin）。刻意**不**强制 `lease > task time limit`：有续租时那不是正确性约束。表见 [reference/runtime-state-convergence.md](reference/runtime-state-convergence.md) §4.1 |
| Alertmanager 通知投递端到端 | 需可送达的 webhook/SMTP 接收端 | 未开始（§1.2） |
| ~~Agent 行为评测 harness~~ | — | **已完成**（Agent Eval V1）：真实编译图 + 脚本化 LLM（零出网）+ JSONL 行为用例集；见 [reference/agent-evaluation.md](reference/agent-evaluation.md) |
| LLM-as-judge | 需固定 judge 模型 + 判官一致性验证 | 未开始（`agents/evaluator.py` 仍为启发式） |
| 坐席工作台 | 基础页面已提交；需定义 SLA、推送通知和值守交付 | 部分完成（生产 NOT_VERIFIED） |
| RAG gold 人工标注 | 需标注预算 + Kappa 一致性度量 | 未开始 |
| 持久化 trace 后端 | 需选定 Jaeger / Tempo 并配 retention | 未开始 |
| 压测与容量基线 | 需先定义 SLO | 未开始 |
| Kubernetes | 需先有真实集群与多副本一致性验证 | 未开始 |

---

## 12. 复现本文的每一条结论

```bash
make facts          # 当前事实（版本/模型/评测状态），不硬编码数字
make audit-docs     # 文档一致性守卫
pytest --collect-only -q   # 测试规模以当前输出为准

# 指标暴露链（本轮修复的 P0）
make metrics-exposure-check     # 契约测试：告警/Grafana 引用的每个指标名都可达
make monitoring-token           # 生成 Prometheus 抓取凭据（fail-closed）
make alert-rules-test           # 官方 promtool：规则语法 + 真会 firing + 不 latching
make metrics-exposure-verify    # 真实 Prometheus 端到端（DLQ 告警实际 FIRING）

# Celery 投递语义（真实 Redis broker + 真实 worker 子进程）
make runtime-delivery          # ACK / reject / requeue / 是否真的重新投递
```

关键证据 artifact（可逐个打开复查）：

| artifact | 结论 |
|---|---|
| `artifacts/distributed-runtime/<ts>/report.json` | 分布式 Runtime 跨进程/锁/幂等 **PASS**（带 `tested_code_sha`） |
| `artifacts/runtime/chaos-<ts>.json` | SIGKILL 崩溃恢复 **PASS**（恢复后 `attempt` 递增、副作用仍只发生一次） |
| `artifacts/observability/otel-collector-<ts>/report.json` | 5 个语义 span 到达真实 Collector，隐私 canary 未出现 |
| `artifacts/observability/metrics-exposure-<ts>/report.json` | 指标可达 + DLQ 告警在真实 Prometheus 上 **FIRING**；边界写明未验证什么 |
| `artifacts/evaluation/rag-gold-provenance/<ts>/report.json` | 正式检索指标 **当前不可测** 的根因 |
| `artifacts/evaluation/rag-649/preflight-<ts>/report.json` | 那次 preflight 被环境问题阻塞（历史证据，不是当前根因） |
| `artifacts/agent-eval/<ts>/report.json` | Agent 行为评测（真实图回放）；含每个指标的分子/分母/排除数与**证据边界** |
| `artifacts/evaluation/rag-ablation/<ts>/report.json` | BM25 消融（known-item CONSTRUCTED gold）+ 负控；vector/hybrid 配置结构化 BLOCKED |
| `artifacts/evaluation/performance/<ts>/report.json` | 性能/成本门禁：provider 不可用 -> 全部 NOT_VERIFIED，**不产生估算** |
| `artifacts/distributed-runtime-summary/<ts>.json` | 运行时验收汇总；副作用按**真实执行次数**计（非调用次数、非 ledger 命中） |
