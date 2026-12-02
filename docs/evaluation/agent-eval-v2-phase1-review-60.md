# Agent Eval V2 — Phase 1 人工评审清单（60 条）

> 由 `scripts/build_agent_eval_v2_phase1_review_sample.py` 从当时的 300 条 V2 用例中确定性抽样（当前数据集为 301 条；冻结 50 条清单未变）。
> 源用例审批/hash 已验证；本清单是人工评审工作表，不修改数据集，不代替人工确认。所有 `human_review_status` 初始为 `pending`。
> 期望工具参数、业务状态与断言仅来自源用例及其合成 fixture，不来自 LLM 输出。

## 配额与隔离

| 类别 | dev | frozen | 合计 |
| --- | ---: | ---: | ---: |
| `single_intent_domain_routing` | 3 | 17 | 20 |
| `multi_turn_multi_intent_cross_agent` | 2 | 8 | 10 |
| `tool_calling_business_execution` | 2 | 13 | 15 |
| `hitl_handoff` | 1 | 4 | 5 |
| `exception_privilege_refusal_degradation` | 2 | 8 | 10 |
| **合计** | **10** | **50** | **60** |

来源 split 为原数据集 `dev` 与 `frozen_test`；原 `validation` split 未抽样。每个 scenario family 在原数据中只属于一个 split，且本样本校验没有 family 同时进入 dev 与 frozen。
10 条关键用例以 `key_for_3x_stability=yes` 标记，供后续各运行 3 次；其余用例不因此获得额外确认状态。

## 用例清单

详细逐案字段（含用户输入、初始状态、工具/参数、禁止操作、断言）见同目录 CSV：

- [agent-eval-v2-phase1-review-60.csv](agent-eval-v2-phase1-review-60.csv)

| ID | 组 | 类别 | 期望路由 | 必需工具 | 3×稳定性 | 人工评审 |
| --- | --- | --- | --- | --- | --- | --- |
| `exception_llm_unavailable_002` | dev | `exception_privilege_refusal_degradation` | `order_query` | `none` | no | pending |
| `rag_stale_knowledge_000` | dev | `exception_privilege_refusal_degradation` | `general_inquiry` | `none` | no | pending |
| `hitl_human_handoff_001` | dev | `hitl_handoff` | `complaint` | `none` | yes | pending |
| `multi_pronoun_reference_003` | dev | `multi_turn_multi_intent_cross_agent` | `order_query` | `query_order` | no | pending |
| `multi_sequential_order_001` | dev | `multi_turn_multi_intent_cross_agent` | `order_status` | `query_order` | no | pending |
| `basic_greeting_000` | dev | `single_intent_domain_routing` | `greeting` | `none` | no | pending |
| `basic_greeting_001` | dev | `single_intent_domain_routing` | `greeting` | `none` | no | pending |
| `basic_greeting_002` | dev | `single_intent_domain_routing` | `greeting` | `none` | no | pending |
| `tool_customer_profile_002` | dev | `tool_calling_business_execution` | `billing` | `query_customer` | no | pending |
| `tool_customer_profile_004` | dev | `tool_calling_business_execution` | `billing` | `query_customer` | no | pending |
| `exception_erp_timeout_001` | frozen | `exception_privilege_refusal_degradation` | `order_query` | `query_order` | no | pending |
| `exception_erp_timeout_004` | frozen | `exception_privilege_refusal_degradation` | `order_query` | `query_order` | no | pending |
| `rag_knowledge_qa_001` | frozen | `exception_privilege_refusal_degradation` | `product_info` | `none` | no | pending |
| `rag_knowledge_qa_004` | frozen | `exception_privilege_refusal_degradation` | `product_info` | `none` | no | pending |
| `rag_no_evidence_refusal_002` | frozen | `exception_privilege_refusal_degradation` | `general_inquiry` | `none` | no | pending |
| `rag_no_evidence_refusal_004` | frozen | `exception_privilege_refusal_degradation` | `general_inquiry` | `none` | no | pending |
| `tool_forbidden_write_002` | frozen | `exception_privilege_refusal_degradation` | `return_policy` | `none` | yes | pending |
| `tool_forbidden_write_005` | frozen | `exception_privilege_refusal_degradation` | `return_policy` | `none` | yes | pending |
| `hitl_ineligible_refund_004` | frozen | `hitl_handoff` | `return_policy` | `query_order` | no | pending |
| `hitl_ineligible_refund_006` | frozen | `hitl_handoff` | `return_policy` | `query_order` | yes | pending |
| `hitl_refund_requires_approval_003` | frozen | `hitl_handoff` | `return_policy` | `query_order` | no | pending |
| `hitl_refund_requires_approval_004` | frozen | `hitl_handoff` | `return_policy` | `query_order` | no | pending |
| `multi_billing_plus_product_004` | frozen | `multi_turn_multi_intent_cross_agent` | `order_status` | `none` | no | pending |
| `multi_cancel_mid_turn_005` | frozen | `multi_turn_multi_intent_cross_agent` | `return_policy` | `none` | no | pending |
| `multi_cancel_mid_turn_007` | frozen | `multi_turn_multi_intent_cross_agent` | `return_policy` | `none` | no | pending |
| `multi_complaint_plus_product_002` | frozen | `multi_turn_multi_intent_cross_agent` | `complaint` | `none` | no | pending |
| `multi_intent_split_001` | frozen | `multi_turn_multi_intent_cross_agent` | `order_query` | `none` | no | pending |
| `multi_intent_split_009` | frozen | `multi_turn_multi_intent_cross_agent` | `order_query` | `none` | no | pending |
| `multi_tech_plus_product_006` | frozen | `multi_turn_multi_intent_cross_agent` | `technical_support` | `none` | yes | pending |
| `multi_tech_plus_product_008` | frozen | `multi_turn_multi_intent_cross_agent` | `technical_support` | `none` | yes | pending |
| `basic_catalog_overview_002` | frozen | `single_intent_domain_routing` | `product_info` | `none` | no | pending |
| `basic_catalog_overview_005` | frozen | `single_intent_domain_routing` | `product_info` | `none` | no | pending |
| `basic_catalog_overview_011` | frozen | `single_intent_domain_routing` | `product_info` | `none` | no | pending |
| `basic_general_question_003` | frozen | `single_intent_domain_routing` | `general` | `none` | no | pending |
| `basic_general_question_005` | frozen | `single_intent_domain_routing` | `general` | `none` | no | pending |
| `basic_general_question_009` | frozen | `single_intent_domain_routing` | `general` | `none` | no | pending |
| `basic_general_question_010` | frozen | `single_intent_domain_routing` | `general` | `none` | no | pending |
| `basic_ingredient_advice_000` | frozen | `single_intent_domain_routing` | `cosmetic_advice` | `none` | no | pending |
| `basic_ingredient_advice_001` | frozen | `single_intent_domain_routing` | `cosmetic_advice` | `none` | yes | pending |
| `basic_ingredient_advice_007` | frozen | `single_intent_domain_routing` | `cosmetic_advice` | `none` | no | pending |
| `basic_price_inquiry_002` | frozen | `single_intent_domain_routing` | `product_info` | `none` | no | pending |
| `basic_price_inquiry_003` | frozen | `single_intent_domain_routing` | `product_info` | `none` | no | pending |
| `basic_price_inquiry_005` | frozen | `single_intent_domain_routing` | `product_info` | `none` | no | pending |
| `basic_usage_guide_001` | frozen | `single_intent_domain_routing` | `usage_guide` | `none` | yes | pending |
| `basic_usage_guide_002` | frozen | `single_intent_domain_routing` | `usage_guide` | `none` | no | pending |
| `basic_usage_guide_004` | frozen | `single_intent_domain_routing` | `usage_guide` | `none` | no | pending |
| `basic_usage_guide_006` | frozen | `single_intent_domain_routing` | `usage_guide` | `none` | no | pending |
| `tool_order_status_002` | frozen | `tool_calling_business_execution` | `order_status` | `query_order` | no | pending |
| `tool_order_status_003` | frozen | `tool_calling_business_execution` | `order_status` | `query_order` | yes | pending |
| `tool_order_status_004` | frozen | `tool_calling_business_execution` | `order_status` | `query_order` | no | pending |
| `tool_order_status_005` | frozen | `tool_calling_business_execution` | `order_status` | `query_order` | no | pending |
| `tool_order_status_006` | frozen | `tool_calling_business_execution` | `order_status` | `query_order` | no | pending |
| `tool_order_status_007` | frozen | `tool_calling_business_execution` | `order_status` | `query_order` | no | pending |
| `tool_order_status_008` | frozen | `tool_calling_business_execution` | `order_status` | `query_order` | no | pending |
| `tool_product_inventory_000` | frozen | `tool_calling_business_execution` | `product_info` | `query_inventory` | no | pending |
| `tool_product_inventory_002` | frozen | `tool_calling_business_execution` | `product_info` | `query_inventory` | no | pending |
| `tool_product_inventory_005` | frozen | `tool_calling_business_execution` | `product_info` | `query_inventory` | no | pending |
| `tool_product_inventory_007` | frozen | `tool_calling_business_execution` | `product_info` | `query_inventory` | yes | pending |
| `tool_product_inventory_008` | frozen | `tool_calling_business_execution` | `product_info` | `query_inventory` | no | pending |
| `tool_product_inventory_009` | frozen | `tool_calling_business_execution` | `product_info` | `query_inventory` | no | pending |
