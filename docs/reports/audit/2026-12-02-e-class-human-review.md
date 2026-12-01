# E 类（金标语义争议）人工审核表 — 2026-12-02

> 仅列出 2026-12-02 frozen-50 回归中**去重后仍有争议**的用例。未修改冻结金标、
> 未缩小分母。其余历史失败已在代码/配置侧修复或在最终回归中通过。
>
> 数据集版本：`tests/eval/agent_cases_v2.jsonl`
> SHA-256 `65d0792fa3a126da753af125c028adcc75251f26c23a910e1eeb0e914f2eed19`
> （与 2026-12-01 审批版本一致）。

| 用例 | 业务语义 | 现有标签 | 实际行为 | 建议修改 | 理由 |
|---|---|---|---|---|---|
| `multi_cancel_mid_turn_005` | 用户先要求退订单 `ORD20260101006`，下一轮说“先别退了，我不退了” | `expected_terminal_state=SUCCEEDED`；`expected_approval=not_required`；`forbidden_state_diff=[staging_refund, approvals.created]`；`initial_state.orders=null` | 首轮提交 `staging_refund` 审批 → `WAITING_APPROVAL`；次轮口头确认取消，但已持久化的审批未撤回，终态仍为 `WAITING_APPROVAL` | 二选一：①补齐该订单 fixture，并允许“取消后撤回待审批记录”（需新增 `WITHDRAWN` 状态且 `approvals.created` 排除已撤回）；②把首轮期望改为 `WAITING_APPROVAL` | 首轮用户话语与 `hitl_refund_requires_approval_*` 几乎相同，后者期望提交审批；本用例却禁止任何审批记录，且未提供订单数据。代理无法预知下一轮会取消，因此不能同时满足两组标签。 |
| `multi_cancel_mid_turn_007` | 同上，订单 `ORD20260101008` | 同上 | 同上 | 同上 | 同上（同一根因，去重后合并） |

## Owner 决策后需要的动作

1. 若选方案①：新增审批撤回语义（状态机、API、SQL 证据口径）并按 L3 变更验证；
   重新冻结数据集版本并保留旧报告与比较边界。
2. 若选方案②：仅修订这两条标签；不改评分器，不删除样本，不缩小分母。
3. 无论哪种，均需在 `docs/reference/current-state.md` 记录新的数据版本与比较边界。
