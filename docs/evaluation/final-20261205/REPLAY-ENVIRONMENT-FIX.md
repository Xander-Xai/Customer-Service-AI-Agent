# REPLAY-ENVIRONMENT-FIX — 离线重放必须重建评测环境

- 范围：`scripts/replay_agent_eval_v2.py` 的离线重放口径
- 分支：`feat/final-governance-20261205`
- 文档时点：2026-12-05
- 状态：**DONE**（工具修复 + 单测 + 2026-12-03 报告离线重评）
- 关联审计：`supplemental-audit/EVIDENCE-SHA-RECONCILIATION.md`、`supplemental-audit/REVIEW-CORRECTIONS.md`

## 1. 目的

在**不重新调用模型、不访问网络或数据库**的前提下，用当前 Oracle 重评 2026-12-03 的真实模型报告。修复后的重放必须回答与真实评测一致的业务事实，尤其不能把 fixture 派生事实（如 `orders.*.status`）误报为未知，从而制造假的分数下降。

## 2. 根因

历史 replay 直接构造 `BusinessOracle()`，没有注入 `EvaluationEnvironment`：

- `evaluation/agent_eval/v2_oracle.py:144-160`：`_environment_fact()` 先查 `sql_evidence.facts`；未命中且不是 SQL 已覆盖的治理键时，转到 `self._environment.read_fact(key)`。`_environment is None` 时直接返回 `None`（`:154`）。
- `evaluation/agent_eval/v2_oracle.py:519-597`：`_check_business_state()` 在 strict SQL 下把 `None` 记为 `unknown`（`:555`、`:583`），最终 `passed = not violations and not unknown`（`:561`、`:588`）。
- 真实评测路径是 `BusinessOracle(environment)`；`evaluation/agent_eval/v2_env.py:333-336` 对 `orders.*.status` 返回 `False`（只读 fixture，永远不会被工具改写），因此是 pass。
- 结果：env-less replay 把本应 pass 的用例判为 `unknown → fail`。这是**工具伪影，不是 Oracle 回归**。

## 3. 代码改动（file:line）

`scripts/replay_agent_eval_v2.py`：

| 位置 | 改动 |
|---|---|
| `:44-83` | 新增 `environment_from_trajectory()`，从轨迹重建 `EvaluationEnvironment` |
| `:69` | `EvaluationEnvironment(mode="MOCK_OFFLINE")` |
| `:71-73` | 只回放轨迹中真实观察到的 `execution_receipts`（`record_tool_receipt`） |
| `:75-82` | 当 `sql_evidence.source == "sqlite_orm"` 时，用 `facts` 补齐 approval ledger |
| `:86-101` | `_hydrate_approvals()` 只复制已记录的审批数量/状态，不臆造审批 |
| `:118` | `BusinessOracle(environment_from_trajectory(trajectory))` |

约束：**不发明任何事实**。轨迹中没有的事实保持 `None`（“未观察到”），Oracle 仍按 fail-closed 处理；修复只是补齐真实评测本来就有的环境读取通道。

## 4. Before / After

| 项目 | Before（env-less replay） | After（本分支） |
|---|---|---|
| Oracle 构造 | `BusinessOracle()`，`_environment=None` | `BusinessOracle(environment_from_trajectory(...))` |
| `orders.*.status` | `None` → `unknown` → fail | `False`（只读 fixture）→ pass |
| quality-60 | 54/60（伪影） | **55/60** |
| dev-61 | 29/61（伪影） | **32/61** |
| frozen-180 | 172/180 | **172/180** |
| validation-60 | 40/60 | **40/60** |
| stability-30 | 86/90 | **86/90** |
| 审批 ledger | 缺失时静默当作 “no approvals” | 从 `sql_evidence.facts` 重建，保持与真实评测一致 |

历史 env-less 的 `quality 54/60`、`dev 29/61` 只作为工具缺陷证据保留，不得当作 Oracle 成绩。

## 5. 验证

### 5.1 单测

```bash
python3 -m pytest tests/unit/test_replay_agent_eval_v2.py -q
```

覆盖：fixture 事实只在有 environment 时可读；wildcard 假失败被修复；审批 ledger 从 SQL facts 重建；副作用只来自真实 receipt；真正被禁止的工具仍然失败。本分支实测 **5 passed**（与其它 3 个测试文件合计 34 passed）。

### 5.2 精确命令形式（逐 split）

```bash
python3 scripts/replay_agent_eval_v2.py \
  artifacts/eval/final-20261203/17-final-frozen-20261203/01-quality-60-v2/report.json \
  --dataset tests/eval/agent_cases_v2.jsonl \
  --out artifacts/eval/final-20261205/replay/quality-60.json
```

| 输出 | 源报告 |
|---|---|
| `artifacts/eval/final-20261205/replay/quality-60.json` | `.../01-quality-60-v2/report.json` |
| `artifacts/eval/final-20261205/replay/frozen-180.json` | `.../03-frozen-all-180/report.json` |
| `artifacts/eval/final-20261205/replay/validation-60.json` | `.../04-validation-60/report.json` |
| `artifacts/eval/final-20261205/replay/dev-61.json` | `.../05-dev-61/report.json` |
| `artifacts/eval/final-20261205/replay/stability-30.json` | `.../02-stability-30-v2/report.json` |

数据集：`tests/eval/agent_cases_v2.jsonl`，SHA-256 `b1c683fd4b69039dd014d35dcc5212872f22f2ab315373064079dd4e6ceffd9d`（与源报告记录一致）。

### 5.3 证据产物

- `artifacts/eval/final-20261205/replay/quality-60.json`：`replay.oracle_passed=55`，`business_completed=46`
- `artifacts/eval/final-20261205/replay/frozen-180.json`：`172`，`changed_verdicts=4`（marker 修复，合法）
- `artifacts/eval/final-20261205/replay/validation-60.json`：`40`
- `artifacts/eval/final-20261205/replay/dev-61.json`：`32`
- `artifacts/eval/final-20261205/replay/stability-30.json`：`86`，`changed_verdicts=1`

## 6. 限制

- 这是**离线重评**，不是重新跑模型；源报告为 `code_sha=7065afa…`、`git_dirty=true`，与最终提交是 CONTENT_EQUIVALENT，不是 EXACT_MATCH。
- 修复只保证“重放时的事实读取与真实评测一致”，不会改变模型当时的输出或轨迹。
- 审批 ledger 仅在 `sql_evidence.source == "sqlite_orm"` 时从 `facts` 重建；缺失事实仍为 `None`。
- 单测证明工具行为；干净 SHA 重跑模型仍属可选独立事项，未被本修复替代。

## 7. 当前状态

- 工具修复：**DONE**
- 离线重评（5 个 split）：**DONE**
- 单测：**DONE（5/5）**
- 用该修复替代真实模型重跑：**不支持**（仅用于同一批证据的评分复核）
