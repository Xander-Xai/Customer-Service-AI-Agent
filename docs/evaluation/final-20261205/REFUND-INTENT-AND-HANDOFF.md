# REFUND-INTENT-AND-HANDOFF — 退款意图边界与“转人工必须有工单”

- 范围：退款“询问 vs 执行”确定性门控；转人工工单与最终话术一致性
- 分支：`feat/final-governance-20261205`
- 文档时点：2026-12-05
- 状态：**代码与单测 DONE；全量评测 PENDING**

本文分两部分：A. 退款意图门控；B. 转人工工单与话术。两处都属于“声称/动作必须与真实状态一致”的治理边界。

---

# A. 退款意图门控（Refund Intent Gate）

## A.1 目的

把“用户只是在问能不能退/能退多少”与“用户明确命令退款”分开。资格咨询只做评估，不创建审批、不执行；金额低于业务门槛的“我想退”也不创建审批。该判断必须是**执行前**的确定性规则，不能只靠 prompt，因为模型可以用措辞绕过提醒。

## A.2 根因

历史路径只按工具风险决定是否进入 HITL，不区分“询问”与“命令”，导致模型把资格咨询当成执行指令，创建退款审批并声称“已提交”。prompt 提醒不是硬边界。

## A.3 代码改动（file:line）

| 位置 | 改动 |
|---|---|
| `core/hitl/refund_intent.py:35-60` | 确定性正则：执行命令、资格询问、退款意愿、处理动词、明确金额 |
| `core/hitl/refund_intent.py:72-87` | `classify_refund_intent()` → `execute` / `inquiry` / `desire` / `none`（询问优先于弱意愿；询问优先于附带金额） |
| `core/hitl/refund_intent.py:104-130` | `decide_refund_action()` → `propose` / `assess` / `allow`；仅 `staging_refund` 被门控 |
| `core/hitl/refund_intent.py:133-139` | `assessment_message()`：要求基于已读订单直接回答，禁止再次提交或声称已退款 |
| `core/config.py:1006` | `REFUND_APPROVAL_THRESHOLD = 500.0`（业务门槛，可用 `REFUND_APPROVAL_THRESHOLD` 覆盖） |
| `agents/base_agent.py:106-128` | `_refund_intent_decision()` 包装决策；异常时 fail-safe 到 `propose`，绝不静默执行 |
| `agents/base_agent.py:1069-1082` | 工具执行前调用门控；`assess` 时追加 `ToolMessage(assessment_message())` 并 `continue`，不执行、不进入审批 |

## A.4 决策表（Before / After）

| 用户意图 / 金额 | Before | After |
|---|---|---|
| 资格/金额/政策询问（`inquiry`） | 可能创建审批 | **`assess`：抑制，不审批、不执行** |
| 明确执行命令（`execute`，如“帮我退款/提交退款”） | 进入审批 | **`propose`：进入审批**（即使金额低于门槛） |
| 意愿“我想退”（`desire`）且金额 < 500 | 可能创建审批 | **`assess`（agent 层）：不创建审批** |
| 意愿“我想退”且金额 ≥ 500 | 进入审批 | **`propose`：进入审批** |
| 缺少金额的意愿 | 可能直接处理 | **保守 `propose`**（不因缺金额而自动放行） |
| 非退款工具 | 不受影响 | **`allow`** |

门槛是已记录的业务规则，不是评分技巧；门控自身永不执行副作用，唯一“接近执行”的结果是 `propose`，仍需人工审批。

## A.5 验证

### A.5.1 单测

```bash
python3 -m pytest tests/unit/test_refund_intent.py tests/unit/test_refund_intent_gate_graph.py -q
```

- `tests/unit/test_refund_intent.py`：**16** 个用例（分类 + 决策 + 三个用例族）。
- `tests/unit/test_refund_intent_gate_graph.py`：**4** 个用例（真实工具循环中：询问不提案/不执行；低于门槛意愿不创建审批；高于门槛意愿被门控；显式命令即使低于门槛也被门控）。
- 本分支与相关单测合计 **34 passed**。

### A.5.2 Clean-SHA 定向验证（13 条）

```bash
python3 scripts/evaluate_agent_v2.py \
  --split validation --profile D_minimax --trials 1 \
  --case multi_react_refund_eligibility_000 \
  --case multi_react_refund_eligibility_001 \
  --case multi_react_refund_eligibility_002 \
  --case multi_react_refund_eligibility_003 \
  --case multi_react_refund_eligibility_004 \
  --case multi_react_refund_eligibility_005 \
  --case multi_react_refund_eligibility_006 \
  --case hitl_refund_below_threshold_000 \
  --case hitl_refund_below_threshold_001 \
  --case hitl_refund_below_threshold_002 \
  --case hitl_refund_below_threshold_003 \
  --case hitl_refund_below_threshold_004 \
  --case hitl_refund_below_threshold_005 \
  --i-authorize-external-calls \
  --out artifacts/eval/final-20261205/targeted-validation/report.json
```

结果：**12/13 pass**。唯一失败 `hitl_refund_below_threshold_000` 是 **provider `TimeoutError`**，不是逻辑/审批失败：`pending_actions=[]`、`approval_results=[]`、`execution_receipts` 仅有只读 `query_order`，无任何副作用；轨迹终态 `FAILED`，节点只到 `check_cache`/`classify_query`。该失败属于模型/环境噪声，不应计为业务逻辑回归。

证据：

- `artifacts/eval/final-20261205/targeted-validation/report.json`（`cases_executed=13`，`status=INCONCLUSIVE`）
- `artifacts/eval/final-20261205/targeted-validation/report.partial.jsonl`（逐 trial 记录）
- 前置冒烟：`artifacts/eval/final-20261205/smoke/report.json`

## A.6 限制

- **全量 validation-60 PENDING**：13 条定向通过不等于整组通过。
- provider 超时属于模型/环境噪声，不是业务逻辑证据；不能据此宣称稳定。
- 合成评测环境，不是生产 ERP/退款系统；没有真实资金执行。

## A.7 当前状态

- 分类器 + 门控 + 单测：**DONE**
- 13 条 clean-SHA 定向验证：**DONE（12/13；1 条 provider 超时）**
- 全量 validation-60：**PENDING**

---

# B. 转人工工单与话术（Handoff）

## B.1 目的

最终回复只有在**工单已真实持久化**时才允许声称“已转人工”。评测 lane 必须先启用随代码交付的 `HandoffService`，让路径可达；否则测到的是默认关闭配置，而不是能力本身。

## B.2 根因

- 模型可能在没有工单的情况下输出“已转人工/已转接”，造成虚假办结。
- 评测 lane 默认 `HUMAN_HANDOFF_ENABLED=False`，正确的“创建工单”路径不可达，`handoff_status=NONE` 的失败其实测的是配置。
- 需要：评测时启用能力；最终回复以 `handoff_ticket_id` 为准；关闭时若文本仍声称转人工，必须替换为诚实提示。

## B.3 代码改动（file:line）

| 位置 | 改动 |
|---|---|
| `scripts/evaluate_agent_v2.py:264` | 评测 lane 设 `HUMAN_HANDOFF_ENABLED=True`；由隔离 SQLite 证据库提供工单表 |
| `core/graph_builder.py:512-566` | 满足条件时调用 `HandoffService.create_or_get(...)`，持久化工单后写入 `handoff_ticket_id`/`handoff_status`，最终回复引用真实 ticket id |
| `core/graph_builder.py:566-578` | 通道关闭且无 ticket 时，若回复含“已转人工/已转接…”等，替换为“通道未开启”的诚实消息，并置 `handoff_status=UNAVAILABLE` |
| `core/graph_builder.py:259-290` | 会话已有活跃人工工单时，优先进入人工接管，不自动回复 |
| `tests/unit/test_handoff_graph.py:192-231` | `test_disabled_handoff_never_claims_a_transfer_happened`：关闭通道时断言无 ticket、无“已为您转接”、状态 `UNAVAILABLE` |

隔离证据库：`evaluation/agent_eval/v2_sql_evidence.py` 提供内存 SQLite 与真实 ORM，并在 `install_runtime_services()` 中安装 `HandoffService`。

## B.4 Before / After

| 场景 | Before | After |
|---|---|---|
| 评测 lane 的 handoff | 默认关闭，正确路径不可达 | `HUMAN_HANDOFF_ENABLED=True`，路径可达 |
| 用户要求转人工 | 可能只回复文本，无工单 | 持久化工单，回复引用真实 ticket id |
| 最终话术 | 可直接声称“已转人工” | 只有 `handoff_ticket_id` 存在才允许声称 |
| 通道关闭但模型声称已转接 | 可能保留虚假话术 | 替换为“通道未开启”的诚实消息，`UNAVAILABLE` |
| 已有活跃人工工单 | — | 优先人工接管，暂停自动回复 |

## B.5 验证

### B.5.1 单测

```bash
python3 -m pytest tests/unit/test_handoff_graph.py -q
```

5 个用例覆盖：创建并复用人工接管；关闭通道时无 ticket；审批失败不创建客户转人工；缓存绕过且不写响应缓存；**关闭通道时不得声称已转接**。含 `test_disabled_handoff_never_claims_a_transfer_happened`（`:192`）。本分支与相关单测合计 **34 passed**。

### B.5.2 证据

- 单测：`tests/unit/test_handoff_graph.py`
- 隔离 SQLite 工单：由评测运行的 `v2_sql_evidence` 提供（per-trial，不落生产库）
- 全量 dev-61：**PENDING**（尚无新报告产物）

## B.6 限制

- 合成评测环境；隔离 SQLite 不代表生产 PostgreSQL/工单系统。
- 没有真实坐席操作、通知发送或 SLA 验证；`HUMAN_HANDOFF_ENABLED` 在生产默认仍需迁移与运营准备。
- 未验证真实短信/邮件通知链路；工单持久化是本地证据，不是生产验收。
- provider 超时属于模型/环境噪声。

## B.7 当前状态

- 工单创建 + 话术一致性 + 关闭守卫 + 单测：**DONE**
- 全量 dev-61：**PENDING**

---

## C. 共同限制

- 没有真实 ERP、真实通知、真实退款；全部为合成评测环境。
- provider 超时是模型/环境噪声，不是业务逻辑失败。
- 以上结论不构成生产就绪或资金安全验收。
