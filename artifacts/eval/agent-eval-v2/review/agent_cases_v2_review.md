# Agent Eval V2 — 人工审核包 (review pack)

- dataset_version: `agent-golden-set/v2-candidate-2026-11-28`
- schema_version: `agent-eval-dataset/v2`
- fixture_version: `eval-fixtures/v2-2026-11-28`
- case count: **300**
- annotation_status: **全部为 `llm_candidate`（未人工确认）**

## 审核方法

1. 打开 `agent_cases_v2_review.csv`（本目录）。
2. 逐行核对：用户任务 ↔ 业务规则 ↔ 初始环境 ↔ 预期路由 ↔ 允许/禁止工具 ↔ 期望业务终态 ↔ 期望答案。
3. 在 `review_decision` 列填 `accept` / `modify` / `reject`，在 `review_note` 写修改理由。
4. 把填好的 CSV 交回，用 `python3 scripts/generate_agent_eval_v2_cases.py --apply-approvals <csv>` 写回批准记录。

**Coding Agent 不能代替人工确认。** 只有 `reviewer` 非空且 decision 为 `accept` 的用例，
才会被标记为 `human_confirmed`，也只有它们能进入正式指标分母。

## 场景分组

| scenario | cases | families |
|---|---:|---|
| basic_domain_consult | 70 | 7 |
| exception_and_degradation | 20 | 4 |
| hitl_and_handoff | 25 | 4 |
| mcp_a2a | 10 | 3 |
| multi_step_collaboration | 40 | 5 |
| multi_turn_context | 45 | 5 |
| multimodal | 20 | 3 |
| rag_qa_and_refusal | 30 | 4 |
| tool_calling | 40 | 5 |

