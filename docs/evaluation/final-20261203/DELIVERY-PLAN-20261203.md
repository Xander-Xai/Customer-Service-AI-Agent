# 交付计划（2026-12-03/04 最终评测轮）— 准备稿

> **状态：准备稿。未提交、未推送、未创建 PR。** 由负责人（lead）在评测阶段全部结束后执行。
>
> - 快照时间：2026-12-04 12:49 (+08:00)
> - 仓库 / 分支 / HEAD：`main` @ `7065afa8edd05ed8d853d7534c10526711d6bdf3`（工作树 dirty，全部改动未提交）
> - 评测队列：**仍在运行**（`artifacts/eval/final-20261203/17-final-frozen-20261203/`）。快照期间
>   `docs/evaluation/final-20261203/` 仍在被写入（新增 `EVIDENCE-INDEX.md`、
>   `FAILURE-TAXONOMY-FROZEN180.md`、`evidence/*.json`、`scripts/build_evidence_bundle.py`）。
>   → **交付前必须重新执行 `git status --short --untracked-files=all` 复核本表的分类与计数。**
>
> 本文件只描述「怎么交付」与「交付前必须过的门禁」，不新增能力主张，不改写评测数字。

---

## 0. TL;DR

| 项 | 结论 |
|---|---|
| 可交付性 | **可以交付，但有 3 个 CI 门禁当前为红**，必须先修（见 §4）。其中 1 个根因同时打红 `audit-docs` + `pytest tests/unit` + CI `test` job |
| 阻塞项 | ① `ruff check .` 3 处 `UP038`；② `ruff format --check .` 23 个文件待格式化；③ `audit-docs` 1 条未解析环境变量引用（连带 2 个单元测试失败） |
| 密钥 / 大文件 / 个人材料 | **未发现**。无 >1 MB 新文件、无硬编码凭据、无个人/雇佣历史材料、无私有职业目录引用 |
| 必须排除（不得提交） | `artifacts/runtime-diagnostics/*`（8 个诊断 JSON）、一次性状态探针文件（已删除）、`artifacts/evaluation/rag-reviewed-gold/20261203T163622Z/`（未被任何文档引用的诊断复跑）、默认排除 `docs/evaluation/final-20261203/evidence/*.json`（29 个原始证据 JSON） |
| 建议分支 | `feat/eval-final-round-20261203` |
| 建议提交数 | 5 个（生产修复+测试 / 评测器+数据集 / 工具脚本 / 测试契约 / 文档与证据索引） |
| 排序硬约束 | **评测跑完之前不要改任何被跟踪源码**：代码指纹（`tracked_diff_sha256` + `untracked_source_sha256`）会变，`--resume` 会拒绝续跑，产出证据的溯源也会与最终提交不一致 |

---

## 1. 工作树分类

统计口径：`git status --short --untracked-files=all`，快照 2026-12-04 12:49。
**26 个已跟踪文件被修改 + 86 个未跟踪文件**（含本计划文件本身；其中 29 个是
`docs/evaluation/final-20261203/evidence/*.json`）。

### (a) 生产代码修复 — 提交

| 路径 | 变更要点 | 归属提交 |
|---|---|---|
| `core/config.py` | `load_dotenv(override=True)` → `override=False`（进程环境优先，`.env` 不再覆盖实验变量）；`CACHE_FALLBACK_ENABLED` 默认 `true` → `false`（实测 0.6 阈值会跨事实错误命中）；新增 `SESSION_CONTEXT_STRATEGY` | C1 |
| `core/session/session_manager.py` | 新增 `context_strategy`（`window`/`full`/`recent_n`），仅影响会话上下文装配，不触及 run/receipt/审批 | C1 |
| `collaboration/modes.py` | 协调者降级时不再抹掉子任务结果；`escalation_flag` 在合并层透传 | C1 |
| `router/query_router.py` | 规则意图覆盖库存/规格/选购/皮肤症状/取消退款 | C1 |
| `llm/client.py` | 流式请求补 `stream_options.include_usage`（否则流式调用全部无法计量） | C1 |
| `alembic/env.py` | `fileConfig(..., disable_existing_loggers=False)`，避免迁移把进程内既有 logger 整体禁用 | C1 |

> 影响面判定：**L3**（Runtime / 持久化 / 协议边界），需要完整 CI（§4）。

### (b) 评测 / 数据集变更 — 提交（注意数据集指纹变化）

| 路径 | 变更要点 | 归属提交 |
|---|---|---|
| `evaluation/agent_eval/v2_cases.py` | `content_hash` 显式排除 `fixture_faults`（故障注入属 harness 侧配置，不参与人工审核指纹） | C2 |
| `evaluation/agent_eval/v2_env.py` / `v2_families.py` / `v2_judge.py` / `v2_oracle.py` / `v2_trajectory.py` | 故障注入落盘 + `fixture_fault_fired` 保真校验；多轮确定性断言；假办结 / 假拒答 / 投诉承接护栏 | C2 |
| `scripts/evaluate_agent_v2.py` | `config_probe` / `--expect-config` fail-fast；多轮判定；一致性断言 | C2 |
| `scripts/generate_agent_eval_v2_cases.py` | 数据集生成/审计与 `fixture_faults` 对齐 | C2 |
| `tests/eval/agent_cases_v2.jsonl` | 301 条，**新增 `fixture_faults`**；case 集合不变，`content_hash` 与审批台账全部一致（301/301） | C2 |
| `tests/eval/agent_cases_v3_candidates.jsonl` | 新候选集（**候选，非金标**，不得进入任何正式分母） | C2 |

> ⚠️ **数据集文件 SHA-256 变化：`42083d18…` → `b1c683fd…`**。
> `docs/evaluation/final-20261203/spec.json`（v1 预注册）钉的是旧指纹 `42083d18…`，
> `spec-v2.json` 钉的是新指纹 `b1c683fd…`。两者都是带日期的快照，**不能互相替换**；
> 文档里引用旧指纹时必须保留「快照 + 日期」限定词。

### (c) 新工具脚本 — 提交

`scripts/build_final_eval_manifests.py`、`scripts/build_final_eval_manifests_v2.py`、
`scripts/build_memory_ab_manifest.py`、`scripts/compare_paired_reports.py`、
`scripts/measure_cache_behavior.py`、`scripts/measure_concurrency.py`、`scripts/measure_ttft.py`、
`scripts/oracle_negative_check_v2.py`、`scripts/probe_provider_usage.py`、
`scripts/replay_eval_statistics.py`、`scripts/summarize_retest.py`、
`scripts/build_evidence_bundle.py`（快照期新增）、`scripts/measure_performance.py`（已跟踪，修改）

> 凭据处理：`scripts/probe_provider_usage.py` 只从 gitignore 的 `secrets/provider.env` 读取，
> 缺失时 `BLOCKED` 退出，不打印凭据；`measure_concurrency.py` / `measure_ttft.py` 使用一次性占位口令，
> 并显式 `pop` 掉真实 provider 变量。`scripts/check_secrets.py` 与 CI 的 `sk-…` / `password=…`
> 硬编码扫描均已实跑通过。

### (d) 文档 — 提交

`README.md`、`docs/evaluation.md`、`docs/limitations.md`、`docs/reference/current-state.md`、
`docs/operations/local-integration-20261203.md`、`docs/evaluation/final-20261203/` 下 14 个
`*.md` + 13 个预注册 manifest（`spec.json` / `spec-v2.json` / `*.csv`）。

> ⚠️ **`docs/operations/local-integration-20261203.md` 目前有 2 处绝对本地路径**
> （第 24 行，含一个 sibling checkout 路径与一个 `/tmp` 下的本地 override 路径），
> 且含一个**无关项目名**（另一个项目的本地服务名）。它被 `docs/reference/current-state.md`
> 直接链接（`../operations/local-integration-20261203.md`），**不能简单排除**，否则
> `audit-docs` 的链接检查会失败。二选一：
> - **(推荐)** 改写成路径无关表述：把 sibling checkout 路径改为「同仓 sibling checkout」，
>   把临时目录路径改为「本地 override 文件」，把无关项目名泛化为「另一个本地栈」。
> - 或者：从 `current-state.md` 移除该链接，并整份排除。
>
> 另一处：`docs/evaluation/final-20261203/RUNTIME-PROTOCOL-EVIDENCE-20261203.md:7` 写了仓库绝对路径，
> 建议改为相对路径（`` `main` @ `7065afa…` ``）。

### (e) 证据 artifact — **默认不进 git**（需 lead 决策）

| 路径 | 判定 |
|---|---|
| `docs/evaluation/final-20261203/evidence/*.json`（29 个，872 KB，最大 117 KB） | **原始证据产物**，按 `artifacts/README.md` §1「正式证据必须在干净提交后重新生成」，本轮产出带 `git_dirty=true`，只能作诊断。**默认排除**；该目录**未被 gitignore**，`git add -A` 会误收 → 建议先加 `.gitignore` 或显式 `git add` 白名单。若最终决定入库，须在 `EVIDENCE-INDEX.md` 中保留「dirty worktree / 非可复现证据」字样 |
| `artifacts/evaluation/rag-reviewed-gold/20261203T163622Z/report.json`（3.5 KB） | 未被任何文档引用的一次性诊断复跑（`publication_eligible=false`），**排除** |
| `artifacts/runtime-diagnostics/*-20261203T15*.json`（8 个） | 崩溃诊断自检产物（`artifacts/README.md` 标为「是（tracked）」但按 §3「不要批量提交每次运行的时间戳目录」），本轮无文档引用 → **排除** |
| `artifacts/eval/final-20261203/**`、`artifacts/agent-eval/**` | 已被 `.gitignore` 覆盖（`artifacts/eval/`、`artifacts/agent-eval/`），天然不入库 ✔ |

### (f) 本地 / 私有垃圾 — **必须排除**

| 路径 | 原因 |
|---|---|
| 一次性状态探针文件（已删除） | 文件头自述 `TEMPORARY diagnostic probe … DELETE ME`；**import 期就把整个 `os.environ` 写到 `/tmp/bisect/state_dump.json`**（凭据外泄面）；文件名不匹配 `test_*.py`，pytest 不会收集它 → 纯垃圾 |
| `.ruff_cache/` | 本地 ruff 缓存（本次核查产生，已清理；`.gitignore` 未覆盖，需注意） |
| `secrets/keys.json` | 已被 `.gitignore` 的 `secrets/` 覆盖 ✔（`git check-ignore -v` 已确认） |
| `tests/e2e/logs/`、`tests/logs/` | 已被 `.gitignore` 的 `logs/` 覆盖 ✔ |
| `private/career/`、`career.tar.gz`（工作区之外） | 在仓库外，**仓库内零引用**（全库 grep 无命中）✔ |

---

## 2. 绝对路径 / 个人材料 / 密钥核查结果

命令：
`grep -rn "/home/" docs/ scripts/ evaluation/ core/ agents/ collaboration/ router/ llm/ tools/ tests/ README.md`

**本轮新增内容中的命中（必须处理，共 3 处；下面按行号列出，路径已脱敏）：**

```
docs/evaluation/final-20261203/RUNTIME-PROTOCOL-EVIDENCE-20261203.md:7   仓库绝对路径 → 改为 `main` @ `7065afa…`
docs/operations/local-integration-20261203.md:24                          sibling checkout 绝对路径 + /tmp 下的本地 override 路径
docs/operations/local-integration-20261203.md:25                          无关项目名（另一个项目的本地服务名）
```

**历史既有命中（HEAD 已提交，本轮不引入、不在本次范围内，但 review 时会被看到）：**
`docs/audit/2026-10-19-runtime-identity-hitl-consistency-audit.md:31`、
`docs/archive/2026-06-10-frontend-backend-alignment-fix.md`（5 处）、
`docs/archive/2026-06-09-theme-switcher-*.md`（5 处）、
`docs/superpowers/plans/2026-11-29-phase1-blocking-fixes-and-eval-sampling.md:7`、
`docs/superpowers/plans/2026-06-20-chromadb-to-qdrant-migration.md`（10 处）、
`docs/superpowers/plans/2026-06-24-cache-architecture-refactor-plan.md`（9 处）、
`docs/reports/audit/*`（约 25 处）、`artifacts/evaluation/rag-reviewed-gold/20261202T10*.json`、
`artifacts/runtime-diagnostics/*.json`（tracked 历史产物）。

> 这些历史命中说明「绝对路径」在本仓库是既有惯例，但**本轮新增内容不应再引入**：
> 公开仓边界脚本虽然不拦绝对路径，它会出现在公开仓库里，属于可避免的本地信息泄漏。

**其它风险项核查（均通过）：**

| 检查 | 结果 |
|---|---|
| 新增/修改文件 > 1 MB | **0 个**。最大文件 `docs/evaluation/final-20261203/evidence/17-final-frozen-20261203--03-frozen-all-180.json` = 117 KB |
| 生成二进制 / 编译产物 | 无（无 `dist/`、`build/`、`.pyc` 入库；`__pycache__/` 已 ignore） |
| 硬编码密钥 | 无。`scripts/check_secrets.py` → PASS；CI 的 `sk-[a-zA-Z0-9]{20,}` 与 `password=…` 扫描 → 无命中 |
| 个人 / 雇佣历史材料 | 无。`check_public_repository_boundary.py`（历史模式 + 当前树模式）→ PASS |
| 私有职业目录引用 | 无（全库 grep `private/career` / `career.tar` → 0 命中） |
| >1 MB 未跟踪目录 | `artifacts/` 共 58 MB，但绝大部分已被 ignore；未跟踪且非 ignore 的最大项为上表 117 KB |

---

## 3. 提交拆分（每个 commit 独立可 review，测试可归属）

分支（建议）：**`feat/eval-final-round-20261203`**
（若强调「修复」而非「新能力」，备选 `fix/eval-final-round-20261203`；历史上有
`feat/…`、`fix/…`、`governance/…`、`docs/…` 四种前缀，`feat/` 与本轮「新增评测能力 + 修复」的
混合性质最贴合。）

> **每个 commit 都必须自带 `ruff format` 结果与 `UP038` 修复**，否则该 commit 单独 checkout 时
> `lint` job 即为红（CI 在整个仓库上跑 `ruff check .` + `ruff format --check .`）。
> 执行顺序建议：先在分支上 `ruff format` 相关文件并修 `UP038`，再按下面分组 `git add` + commit。

### C1 — 生产修复 + 其单元测试（L3）

```
fix(runtime): deterministic env precedence, exact cache default and no lost worker results
```
- `core/config.py`
- `core/session/session_manager.py`
- `collaboration/modes.py`
- `router/query_router.py`
- `llm/client.py`
- `alembic/env.py`
- `tests/unit/test_config_env_precedence.py`（新增）
- `tests/unit/test_session_context_strategy.py`（新增）
- `tests/unit/test_collaboration_modes.py`（修改）
- `tests/unit/test_core_modules.py`（修改：import 期 `os.chdir` 泄漏 → module 级 fixture）

**测试归属**：`python3 -m pytest tests/unit/test_config_env_precedence.py tests/unit/test_session_context_strategy.py tests/unit/test_collaboration_modes.py tests/unit/test_core_modules.py tests/unit/test_query_router_coverage.py -q`

### C2 — 评测器 / 评分 / 数据集（L3，冻结代码，不在本轮修 bug）

```
feat(eval): add fault injection, deterministic multi-turn oracle and semantic guards
```
- `evaluation/agent_eval/v2_cases.py`、`v2_env.py`、`v2_families.py`、`v2_judge.py`、`v2_oracle.py`、`v2_trajectory.py`
- `scripts/evaluate_agent_v2.py`、`scripts/generate_agent_eval_v2_cases.py`
- `tests/eval/agent_cases_v2.jsonl`、`tests/eval/agent_cases_v3_candidates.jsonl`
- `tests/unit/test_agent_eval_v2_oracle.py`（修改）、`tests/unit/test_agent_eval_v2_fault_injection.py`（新增）

**提交说明必须写清**：数据集文件 SHA-256 `42083d18…` → `b1c683fd…`；
`content_hash` 口径排除 `fixture_faults`，审批台账 301/301 仍然有效；候选集 v3 不是金标。

**测试归属**：`python3 -m pytest tests/unit/test_agent_eval_v2_oracle.py tests/unit/test_agent_eval_v2_fault_injection.py tests/unit/test_agent_eval_v2_dataset.py tests/unit/test_agent_eval_v2_metrics.py -q`

### C3 — 测量 / 统计 / manifest 工具脚本（新增 tooling）

```
chore(eval): add manifest builders, statistics replay and measurement probes
```
- `scripts/build_final_eval_manifests.py`、`build_final_eval_manifests_v2.py`、`build_memory_ab_manifest.py`
- `scripts/compare_paired_reports.py`、`scripts/measure_cache_behavior.py`、`scripts/measure_concurrency.py`、`scripts/measure_ttft.py`
- `scripts/oracle_negative_check_v2.py`、`scripts/probe_provider_usage.py`、`scripts/replay_eval_statistics.py`、`scripts/summarize_retest.py`
- `scripts/build_evidence_bundle.py`、`scripts/measure_performance.py`

**测试归属**：`python3 -m pytest tests/unit/test_retest_tooling.py -q`（新增）

### C4 — Runtime / E2E 契约测试修正

```
test(runtime): align checkpoint and run-semantics contracts with the env precedence fix
```
- `tests/integration/runtime/test_cross_process_checkpoint.py`
- `tests/integration/runtime/test_run_semantics.py`
- `tests/e2e/test_all.py`

> 说明：这两处集成测试的修改是 **`load_dotenv(override=False)` 的直接后果**
> （子进程 `DEV_MODE=false` 之前是被 `.env` 意外覆盖才通过的），以及幂等键在持久库重跑冲突。
> 属 **L2/L3**，必须在有 PG/Redis 的环境跑 `tests/integration/runtime`。

### C5 — 文档与证据索引

```
docs(eval): publish the 2026-12-03 final round reports, taxonomy and integration notes
```
- `README.md`、`docs/evaluation.md`、`docs/limitations.md`、`docs/reference/current-state.md`
- `docs/operations/local-integration-20261203.md`（**先按 §1(d) 脱敏**）
- `docs/evaluation/final-20261203/*.md`（14 个）
- `docs/evaluation/final-20261203/spec.json`、`spec-v2.json`、`*.csv`（13 个预注册 manifest）

**明确不入本 commit**：`docs/evaluation/final-20261203/evidence/*.json`（若 lead 决定入库，
则单独一个 commit：`chore(evidence): import the 2026-12-03 raw evaluation evidence (dirty-worktree diagnostics)`，
并在 `EVIDENCE-INDEX.md` 顶部保留 `git_dirty=true / 不可复现` 的限定词）。

---

## 4. 门禁结果（实测）

环境：本地工作树 `main` @ `7065afa…`（dirty）。CI 使用的 lint 工具链为
`requirements-dev.txt` 钉死的 **ruff 0.4.0**（本机 PATH 上的 ruff 是 0.16.10，结论会不同）。
为得到与 CI 一致的结论，另建了一个临时 worktree，把本轮全部改动**提交**成干净树后复跑；
该 worktree 已删除，**主工作树未被提交、未被改动**。

| # | 门禁 | 命令 | 结果 | 说明 |
|---|---|---|---|---|
| G1 | 公开仓边界 | `python3 scripts/check_public_repository_boundary.py` | ✅ PASS（exit 0） | 另行用临时 index 把**全部新增文件**（含 `docs/`、`scripts/`、新测试）标记为 tracked 后复跑，仍 PASS |
| G2 | 文档一致性 | `python3 scripts/audit_doc_consistency.py`（= `make audit-docs`） | ❌ **FAIL（1 error）** | `docs/evaluation/final-20261203/FAILURE-TAXONOMY-FROZEN180.md:47` 提到的名字并不存在 `REAL_API_SYNTHETIC_ENV`（不在 `core/config.py` / `.env.example` / `.env.test` / compose / workflow 中）→ 需改写或标注为历史/负向。**CI 的 `test` job（3.11 矩阵）会执行该脚本（`ci.yml:121`），因此这是硬阻塞** |
| G3 | Ruff lint | `ruff check .`（ruff 0.4.0） | ❌ **FAIL（3 errors）** | `scripts/evaluate_agent_v2.py:1387`、`scripts/build_evidence_bundle.py:151`、`scripts/build_evidence_bundle.py:438` —— 均为 `UP038`（`isinstance` 用 `X | Y`）。CI `lint` job 为阻塞步骤 |
| G4 | Ruff format | `ruff format --check .`（ruff 0.4.0） | ❌ **FAIL（23 files would be reformatted）** | 全部来自本轮新增/修改文件（含 `evaluation/agent_eval/v2_*.py`、`router/query_router.py`、`scripts/*.py`、`tests/unit/test_*.py`）。对照：干净 HEAD 在 ruff 0.4.0 下是 `523 files already formatted`、0 待格式化 |
| G5 | 单元测试 | `python3 -m pytest tests/unit -q --tb=line` | ❌ **FAIL：2 failed / 4209 passed / 4 skipped**（537.6s） | 2 个失败全部来自 `tests/unit/test_doc_consistency.py::test_real_repo_passes_guard` 与 `::test_real_repo_passes_closeout_guards` —— **与 G2 同一根因**（新增文档里的未解析环境变量引用）。11:31 的更早快照（该文档尚未落盘时）是 `4211 passed, 4 skipped, 0 failed`，可反证失败源是**评测流程新写的文档**，不是本轮代码 |
| G6 | Agent Eval 契约门 | `make agent-eval-contract` | ✅ PASS（34 passed） | 在**干净提交树**上复跑为 PASS |
| G7 | Agent Eval 本身 | `make agent-eval` | ✅ exit 0 | 干净提交树上；本地脏树下会 exit 1，**仅因 SQLite 缺 `human_approvals` 表**（跳过 `make agent-eval-contract` 导致 DB 未初始化），不是能力回归 |
| G8 | Agent Eval 回归对比 | `make agent-eval-regression` | ✅ **UNCHANGED，exit 0** | 干净提交树上跑完整 CI 顺序（contract → agent-eval → regression）得到 `UNCHANGED`；`rule_route_agreement` 0.2435 → 0.2522（诊断指标，小幅改善），其余能力指标均未变 |
| G9 | 数据集审计 | `make eval-dataset-audit` | ✅ PASS | `problems: []`，`human_confirmed: 301/301`，划分 `frozen_test 180 / validation 60 / dev 61` |
| G10 | 密钥扫描 | `python3 scripts/check_secrets.py` + CI 的 `sk-…`/`password=…` grep | ✅ PASS | 无命中 |
| G11 | 运行时事实校验 | `python3 scripts/project_facts.py --check docs/reference/current-state.md` | ✅ PASS（"matches current runtime facts"） | CI `test` job（3.11）里与 G2 同一 step 的另一个阻塞检查 |

> **G7/G8 的坑（请勿重复踩）**：单独跑 `make agent-eval-regression` 会因为 SQLite 里
> 没有 `human_approvals` 表而报 `REGRESSION`（`hitl_gate_propagation` 1.0→0.0、
> `workflow_execution_rate` 1.0→0.913），看起来像能力退化，其实是**前置步骤缺失**：
> CI 顺序里 `make agent-eval-contract` 先跑，它的 import 链会触发 `init_db()` 建表。
> 复现时必须按 CI 顺序执行。

### 必须先修的 3 项（否则 PR 必红）

1. **一个根因牵动两个门禁**：`docs/evaluation/final-20261203/FAILURE-TAXONOMY-FROZEN180.md:47`
   的未解析环境变量引用 → 同时打红 `audit-docs`（G2）、`pytest tests/unit`（G5 的 2 个失败）
   和 CI `test` job（3.11 矩阵，`ci.yml:121`）。改写该行即可同时解掉三处。
2. `ruff format`（23 个文件）+ 修 3 处 `UP038` —— 建议在 C1/C2/C3 各自的文件组内完成，
   使每个 commit 单独 checkout 也是 format-clean。
3. §1(d) 的绝对路径与无关项目名脱敏。

### 4.1 一个需要 lead 裁决的**实质性**风险（不是门禁问题）

**「缓存模糊回退默认关闭」在装配后的运行时里没有生效。**

- `core/config.py:335` 把 `CACHE_FALLBACK_ENABLED` 默认改成 `false`（本轮改动，判定正确）。
- 但 `cache/response_cache.py:228` 的构造默认是 `fallback_enabled: bool = True`；
  `core/container.py:65` 在 `__init__` 里先建了一个 **无参** `ResponseCache()`，
  而 `core/container.py:837` 的 `_init_cache()` 开头是 `if self.cache is not None: return`
  → **带配置值的那次实例化被跳过**。
- 实证：应用启动日志打印 `L3=Jaccard(fallback_enabled=True) l2_threshold=0.85 fallback_threshold=0.6`
  —— 阈值来自类默认值，`fallback` 仍是 `True`。
- 含义：`scripts/measure_cache_behavior.py` 测的是**显式传参**的缓存实例（测到了预期行为），
  但**组装后的 app 仍然开着 Jaccard 模糊回退**；`docs/limitations.md` / `README.md` 里
  「默认改为精确缓存」的表述**与运行时事实不一致**。
- 旁证（非本轮引入）：`cache/cache_policy.py:274` 只在 `DEV_MODE` 下允许生产图走响应缓存，
  所以生产路径本来就不受影响；但 dev / 评测路径（本次 A/B 就是在这条路径上测的）受影响。

处置选项（**由 lead 决定，本轮不改冻结代码**）：
(a) 在 `core/container.py` 让 `_init_cache()` 真正替换掉默认实例（生产代码改动，需配套回归）；
(b) 把 `ResponseCache.__init__` 的 `fallback_enabled` 默认改为 `False`，让「默认安全」在类型层面成立；
(c) 保留现状，但把文档改成「配置项默认值已改，装配层尚未接线，运行时仍为精确缓存以外的行为」——
    **如果选 (c)，必须同时说明 `docs/limitations.md` / `README.md` / `docs/reference/current-state.md`
    三处的措辞要降级**。

无论选哪个，PR 描述里都不能写「已关闭模糊回退」这种未兑现的断言。

---

## 5. CI 必过检查与发布 / 补丁流程

### PR 会触发的 workflow

| Workflow | 触发条件 | 本 PR 是否会跑 |
|---|---|---|
| `CI` (`.github/workflows/ci.yml`) | `pull_request` → `main`；`push` → `main`/`develop` | ✅ 一定 |
| `A2A 1.0 Optional SDK Interoperability` (`.github/workflows/a2a-interop.yml`) | 仅当改动命中 `integrations/a2a_policy/**`、`integrations/__init__.py`、`tools/a2a_policy_client.py`、`tests/unit/test_a2a_contract.py`、`tests/integration/test_a2a_sdk_interop.py`、`tests/integration/test_a2a_business_policy.py`、`requirements-a2a.txt`、`.github/workflows/a2a-interop.yml`、`core/container.py` | ❌ 本轮**不改**这些路径 → 不触发（`core/container.py` 本轮未改） |
| `Historical secret scan` (`.github/workflows/secret-history-scan.yml`) | `workflow_dispatch` + 每周一 03:17 cron | ❌ 不随 PR 触发（但会扫新可达历史：`check_secrets.py --history --new-only` + 边界脚本 `--history --new-only`） |

### `CI` 的 job 与本 PR 相关性

| Job | 内容 | 本轮风险 |
|---|---|---|
| `lint` | `ruff check .` + `ruff format --check .`（ruff 0.4.0，**阻塞**） | 🔴 **当前红**（G3/G4） |
| `test (3.10 / 3.11 / 3.12)` | unit → security → integration → e2e → stress；3.11 额外跑 `python scripts/project_facts.py --check docs/reference/current-state.md` + `python scripts/audit_doc_consistency.py` | 🔴 **当前红**（G2）；另需真 PG/Redis |
| `coverage` | 独立 3.10 job，`coverage run` + 报告（3 分钟上限） | 🟡 需重跑 |
| `dev-compat` | pytest 8 / pytest-asyncio 0.23.4 兼容矩阵 | 🟢 |
| `runtime-e2e` | `tests/integration/runtime` | 🟡 C4 改了 2 个集成测试，必须真 PG/Redis 跑 |
| `metrics-alerting` | `make monitoring-token` / `metrics-exposure-check` / `alert-rules-test` / `metrics-exposure-verify` | 🟢 |
| `agent-eval` | `make agent-eval-contract` → `make rag-gold-validate` → `make agent-eval-annotation-status` → `make agent-eval` → `make agent-eval-regression`（全阻塞） | 🟢 干净树上 PASS（G6–G8） |
| `security` | mypy（strict + gradual）、pip-audit（不阻塞）、bandit、**公开仓边界守卫**、密钥扫描 | 🟢 边界/密钥已本地 PASS |
| `handoff-frontend` | 真实 Vite 构建 + 浏览器层契约 | 🟢 本轮不动 web |
| `build-and-push` | **仅 `main` push**：`needs` 上全部 9 个 job；推 `ghcr.io/<repo>`（`sha` + `latest` tag） | 🟢 合并后自动 |
| `deploy` | `needs: build-and-push`，且仅当 `vars.DEPLOY_HOST` 非空；生产环境 `/api/health` + worker healthy 门禁 | ⏭️ 未配置 → 按设计 **skipped**（与 v1.2.1 一致） |

### 负责人执行的发布 / 补丁流程（参照 `v1.2.1`）

```bash
# 0) 前提：评测阶段全部结束；工作树内容与证据一致
git checkout main && git pull --ff-only
git checkout -b feat/eval-final-round-20261203
# ...按 §3 分 5 次提交（每个 commit 自带 ruff format 结果）...

# 1) 本地门禁（与 CI 等价）
python3 scripts/check_public_repository_boundary.py
python3 scripts/audit_doc_consistency.py
ruff check . && ruff format --check .          # 用 ruff 0.4.0（requirements-dev.txt）
python3 -m pytest tests/unit -q --tb=line
make eval-dataset-audit
make agent-eval-contract && make agent-eval && make agent-eval-regression

# 2) 推分支并开 PR（base=main，非 draft）
git push -u origin feat/eval-final-round-20261203
gh pr create --base main --title "feat(eval): final 2026-12-03 round — runtime fixes, eval harness and evidence" --body-file <body>

# 3) 等 exact-head CI 全绿（deploy 按设计 skip）
gh run list --branch feat/eval-final-round-20261203 --limit 3
gh run watch <run-id>

# 4) 合并后：核对 main 的 post-merge CI（与 PR CI 是两份证据）
gh run list --branch main --limit 3

# 5) 发布补丁 tag（需显式授权；不得在无 exact-head 绿灯时打 tag）
git tag -a v1.2.2 -m "v1.2.2 — 2026-12-03 final eval round (runtime fixes + eval harness + evidence refresh)" <merge-sha>
git push origin v1.2.2
gh release create v1.2.2 --title "v1.2.2" --notes-file docs/reports/releases/v1.2.2.md

# 6) 文档收尾
#   - 新建 docs/reports/releases/v1.2.2.md（scope / included / verification / compatibility / not included）
#   - 在 docs/reports/releases/changelog.md 的 Unreleased 段追加一条
#   - 更新 docs/reference/current-state.md 的 last_verified 与 SHA 快照
```

> 发布边界（沿用 `v1.2.1` 的口径）：`PRODUCTION NOT_VERIFIED` 不变；真实 ERP 写入/对账、
> 企业目录/TLS、坐席 UAT、生产多副本容量仍是 `EXTERNAL_BLOCKED`（Issue #100）。
> **本次不创建 tag、不发布、不部署**（见任务要求）。

---

## 6. 必须等评测阶段结束才能做的清单

评测队列仍在跑（`artifacts/eval/final-20261203/17-final-frozen-20261203/driver.log`）。
以下事项**不得提前**，否则会污染指纹或产出错口径的证据：

- [ ] **等 `driver.log` 里所有阶段跑完**（frozen-180 / validation-60 / dev-61 / Memory A/B / 安全候选等 `PENDING` 阶段）
- [ ] **等评测文档落盘完毕**：`docs/evaluation/final-20261203/` 目前仍在被写入（12:49 快照时
      仍在新增文件），必须等写入停止后再冻结文件清单
- [ ] **不要在等待期间修改任何被跟踪源码**：`core/code_provenance.py` 的指纹 = `git diff HEAD --binary` 的 sha256 + 未跟踪源文件逐文件 sha256；改动会让 (a) `--resume` 拒绝续跑（`evaluate_agent_v2.py:1451`），(b) 产出报告的 `code_sha/tracked_diff_sha256` 与最终提交对不上
- [ ] **不要提交**：`git add -A` 会把 `docs/evaluation/final-20261203/evidence/*.json`（未 ignore）、
      `artifacts/runtime-diagnostics/*`（未 ignore）、一次性状态探针文件已删除（此前会一并被收进去）
- [ ] **回填规则**：阶段完成后，只在对应 `report.json` 落盘且 `code_sha` / `dataset_hash` /
      `manifest_hash` 与该阶段一致时，才把数字写进 `RESULTS.md` / `RETEST-20261203.md` /
      `METRIC-GRADES.md`；未完成阶段保持 `PENDING`
- [ ] **重跑最终门禁**：§4 的 G2（`audit-docs`）、G3/G4（ruff 0.4.0）、G5（`pytest tests/unit`）
      必须在「冻结后的最终树」上重跑一遍；当前三者是红的（见 §4），修完再重跑确认转绿
- [ ] **确认数据集指纹口径**：最终文档中引用的 `dataset_sha256` 必须是 `b1c683fd…`；
      引用 `42083d18…` 时必须带「2026-12-03 之前快照」限定
- [ ] **补 PR body 里的证据边界**：本轮 artifact 的 `git_dirty=true` → 只能写「诊断」，不能写「可复现证据」；
      `route_exact_match` 未测、judge 未校准 → `overall_status=INCONCLUSIVE`，**不得写成 PASS**
- [ ] **人工质检**：`PENDING_HUMAN_REVIEW` 的开放回答质检与人审包不得标为人工金标

---

## 7. 本次核查用过的临时产物（已清理）

- 临时 worktree `~/.cache/csai-verify-wt`（本轮全部改动提交成干净树，用于跑 CI 等价门禁）
  与 `~/.cache/csai-head-wt`（干净 HEAD 对照组）：**均已 `git worktree remove`**，用户自有的
  其他 worktree（`csa-agent-eval-v2`、`customer-service-ai-agent-issue86`、
  `memory-resource-governance-20261127`、`customer-service-closeout`）**未触碰**。
- ruff 0.4.0（CI 同版本）保留在 `~/.cache/ruff040/bin/ruff`，供复核门禁使用；
  本机 PATH 上的 ruff 0.16.10 会给出**不同**结论，勿混用。
- 本地跑测试产生的 `artifacts/agent-eval*/`、`data/csai.db` 变更均为 gitignore 覆盖项。
- 主工作树**未被提交、未被推送、未创建 PR、未创建 tag**，仅新增本文件与（运行期生成的）
  `docs/evaluation/final-20261203/` 下由评测流程写入的文件。
