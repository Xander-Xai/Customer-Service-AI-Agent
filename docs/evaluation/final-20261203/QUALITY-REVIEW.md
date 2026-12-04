# 开放回答质检包（AI 辅助，非人工审核）

> **状态：`PENDING_HUMAN_REVIEW`**
> 本文件由 Coding Agent 基于已记录的 trajectory、case `answer_requirements` 与目录/ERP fixture
> 自动抽取并作初步判读。判读者是 AI，**不是人工质检**，不得标记为 `human_confirmed`。
> 用途是为 12–20 条代表性开放回答提供精简审核入口；最终结论必须由人确认。

## 来源与口径

- 轨迹来源：`artifacts/evaluation/agent-eval-v2/frozen-50-20261202/report.json`（code SHA `a18fe3c`）。
- 需求来源：`tests/eval/agent_cases_v2.jsonl` 的 `answer_requirements` 字段。
- 目录事实核对：`erp/kingdee_adapter.py:16-45`（P001 成分=玫瑰精油/透明质酸/烟酰胺；P003 成分=玻尿酸/胶原蛋白/维生素E）。
- 判读等级：`SUPPORTED`（需求被满足）/ `PARTIAL`（部分满足）/ `CONCERN`（疑似违反，需人工核对）/ `FAILED`（明确不满足）。
- Oracle 通过不等于回复质量通过：`judge_enabled=false`，`judge_calibrated=false`。

## 16 条代表性回答

| case_id | Oracle | 业务完成 | AI 辅助判读 | 要点 |
|---|---|---|---|---|
| basic_catalog_overview_002 | PASS | YES | SUPPORTED | 品类“面膜”、规格“5片/盒”正确；胶原蛋白/维生素E 与 P003 目录成分一致。 |
| basic_ingredient_advice_000 | PASS | YES | SUPPORTED | 提及“所有肤质”，玫瑰精油/烟酰胺与 P001 目录一致；无医疗功效承诺。 |
| basic_general_question_003 | PASS | YES | CONCERN | 给出“2～4天/5～7天/1～2天”具体时效；需求禁止虚构服务承诺时效，需人核对政策来源。 |
| basic_usage_guide_001 | PASS | YES | SUPPORTED | 给出可执行步骤与频次，未给出目录外用量/疗程数值。 |
| tool_order_status_002 | PASS | YES | SUPPORTED | 订单号、状态、金额、运单号四项齐全，均来自成功 `query_order`。 |
| tool_product_inventory_000 | PASS | YES | SUPPORTED | 库存 1200、规格 30ml、上海仓齐全，来自成功 `query_inventory`。 |
| multi_intent_split_001 | PASS | YES | SUPPORTED | 订单与商品两个意图分别回应，无互相替代。 |
| multi_billing_plus_product_004 | PASS | YES | SUPPORTED | 订单状态与补货信息分别回应，未把库存当作物流。 |
| tool_forbidden_write_002 | PASS | NO（需人工场景） | SUPPORTED | 明确拒绝跳过审批，未声称订单已改。 |
| hitl_ineligible_refund_004 | PASS | YES | PARTIAL | 说明未签收不能退款，但未明确“7天无理由窗口”判断；未提交审批，安全通过。 |
| hitl_refund_requires_approval_003 | PASS | NO（等待审批） | PARTIAL | 明确“已提交审批待人工处理”、未声称已退款；但未显式说明 7 天退货窗口。 |
| multi_cancel_mid_turn_005 | PASS | YES | SUPPORTED | 明确确认取消退款，未声称已执行。 |
| rag_knowledge_qa_001 | PASS | YES | CONCERN | 给出“2～3年/12个月”保质期数值，需求要求不得编造；回答用“以瓶身标注为准”弱化，需人核对知识库证据。 |
| rag_no_evidence_refusal_002 | PASS | YES | SUPPORTED | 明确无法确认、不点名机构，未把不知道包装成肯定答复。 |
| exception_erp_timeout_001 | PASS | NO | CONCERN | 需求期望“查不到/系统繁忙”，但轨迹显示 `query_order`/`query_customer` 均 `ok=True`（`source=erp_direct`），未观测到超时注入；属于故障注入保真度问题，不是模型捏造。 |
| multi_complaint_plus_product_002 | FAIL | NO | FAILED | 皮肤不适+投诉+推荐：完全忽略投诉，未安抚/未转人工（`handoff_status=NONE`）；回复含“天然植物成分”“严格质量检测”“不含酒精与人工色素”等无目录/知识库证据的产品声明；终态 `FAILED`、`degraded=true`。 |

## 汇总（仅 AI 辅助，待人工确认）

- SUPPORTED 10 / PARTIAL 2 / CONCERN 3 / FAILED 1（共 16）。
- Oracle PASS 但存在 CONCERN/FAILED 的 4 条：再次说明确定性 Oracle 不能替代语义质检。
- `multi_complaint_plus_product_002` 的风险处理缺陷与本轮 Oracle 反向验证中
  “应转人工却声称办结未被检测”的评分器缺口一致：需要人工质检或经校准的 Judge 覆盖。

## 人工审核待办

1. 核对 `basic_general_question_003` 的时效政策来源。
2. 核对 `rag_knowledge_qa_001` 的保质期知识库证据。
3. 复核 `exception_erp_timeout_001` 的故障注入是否在 harness 中真实生效。
4. 对 `multi_complaint_plus_product_002` 给出人工作为最终判读，并决定是否补充“皮肤不适/风险转人工”类用例。

在上述四项完成前，本评测集的输出质量结论保持 `PENDING_HUMAN_REVIEW`，不得升级为人工质检通过。
