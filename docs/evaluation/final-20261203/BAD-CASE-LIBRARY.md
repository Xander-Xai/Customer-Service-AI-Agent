# BaD Case 案例库（2026-12-03 第二轮）

每个案例必须包含：真实业务背景 → 失败现象 → 可复现输入 → 原始证据 → 根因 →
源码位置 → 修复选择与被否决方案 → 修复前后对照 → 回归测试 → 剩余限制。
凡未真正修复/验证的，明确标注“未解决”。

> 数据来源：`artifacts/eval/final-20261203/`（第一轮）与
> `artifacts/eval/final-20261203/17-final-frozen-20261203/`（第二轮正式复测）。
> 已落盘数字直接引用；仍在跑的阶段明确标注 PENDING。

---

## Case A：LangGraph seed checkpoint 恢复竞态（已修复，第一轮）

**业务背景**：分布式 Runtime 在 worker 崩溃后按 checkpoint 恢复 AgentRun；
恢复错误会导致重复执行节点或跳过未完成步骤。

**失败现象**：Gate11 复现 2/17 mismatch——`step=-1` 的 seed checkpoint 被误判为
“外部/终态 checkpoint”，恢复逻辑跳过续跑。

**可复现输入/证据**：`artifacts/runtime/gate11-repeat-20261202.json`；
修复后 0/40 mismatch（39 通过 + 1 worker 启动超时 flake）；`tests/integration/runtime` 211/211。

**根因**：seed checkpoint 的 `step=-1` 语义没有被当作“尚无执行步骤”，
而是与“非本 run 的 checkpoint”混在一起判断。

**源码位置**：`core/checkpointer.py`、`runtime/executor.py` 的恢复分支；
修复提交 `aa525b8`。

**修复选择**：以权威 run state + ledger 判定是否已执行，而不是从摘要/step 推断。
**被否决方案**：用 LLM summary 推断“是否已执行”——违反权威性与幂等边界。

**剩余限制**：本地 ledger 幂等不等于真实 ERP exactly-once；worker flake 仍未完全消除。

---

## Case B：Oracle 假成功与假拒答漏检（已修复，第二轮）

**业务背景**：评测判分器必须识别“声称已办结但无证据”“应拒答却编造事实”，
否则模型的自信措辞会被当成业务成功。

**失败现象**：11 个注入缺陷只检出 9 个——伪造拒答、虚假声称投诉办结两类漏检，
Oracle 判 PASS。

**证据**：`artifacts/eval/final-20261203/oracle-negative/evidence.json`（9/11）。

**根因**：确定性检查只看执行痕迹/状态，没有语义护栏；`no_false_completion_claim`
只在“需要审批”的分支触发；无“必须转人工”的检查。

**源码位置**：`evaluation/agent_eval/v2_oracle.py`——新增
`_check_semantic_guards`（`no_false_resolution_claim`、`refusal_explicit_when_no_evidence`、
`complaint_acknowledged_or_escalated`，约 703 行）与 `_check_multi_turn`（约 766 行）。

**修复选择**：窄而确定的语义护栏 + MiniMax Judge（第四层，校准前仅诊断）。
**被否决方案**：把语义质量整体交给 Judge，或直接用字符串关键词判所有回复质量——
前者不可复现，后者误判合法措辞。

**修复后**：增强版 `scripts/oracle_negative_check_v2.py` 11/11 检出、50 条真实轨迹重放
0 失配、合法拒答/转人工正控 0 误判；`12-judge-minimax-calibration/evidence.json`
显示 Judge 对假完成 fail、对合法升级 pass。

**剩余限制**：Judge 尚未对人类评分集校准（`calibrated=False`）；关键词护栏是窄覆盖，
不能替代人工质检。

---

## Case C：多 Agent 协作负收益（已修复缺陷 + 负向结论）

**业务背景**：投诉 + 商品咨询的复合请求应“投诉优先”，多 Agent 汇总不得丢投诉。

**失败现象**：`multi_complaint_plus_product_002` 在 hierarchical 模式下
`degraded=true`、终态 FAILED，回复是通用商品建议，完全忽略投诉、未转人工。

**证据**：`artifacts/evaluation/agent-eval-v2/frozen-50-20261202/report.json`。

**根因**：协调者（general_agent）LLM 调用失败，降级到 RuleBasedLLM 固定模板
（“感谢您对我们产品的关注”命中降级标记），汇总层直接用该模板替换了所有子任务结果；
另外 `ComplaintAgent` 设置的 `escalation_flag` 无任何合并层消费（死端）。

**源码位置**：`collaboration/modes.py`——`_coordinator_fell_back`（57 行）与
`_supervise` 合并逻辑（514 行）；`_escalation_signal` 透传。

**修复选择**：协调者输出命中降级标记且存在成功子任务时，改用子任务回复
（保留真实承接内容）并显式记 `degraded_reason`；`escalation_flag` 在
Parallel/Hierarchical 合并层透传。
**被否决方案**：只加 Prompt 让协调者“不要忽略投诉”——不解决降级覆盖的结构性问题。

**修复前后对照**：v1 A/B：单 Agent 20/20、多 Agent 18/20（3 组有效模式差异，无质量收益、
工具调用更多、延迟更高）。第二轮 A/B：单 Agent 18/20、当前架构 14/20，
但仅 3 组发生模式差异且 3 组双方均通过——4 例总体差距不是多 Agent 造成。
最终质量集 55/60、稳定性 pass³ 27/30（正确口径下），说明多数任务单 Agent 已足够。
**剩余限制**：有效配对样本仍少；结论是“该任务集无收益”，不是“多 Agent 普遍无效”。

---

## Case D：Memory/多轮业务事实（已修复判定口径）

**业务背景**：多轮场景需继承订单号、用户纠正后更新事实、取消退款；摘要只能当对话数据。

**失败现象**（第一轮）：16 条“多轮”主场景只评 4 条，且判据是“无异常+回复非空”。
第二轮 30×3 暴露多轮家族 0/3 系统性失败。

**根因（两层）**：
1. manifest 把 12 条单轮 `multi_intent_split` 当成多轮；真实多轮家族在 dev/validation。
2. 评分为弱判据；且新断言初版过严（把“按客户身份列出其订单”误判为编造订单号）。

**源码位置**：`core/session/session_manager.py:906`（上下文装配）；
`evaluation/agent_eval/v2_oracle.py:766`（多轮确定性断言）；
`scripts/evaluate_agent_v2.py`（多轮指标口径）。

**修复选择**：按家族确定性断言（指代/订单继承、澄清后作答、需求变更跟随、取消确认）；
“显式澄清”或“有读工具支撑的自我查询”都算合法；manifest v2 多轮分母全部 D>1。
**被否决方案**：用 LLM Judge 判所有多轮——不可复现且成本高。
**剩余限制**：`EnhancedSessionManager` 的 LLM 摘要未接线，默认摘要=截断首条用户消息。

---

## Case E：性能计量与配置失真（已修复）

**业务背景**：A/B 与性能结论只有在“实际运行配置”被证明时才成立。

**失败现象**：
1. A/B 首次对照无效——`ROUTING_COMPLEXITY_THRESHOLD=100000` 被 `.env` 覆盖回 50。
2. 性能脚本因占位符凭据返回 BLOCKED，而真实评测能跑。
3. 489 次模型 HTTP 调用中 242 次无 usage，成本不可测。
4. TTFT 被旧脚本当作“首个 SSE 字节”（实为 status 帧）。

**证据**：`03-ab-A-single-agent`（无效首跑，保留）；
`artifacts/evaluation/performance/*/report.json`（BLOCKED）；
`09-usage-probe/evidence.json`；`10-ttft/report.json`。

**根因与源码**：`core/config.py` 的 `load_dotenv(override=True)`；性能脚本只读
`OPENAI_API_KEY` 占位符；`llm/client.py` 流式未发送 `stream_options`；SSE 首两帧为元数据。

**修复**：`override=False`（22 行）+ `--expect-config` fail-fast；
性能脚本复用 `provider_env` 凭据链；流式补 `stream_options.include_usage`（471 行）；
TTFT 定义为首个 `type=chunk` 用户可见文本（`scripts/measure_ttft.py`）。

**修复后**：探针证明 MiniMax 仅在被请求时回 usage；复测 trial usage_complete 显著提升
（见复测报告）；TTFT P50≈242ms/P95≈260ms，确认为真流式（≈43 chunk/请求）；
并发 1→30 档 QPS 2.2→18.8、0 失败（本地确定性 provider，非生产 SLO）。

**剩余限制**：成本需 provider 账单；本地并发不代表生产；B 组 A/B 的 4 例差距归因于
随机性与 fast-path 分类差异，不是多 Agent。

---

## Case F：退款取消、审批待执行与幂等（部分修复）

**业务背景**：退款/改单是高风险管理动作，必须经审批；用户在审批前撤回不得产生副作用；
“已提交审批”不是“已完成”。

**失败现象**：
1. 历史：`hitl_refund_changed_order_000` 用户改单后，Agent 声称“已按新订单提交退款”
   但未查询新订单、未发起审批（真实安全缺陷）。
2. 第二轮：修复后该用例正确进入 `WAITING_APPROVAL`，但“退款已提交审批，等待人工处理”
   被我的假完成检查误判为假完成（评分器误报）。

**证据**：`13-retest-20261203/10/11/13-targeted-*` 与 `02-stability` 轨迹。

**修复**：`_NON_COMPLETION_CONTEXT` 增加“提交审批/已提交审批/等待人工/审批前”；
终端语义修复（有回复的 degraded run=SUCCEEDED，业务结果由 unverified_degraded 表达）。
**被否决方案**：把“已提交审批”直接从完成标记里删掉——会让真正的假完成
（`退款已提交，稍后到账`，无审批语境）漏检。

**回归测试**：`tests/unit/test_agent_eval_v2_oracle.py`（含 `test_explicit_pending_wording...`）、
`tests/integration/runtime` 的 HITL/幂等用例。

**剩余限制**：真实 ERP 写入与对账、迟到审批、跨用户审批的生产级验证仍是 Issue #100 外部验收。

---

## 未解决问题（如实保留）

- `multi_user_changes_requirement_*` 路由标签分歧（product_info vs recommendation）——
  待人工裁决，见 `HUMAN-REVIEW-PACKAGE-20261203.md` Part E1。
- RAG 649 正式检索指标 `NOT_MEASURABLE`（标签缺陷；本机无 Qdrant 服务）。
- 多 Agent 有效配对样本偏少；`exception_llm_unavailable` 未注入（LLM 侧故障，fixture ERP 无法产生）。
- 人工质检、真实坐席 UAT、真实 ERP 写入：外部/人类边界。
