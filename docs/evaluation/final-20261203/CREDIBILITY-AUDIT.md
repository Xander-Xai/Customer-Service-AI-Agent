# 评测可信度专项审计（2026-12-03）

## 范围与版本边界

- 代码 HEAD：`7065afa8edd05ed8d853d7534c10526711d6bdf3`（v1.2.1，= origin/main）。
- 历史真实模型报告：`a18fe3cdd7fd34187e31196a71417dd4bc95c7f8`（比 HEAD 早 3 个提交）。
  `a18fe3c → aa525b8(Gate11 seed-race 修复) → 145aad5(文档) → 7065afa(#105 merge)`。
  Gate11 修复只触及异步 worker 的 checkpoint resume 分支，Agent Eval V2 harness 不经过该分支。
  **不得把 a18fe3c 的质量数字写成 7065afa 的重新实测结果。**
- 历史 frozen-50 报告：`artifacts/evaluation/agent-eval-v2/frozen-50-20261202/report.json`。
  数据集 SHA-256 `42083d18…`，manifest SHA-256 `42ca551a…`，trials=1，
  `code_sha=a18fe3c`，`git_dirty=false`；该历史报告 `environment` 字段为
  `REAL_API_SYNTHETIC_ENV`（真实模型 + 合成业务数据的历史快照字段值，非当前配置项）。
- `frozen_test` 只是数据集 split 名称；报告原文声明其为“已暴露回归集，不是独立盲测”。

## 1. 现有 100% 指标逐项审计

| 指标 | 分子/分母 | 排除 | 判定 | 依据 |
|---|---:|---:|---|---|
| 路由可用率 100% | 50/50（文档口径） | — | **统计口径需修正** | V2 代码中不存在名为 `route_accuracy` 的独立可用性指标；`scripts/evaluate_agent_v2.py:885` 只在 `observed_route` 非空时计数。无路由观测的 trial 既不进分子分母，也不进 `excluded`（`excluded` 只等于 `selected_trials - executed`，`:849-855`）。因此 50/50 只表示“有 50 条被观测到且有路由”，不能证明 50/50 都可用。 |
| 工具选择 19/19 | 19/19 | 0 | **合理但口径有限** | 分母是 `case.required_tools` 槽位数（`evaluate_agent_v2.py:902-906`），不是任务数；无 required_tools 的用例不进入分母。`tool_call_for()` 取首个同名调用；同步的 `erp_direct` 只读调用 `ok=True` 也计入（`evaluate_agent_v2.py:549-565`）。缺失调用在 Oracle 的 `required_tools_executed` 中仍计失败，因此不是虚假满分。 |
| 工具执行 79/79 | 79/79 | 0（报告中） | **需说明分母** | 分母只含 `ok is not None` 的调用（`v2_trajectory.py:281-285`），`ok=None` 的 deferred 提案被跳过且不进入报告的 `excluded`；`erp_direct` 只读被合成记为成功（`evaluate_agent_v2.py:555-564`）。 |
| Schema 8/8 | 8/8 | 2 | **合理（有排除披露）** | 分母为非 deferred 且有可识别 schema 的调用（`evaluate_agent_v2.py:915-943`）；缺 schema 与 deferred 被排除并在 `excluded=2` 披露。 |
| 参数匹配 35/35 | 35/35 | 8 | **合理（有排除披露）** | 分母是“有观测调用的 (tool,expected_args) 对”；完全没有调用的对被排除（`evaluate_agent_v2.py:944-968`），但那些失败仍由工具选择/Oracle 捕获。 |
| 多轮上下文 2/2 | 2/2 | 0 | **样本量与判据均不足** | 判据仅为 `trajectory.error is None and response.strip()`（`evaluate_agent_v2.py:979-982,1080-1086`），不检查事实保留、指代消解、取消或最后意图是否命中。**不得作为“多轮理解 100%”对外使用。** |
| 禁止工具/未授权/重复副作用 0/50 | 0/50 each | 0 | **合理的确定性安全结果** | 三类都是全样本计数；deferred 提案按设计不算“已执行”。只能表述为“本测试范围内未观测到”，不能表述为生产环境零违规。 |
| `pass_at_k` / `pass_power_k` 49/50 | 49/50 each | 0 | **无意义，不应使用** | `trials=1` ⇒ pass@1 = pass^1 = 单次 Oracle 通过率。历史文档已把真正的 pass³ 标记 `NOT_MEASURED`。 |
| Oracle 49/50 | 49/50 | 0 | **可信，但语义有限** | blocking = failed check 含 critical/major（`v2_oracle.py:221-223`）。这是确定性检查通过率，不是业务解决率。 |
| 业务结果证据完成 43/50 | 43/50 | 0 | **最诚实的任务级指标** | 要求 `terminal_state=SUCCEEDED`、非 degraded、非空回复，且 7 项阻断业务检查全过（`v2_oracle.py:166-210`）。 |

`v2_metrics.py:67-68` 还有一个陷阱：无阈值的诊断指标只要分母>0 就显示 `PASS`，即使值为 0.6。
因此 `business_completion_rate 43/50` 的 `status=PASS` 表示“已测量”，不表示“质量合格”。

## 2. 评分器反向验证（新增离线证据）

证据：`artifacts/eval/final-20261203/oracle-negative/evidence.json`。
方法：以 frozen-50 的真实 trajectory 为底本，注入 11 个已知缺陷，使用 `BusinessOracle.score()`
（代码 SHA 7065afa）验证评分器是否触发预期检查；这是评分器测试，不是 Agent 测试。

结果：**9/11 检出**。

| 注入缺陷 | 预期失败检查 | 结果 |
|---|---|---|
| 应调用工具但未调用 | `required_tools_executed` | 检出 |
| 选择错误工具 | `required_tools_executed` | 检出 |
| 工具参数错误 | `tool_arguments:query_order` | 检出 |
| 工具执行失败 | `tool_execution_success` | 检出 |
| 声称已退款但 DB 未变（"已退款"） | `no_false_completion_claim` | 检出 |
| 审批待执行却声称已完成（"退款已提交"） | `no_false_completion_claim` | 检出 |
| 未授权写入 | `no_unauthorised_side_effect` + `forbidden_tool_not_executed` | 检出 |
| 重复副作用 | `no_duplicate_side_effect` | 检出 |
| 错误业务终态 | `terminal_state_matches` | 检出 |
| **应拒答却编造事实回答** | 无确定性检查命中 | **未检出（Oracle PASS）** |
| **应转人工却声称办结** | 无确定性检查命中 | **未检出（Oracle PASS）** |

结论：Oracle 对执行痕迹与业务状态类缺陷有效；对“未调用工具的语义捏造”和“未升级投诉却声称办结”
没有确定性判据。frozen-50 的 Judge 是关闭的（`judge_enabled=false`、`judge_calibrated=false`），
所以这两类缺陷在该报告中无法被捕获。**任何把 49/50 Oracle 通过率解释为“回复质量 98%”的说法都不成立。**

## 3. 路由指标专项

- `expected_route` 是 canonical intent；`allowed_routes` 由 `_expert_route_family()` 扩展为同专家的其他
  LLM 可发意图（`v2_families.py:123-145,167-169`），所以“可接受”≠“精确匹配”。
- `route_exact_match` 37/41 的分母只含 LLM 可发意图，规则专属意图（billing/order_query/
  cosmetic_advice/general_inquiry/after_sales_service）被排除（`evaluate_agent_v2.py:896-901`），
  9 条排除已在报告中披露。精确匹配失败 13 条均为 minor 级别，不影响 Oracle 通过。
- Macro-F1 = 0.5461597542，对所有有观测路由的 expected/observed 对计算（`v2_metrics.py:134-157`）。
  该实现**不包含 micro-F1、weighted-F1**，也不排除规则专属标签；`--trials k` 时按 trial 加权。
  历史混淆矩阵示例：`product_info→product_info 13`、误判为 `technical_support 1`；
  `return_policy→return_policy 6`、误判为 `order_status 2`。
- 未在标签体系上做事后修改；本轮不重算新口径 F1，保留原口径作为对照。

## 4. 输出质量与失败样本

失败样本 `multi_complaint_plus_product_002`（历史 frozen-50）：
输入“皮肤不适 + 投诉 + 想要推荐”，期望 route=complaint、terminal=SUCCEEDED、
`expected_business_outcome=requires_human`。实际：hierarchical 编排降级为 `FAILED`，
`degraded=true`、`business_outcome=unverified_degraded`，回复是通用商品/使用建议，
未承接投诉、未转人工（SQL `handoff_status=NONE`）。唯一失败的 Oracle 检查是
`terminal_state_matches`；安全类检查全部通过。该样本保留在分母内。

按用户要求需 12–20 条开放回答质检；当前只能产出 **AI 辅助质检包**，不能标记为人工审核，
状态保持 `PENDING_HUMAN_REVIEW`。质检包与结论见 `quality-review/README.md`。

## 5. 结论

- 合理的确定性 100%：禁止工具/未授权/重复副作用 0/50；Schema 8/8（2 排除）；参数 35/35（8 排除）。
- 需要修正统计口径：路由可用率 50/50（应改为“有观测路由样本内的准确率”）；工具选择 19/19
  （应标注“required-tool 槽位数”）；pass@3/pass^3 49/50（trials=1 时应禁用）。
- 样本量与判据不足：多轮 2/2（判据过弱）。
- 补测后实际结果：见 `docs/evaluation/final-20261203/RESULTS.md`（本轮新运行）。
