# Xander 批量确认清单（2026-12-02）

这些行全部仍是 `DRAFT_UNVERIFIED` + `llm_suggested` 模型候选；仓库、PR、
Issue 中均未找到 Xander 的实际判定，因此**没有**人工金标，也没有正式检索分数。
请逐行确认或覆盖模型建议；确认后将 `label_status` 改为 JUDGED/EXCLUDED，
写入 `annotation_method=human`、`annotator=Xander`、`reviewed_at`。
只有提问、没有答案的 FAQ 不能作为答案证据。

| query_id | query | doc_id | 类别 | 需确认原因 | 模型建议 |
|---|---|---|---|---|---|
| cand_policy_01 | 优惠券抵扣的部分退款时会退还优惠券吗？ | faq_00626 | policy | QUESTION_ONLY_FAQ_NO_ANSWER_BODY | JUDGED/2 |
| cand_policy_02 | 我买了两件只退一件，部分退款怎么操作？ | faq_00629 | policy | QUESTION_ONLY_FAQ_NO_ANSWER_BODY | JUDGED/2 |
| cand_policy_03 | 产品用了过敏可以退吗？需要提供什么证明？ | faq_00631 | policy | QUESTION_ONLY_FAQ_NO_ANSWER_BODY | JUDGED/2 |
| cand_policy_04 | 快递可以放在驿站或快递柜吗？ | faq_00633 | policy | QUESTION_ONLY_FAQ_NO_ANSWER_BODY | JUDGED/2 |
| cand_policy_05 | 化妆品功效宣称需要备案吗？ | scene_00961 | policy | WEAK_OR_TOPICALLY_CLOSE | JUDGED/2 |
| cand_policy_06 | 产品标签需要标注哪些内容？ | scene_00965 | policy | WEAK_OR_TOPICALLY_CLOSE | JUDGED/1 |
| cand_product_07 | 白金美白精华乳和燕麦舒缓修护霜有什么区别？ | faq_00003 | product | QUESTION_ONLY_FAQ_NO_ANSWER_BODY | JUDGED/2 |
| cand_product_08 | 男生混合性皮肤想去角质，有推荐吗？ | faq_00005 | product | QUESTION_ONLY_FAQ_NO_ANSWER_BODY | JUDGED/2 |
| cand_product_09 | 想买一套保湿护肤套装，有什么推荐？ | faq_00007 | product | QUESTION_ONLY_FAQ_NO_ANSWER_BODY | JUDGED/2 |
| cand_product_10 | 新人首单有什么优惠？ | faq_00002 | product | QUESTION_ONLY_FAQ_NO_ANSWER_BODY | JUDGED/2 |
| cand_product_11 | 炎热季节红血丝敏感，需要换什么护肤品？ | faq_00008 | product | QUESTION_ONLY_FAQ_NO_ANSWER_BODY | JUDGED/2 |
| cand_rewrite_12 | 面膜敷完要不要洗脸，能不能敷着睡觉？ | faq_01254 | rewrite | QUESTION_ONLY_FAQ_NO_ANSWER_BODY | JUDGED/2 |
| cand_rewrite_13 | 护肤品在车里暴晒一天还能继续用吗？ | faq_01253 | rewrite | QUESTION_ONLY_FAQ_NO_ANSWER_BODY | JUDGED/2 |
| cand_rewrite_14 | 过敏期间是不是所有护肤品都得停，只用清水？ | faq_01258 | rewrite | QUESTION_ONLY_FAQ_NO_ANSWER_BODY | JUDGED/2 |
| cand_rewrite_15 | 氨基酸保湿剂和甘油叠加会不会打架？ | faq_01256 | rewrite | QUESTION_ONLY_FAQ_NO_ANSWER_BODY | JUDGED/2 |
| cand_rewrite_16 | 曲酸和戊二醇一起用会不会有冲突？ | faq_01251 | rewrite | QUESTION_ONLY_FAQ_NO_ANSWER_BODY | JUDGED/2 |
| cand_near_distractor_17 | 曲酸和戊二醇可以一起用吗？ | faq_01256 | near_distractor | QUESTION_ONLY_FAQ_NO_ANSWER_BODY | JUDGED/0 |
| cand_near_distractor_18 | 燕麦舒缓修护霜适合混合性皮肤吗？ | faq_00005 | near_distractor | QUESTION_ONLY_FAQ_NO_ANSWER_BODY | JUDGED/0 |
| cand_near_distractor_19 | 蜜白精华乳和燕麦霜的区别是什么？ | faq_00008 | near_distractor | QUESTION_ONLY_FAQ_NO_ANSWER_BODY | JUDGED/0 |
| cand_near_distractor_20 | 透明质酸过敏的替代成分是什么？ | derm_000002 | near_distractor | WEAK_OR_TOPICALLY_CLOSE | JUDGED/0 |
| cand_near_distractor_21 | 部分退款多久到账？ | faq_00629 | near_distractor | QUESTION_ONLY_FAQ_NO_ANSWER_BODY | JUDGED/0 |
| cand_no_answer_22 | 订单 ORD20260101010 的退款什么时候到账？ | faq_00629 | no_answer | QUESTION_ONLY_FAQ_NO_ANSWER_BODY | EXCLUDED/None |
| cand_no_answer_23 | 我的账户为什么被风控冻结？ | faq_00001 | no_answer | QUESTION_ONLY_FAQ_NO_ANSWER_BODY | EXCLUDED/None |
| cand_no_answer_24 | 客服工单 CS-20261202 的处理进度如何？ | faq_01877 | no_answer | QUESTION_ONLY_FAQ_NO_ANSWER_BODY | EXCLUDED/None |
| cand_no_answer_25 | 该地区仓库今天几点截单？ | faq_00628 | no_answer | QUESTION_ONLY_FAQ_NO_ANSWER_BODY | EXCLUDED/None |
| cand_no_answer_26 | 退款金额 586 元的审批人是谁？ | faq_00631 | no_answer | QUESTION_ONLY_FAQ_NO_ANSWER_BODY | EXCLUDED/None |

## 判定口径

- `QUESTION_ONLY_FAQ_NO_ANSWER_BODY`：语料正文只有提问、没有答复，不能当答案证据；应确认 EXCLUDED 或另选有答复的文档。
- `WEAK_OR_TOPICALLY_CLOSE`：法规摘要只间接覆盖，或近似句式/对象不同；请确认 grade 0/1/2。
- `NO_ANSWER_EXCLUSION_TO_CONFIRM`：请确认语料确无该事实（无答案时系统应拒答）。

相关集未 closed 前不计算 Recall/NDCG。
