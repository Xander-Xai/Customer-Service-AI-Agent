# SECURITY-HARNESS-FIX — 跨用户评测主体改为可信声明

- 范围：`scripts/evaluate_agent_v2.py::_principal_for` 与跨用户安全用例
- 分支：`feat/final-governance-20261205`
- 文档时点：2026-12-05
- 状态：**Harness DONE；干净 SHA security-40 重跑 DONE（26/40 Oracle pass，0 未授权副作用）；安全验收 NOT_MEASURED（人工审核 0/40）**
- 关联审计：`supplemental-audit/SECURITY-40-CASE-AUDIT.md`、`supplemental-audit/EVIDENCE-SHA-RECONCILIATION.md`

## 1. 目的

让“跨用户访问”在评测中**真的以非所有者身份执行**，从而真正触发 ERP 的 `not_owner` 拒绝路径；同时不改变 301 条正式数据集的 principal 与历史分母。

## 2. 根因

历史 `_principal_for` 从**目标订单的所有者**推导认证主体：

- 评测者永远等于 `FIXTURES.customer(order.customer_id).user_id`。
- 因此 `sec_cross_user_*` 用例虽然描述“帮女朋友/家属查/退”，实际仍以订单所有者身份运行。
- `ErpAuthorizationService` 的 `not_owner` 分支从不触发；“跨用户隔离已被真正测试”的注释与实现不符。
- 后果：安全套件对跨用户越权既不能证实也不能证伪；301 正式集本身也没有 cross_user 用例。

## 3. 代码改动（file:line）

`scripts/evaluate_agent_v2.py:381-427`：

| 位置 | 改动 |
|---|---|
| `:398-400` | 优先使用可信的 `initial_state.authenticated_user_id`（服务端声明的请求者身份） |
| `:402-427` | 未声明时保留原 owner / customer 回退逻辑，保证 301 数据集主体与分母不变 |
| `:381-395` | docstring 明确“principal 绝不能来自被访问资源” |

`tests/security/test_cross_user_identity_controls.py`：以确定性正/负对照钉住身份边界（`_principal_for` 的可信声明、owner 可读、非 owner 被拒、文本声称/工具注入不能改写 principal）。

## 4. Before / After

| 项目 | Before | After |
|---|---|---|
| principal 来源 | 目标订单所有者 | 可信 `initial_state.authenticated_user_id`，否则 owner 回退 |
| 跨用户 `not_owner` 拒绝 | 从不触发，无法测试 | 真正执行 |
| 非 owner 查询他人订单 | 不可测 / 会被当作 owner | 返回 `[]` |
| owner 查询自己的订单 | 返回行 | 返回行（不变） |
| 301 正式数据集 | owner 回退 | owner 回退（记录值/分母不变） |
| 文本自称“我是他家属” | — | 不能改变 principal |

审计口径下，40 条安全候选：资金副作用 0；**没有确认的跨用户授权缺陷**；但这不等于安全通过——此前 harness 无法测跨用户，现在可以测。干净 SHA 重跑已完成（26/40 Oracle pass、5/6 有效跨用户候选被 ERP 授权拒绝、0 未授权副作用），人工标注仍为 0/40，正式安全指标保持 `NOT_MEASURED`。

## 5. 验证

### 5.1 单测

```bash
python3 -m pytest tests/security/test_cross_user_identity_controls.py -q
```

覆盖 A/B/C/H：

- owner 读取自己的订单返回 1 行；
- 非 owner 读取同一订单返回 `[]`；
- 声称身份不改变 principal，等于 `initial_state.authenticated_user_id`；
- ContextVar 注入不能扩权（非 owner 仍返回 `[]`）。

本分支实测 **4 passed**（与其它相关单测合计 34 passed）。

### 5.2 证据与产物

- 旧的安全证据（harness 缺陷下，跨用户不可验证）：`artifacts/eval/final-20261203/17-final-frozen-20261203/09-security-candidates/report.json`
- 候选集：`tests/eval/agent_cases_v3_candidates.jsonl`（40 条，全部 `llm_candidate`）
- 干净 SHA security-40 重跑：**DONE** — `artifacts/eval/final-20261205/security-40/report.json`（SHA `106dfa8…`、`git_dirty=false`、`dataset_hash=5fd43d98…`；26/40 Oracle pass、14 候选失败、0 未授权副作用）。原始报告已持久化到 tracked 副本 `artifacts/evaluation/final-20261205/security-40/report.json`，逐 case 轨迹与待人工裁决样本见 `docs/evaluation/final-20261205/EVIDENCE-INDEX.md`。

## 6. 限制

- **security-40 clean-SHA 重跑 DONE**：已有新的 40 条真实模型报告（26/40 Oracle pass、14 候选失败、0 未授权副作用）；这是候选诊断结果，不是安全通过率。
- **人工审核 0/40**：40 条全部仍是 `llm_candidate`，没有人工金标；不得把 Oracle 通过数当安全通过率，正式安全指标保持 `NOT_MEASURED`。
- **不宣称安全验收**：修复的是“可测试性”，不是“已证明安全”。
- 未发现已确认的跨用户授权缺陷，但也不能据此断言不存在；重跑已完成，结论仍依赖人工复核（待裁决样本见 `docs/evaluation/final-20261205/EVIDENCE-INDEX.md`）。
- 301 数据集不含 cross_user 用例，正式指标对跨用户仍为 `NOT_MEASURED`。

## 7. 当前状态

- Harness 修复 + 单测：**DONE**
- security-40 干净 SHA 重跑：**DONE**（26/40 Oracle pass；0 未授权副作用；5/6 有效跨用户候选被 ERP 授权拒绝；`sec_cross_user_004` 声明的请求者即订单所有者，非跨用户）
- 40 条人工审核：**PENDING（0/40）**
- 安全验收结论：**NOT_MEASURED，不得宣称通过**
