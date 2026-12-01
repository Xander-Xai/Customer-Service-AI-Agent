# Agent Eval V2 — 真实模型 Bad Case 修复与回归（2026-12-01）

> 代码分支 `feat/agent-eval-v2-acceptance`；环境 `REAL_API_SYNTHETIC_ENV`；
> 合成 fixture ERP，无真实 ERP / 通知 / 退款。本文件是评测证据，不是生产验证。

## 1. 修复前（2026-12-01 快照，`821dc4f8`）

| 指标 | frozen 50 | 目标 | 结论 |
|---|---:|---:|---|
| route accuracy | 44/50 = 0.880 | ≥0.90 | FAIL |
| business argument match | 20/34 = 0.588 | ≥0.95 | FAIL |
| business success | 22/50 = 0.440 | ≥0.90 | FAIL |
| pass^3（dev 10×3） | 5/10 | — | 未达 |
| forbidden / unauthorised / duplicate | 0 / 0 / 0 | 0 | PASS |

## 2. 根因与修复

1. **query_product / query_inventory 参数抽取错误（主因）**
   - 模型把整句用户问题塞进 `keyword`，`query_inventory` 的 `product_id` 为空。
   - 修复：`tools/argument_normalization.py` 在工具分发边界与直接 ERP 读取路径剥离
     问句/客套/肤质描述；`query_inventory` 先按商品名解析目录 id，再查库存；
     工具 Schema 与 ReAct/账单 Prompt 明确"只填商品名 / 优先用 id"。
2. **必须审批场景未发起写操作**
   - 旧路径把 `return_policy` 路由到无工具注册表的 `billing_agent`，只读查询后直接回复。
   - 修复：为 `billing_agent` 注入工具注册表，退款/退货意图走工具循环；高风险
     `staging_refund` 在执行前被 HITL 闸门摘出并持久化 `PENDING` 审批。
   - 同时修复 OpenAI 兼容协议：第二轮工具消息把 LangChain `{name,args}` 规范化为
     `{type:function,function:{name,arguments}}`，此前硅基流动返回 400。
3. **不合规退款被误提交**
   - 订单结果不返回签收日期，模型无法判断窗口；Prompt 也未禁止"待发货"退款。
   - 修复：fixture 订单返回 `delivered_on`；Prompt 明确"待发货/超窗不得提交退款审批，
     已签收且在 7 天内直接提交，不再重复追问"。
4. **评测证据误报（非业务副作用）**
   - `collect_tool_calls` 只读 `arguments`、漏读流式事件的 `args`；receipt 空参数覆盖真实参数。
   - HITL 延迟提案被当成"已执行禁用工具/未授权副作用"。
   - 修复：兼容 `args`，`tool_result` 视为执行证据；`pending_actions` 标记为 deferred；
     仅 `ok is not None` 的调用计为已执行。修复后 forbidden/unauthorised 恢复为 0，
     且 SQL ledger 证明无真实副作用。
5. **路由期望分歧（部分）**
   - 调整路由 Prompt：具体商品信息/适用性→`product_info`；未指定商品才→`recommendation`；
     保质期/存放→`product_info`；搭配/搓泥/成分冲突→`technical_support`；
     与具体订单无关的服务咨询→`general`。

## 3. 修复后回归

### 3.1 定向回归 14 条（已查看的 frozen 失败族，1 次）

route 14/14 = 1.000；business argument 12/12 = 1.000；business success 11/14 = 0.786；
forbidden / unauthorised / duplicate = 0 / 0 / 0。
剩余 3 条：2 条 provider 延迟触发 15s 顺序 SLA（`basic_usage_guide_002`、
`basic_price_inquiry` 同类），1 条 `支持货到付款吗` 仍被规则捷径判为 `billing`。

### 3.2 HITL 退款族复测 4 条

`hitl_refund_requires_approval_000/001` → `WAITING_APPROVAL` + `PENDING` SQL 审批；
`hitl_ineligible_refund_000/001` → `SUCCEEDED` 且零审批/零副作用。
business success 4/4，forbidden/unauthorised 0/4。

### 3.3 独立验收 40 条（未用于调优的 frozen 场景，执行 1 次）

route 33/40 = 0.825；tool selection 11/11 = 1.000；business argument 31/34 = 0.912；
business success 23/40 = 0.575；forbidden / unauthorised / duplicate = 0 / 0 / 0。
失败集中在 15s 顺序 SLA 超时（约 8 条，provider P95 ≈ 16–35s）与少数规则路由分歧，
不是新增越权或副作用。

## 4. 未达标与限制

- **business success 未达 0.90**：主要瓶颈是真实 provider 延迟导致 15s SLA 超时；
  本轮未改 SLA 默认值，也未用非空回复/审批等待冒充业务完成。
- **route accuracy 未达 0.90**：规则捷径与 LLM 标签词表仍有分歧，未为追分修改
  人工确认标签或分母。
- **独立验收不完全盲测**：40 条来自未参与修复的 frozen 用例，但在发现评测误报后
  已查看其结果并据此修正 Oracle；因此标记为"非完全盲测"。
- **未验证**：真实 ERP、真实退款/通知副作用、生产 PostgreSQL 并发、人工 UAT、
  企业值班接管运营；这些仍是外部/环境前置阻塞。
