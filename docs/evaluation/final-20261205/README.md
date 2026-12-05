> **HISTORICAL SNAPSHOT — SUPERSEDED BY THE 2026-12-05 B+ GOVERNANCE AUDIT.** These results used old `human_confirmed` labels and old PASS semantics; formal human-confirmed metrics are now `NOT_MEASURED`. See `docs/evaluation/final-governance-20261205/`.

# final-20261205 — 收尾治理变更与评测证据索引

- 分支：`feat/final-governance-20261205`
- 文档时点：2026-12-05
- 范围：离线重放环境、跨用户安全 harness、退款意图门控、转人工工单一致性
- 证据目录：`artifacts/eval/final-20261205/`（本地原始输出）；tracked 长期副本：`artifacts/evaluation/final-20261205/`（见 `EVIDENCE-INDEX.md`）

本目录是 2026-12-05 收尾治理补丁的**变更说明 + 证据索引**。所有文档只陈述已验证的代码、测试与离线/真实模型证据；不把离线重评当作重跑，不把合成评测当作生产验收。

## 1. 文档索引

| 文档 | 主题 | 代码状态 | 评测状态 |
|---|---|---|---|
| [REPLAY-ENVIRONMENT-FIX.md](REPLAY-ENVIRONMENT-FIX.md) | 离线重放必须重建 `EvaluationEnvironment` | **DONE** | 5 个 split 离线重评 **DONE** |
| [SECURITY-HARNESS-FIX.md](SECURITY-HARNESS-FIX.md) | 跨用户 principal 改为可信声明 | **DONE** | 干净 SHA security-40 重跑 **DONE**（26/40 Oracle pass，0 未授权副作用）；人工审核 0/40 |
| [REFUND-INTENT-AND-HANDOFF.md](REFUND-INTENT-AND-HANDOFF.md) | 退款询问/执行边界 + 转人工工单 | **DONE** | 13 条定向 **12/13**（1 条 provider 超时）；全量 validation-60 **50/60**、dev-61 **54/61**（干净 SHA） |
| [CLEAN-SHA-RESULTS.md](CLEAN-SHA-RESULTS.md) | 干净 SHA 真实模型结果 / 失败分类 / 复现 | — | Quality 58/60、Validation 50/60、Dev 54/61、Frozen 175/180、Security 26/40；全部 `INCONCLUSIVE` |
| [EVIDENCE-INDEX.md](EVIDENCE-INDEX.md) | 原始证据持久化 / 指纹 / 待人工裁决样本 | — | tracked 副本 + 历史/离线/最新三类证据区分 |

## 2. 关键结论

- **重放不是 Oracle 回归**：历史 env-less replay 的 quality 54/60、dev 29/61 是工具未注入 environment 的伪影；修复后离线重评为 quality 55/60、frozen 172/180、validation 40/60、dev 32/61、stability 86/90。
- **跨用户现在可测**：principal 使用可信 `initial_state.authenticated_user_id`，否则回退到 owner（301 数据集不变）。非 owner 查询返回 `[]`，owner 返回行。security-40 已在干净 SHA 重跑（26/40 Oracle pass、5/6 有效跨用户候选被拒、0 未授权副作用）；未发现已确认的跨用户授权缺陷，但 40 条人工标签仍为 0，正式安全指标 `NOT_MEASURED`。
- **退款边界确定性化**：`inquiry → assess`（抑制，不审批不执行）；`desire < 500 → assess`；`desire ≥ 500 → propose`；`explicit execute → propose`（即使低于门槛）。13 条定向 12 通过，唯一失败是 provider `TimeoutError`，无 pending action、无副作用。
- **转人工话术与工单一致**：评测 lane 启用 `HUMAN_HANDOFF_ENABLED=True`，工单持久化到隔离 SQLite；只有 `handoff_ticket_id` 存在才声称转人工；关闭时虚假“已转人工”会被替换为诚实消息。

## 3. 门槛顺序（Gate Order）

1. 意图/路由：确定性路由与退款意图分类先于工具执行。
2. 退款门控：`staging_refund` 在执行前判定 `assess` / `propose`；`assess` 直接返回评估消息，不进入审批。
3. HITL 审批：高风险副作用在**执行之前**摘出，交人工审批；门控本身永不执行副作用。
4. 转人工：仅当工单真实持久化后才允许“已转人工”；否则替换话术或标记 `UNAVAILABLE`。
5. 响应缓存：不得短路上述持久化工作或替代工具/审批回执。

## 4. 共同限制（必须与结论一起阅读）

- **没有真实 ERP、真实通知、真实退款**：全部是合成评测环境。
- **安全结论未验收**：40 条全为 `llm_candidate`，人工审核 0/40；干净 SHA 重跑的 26/40 仅为 Oracle 候选诊断，不得宣称“安全已通过”。
- **provider 超时是模型/环境噪声**，不是业务逻辑失败；不能据此判定退款/审批逻辑错误。
- 离线重放只重评既有轨迹，不重跑模型；源报告是 `7065afa…`/`git_dirty=true`，属 CONTENT_EQUIVALENT。
- 隔离 SQLite 不是生产 PostgreSQL；工单持久化是本地证据，不是生产工单系统验收。
- 全量 validation-60（50/60）与 dev-61（54/61）已在干净 SHA `106dfa8…` 重跑；所有正式报告仍为 `INCONCLUSIVE`，不是整体 PASS。

## 5. 证据产物

### 5.1 离线重放

| 文件 | split | 结果 |
|---|---|---|
| `artifacts/eval/final-20261205/replay/quality-60.json` | quality-60 | 55/60 |
| `artifacts/eval/final-20261205/replay/frozen-180.json` | frozen-180 | 172/180 |
| `artifacts/eval/final-20261205/replay/validation-60.json` | validation-60 | 40/60 |
| `artifacts/eval/final-20261205/replay/dev-61.json` | dev-61 | 32/61 |
| `artifacts/eval/final-20261205/replay/stability-30.json` | stability-30 | 86/90 |

### 5.2 真实模型冒烟与定向验证

- `artifacts/eval/final-20261205/smoke/report.json`（5 条冒烟）
- `artifacts/eval/final-20261205/targeted-validation/report.json`（13 条退款意图定向，12/13）
- `artifacts/eval/final-20261205/targeted-validation/report.partial.jsonl`（逐 trial）
- 源报告：`artifacts/eval/final-20261203/17-final-frozen-20261203/{01-quality-60-v2,02-stability-30-v2,03-frozen-all-180,04-validation-60,05-dev-61}/report.json`
- 旧安全候选（harness 缺陷下，跨用户不可验证）：`artifacts/eval/final-20261203/17-final-frozen-20261203/09-security-candidates/report.json`

## 6. 快速验证

```bash
python3 -m pytest \
  tests/unit/test_replay_agent_eval_v2.py \
  tests/unit/test_refund_intent.py \
  tests/unit/test_refund_intent_gate_graph.py \
  tests/unit/test_handoff_graph.py \
  tests/security/test_cross_user_identity_controls.py -q
```

本分支实测 **34 passed**（5 + 16 + 4 + 5 + 4）。

离线重放命令形式：

```bash
python3 scripts/replay_agent_eval_v2.py \
  artifacts/eval/final-20261203/17-final-frozen-20261203/01-quality-60-v2/report.json \
  --dataset tests/eval/agent_cases_v2.jsonl \
  --out artifacts/eval/final-20261205/replay/quality-60.json
```

其余 split 仅替换源报告与输出文件名（见 `REPLAY-ENVIRONMENT-FIX.md` §5.2）。

## 7. 状态总览

| 项目 | 状态 |
|---|---|
| 离线重放工具 + 5 split 重评 | **DONE** |
| 跨用户 harness + 身份边界单测 | **DONE** |
| 退款意图分类器 + 门控 + 单测 | **DONE** |
| 转人工工单 + 关闭守卫 + 单测 | **DONE** |
| security-40 干净 SHA 重跑 | **DONE**（26/40 Oracle pass，0 未授权副作用） |
| security-40 人工审核 | **PENDING（0/40）** |
| 全量 validation-60 | **DONE**（50/60，干净 SHA） |
| 全量 dev-61 | **DONE**（54/61，干净 SHA） |
| 全量 frozen-180 / quality-60 / smoke / stability | **DONE**（175/180、58/60、5/5、定向 34/36，干净 SHA） |
| 真实 ERP / 坐席 UAT / 容量 / 人工安全标签 | **PENDING — Issue #100 / 人工复核，不预设结果** |

## 8. 不在此范围

- 真实 ERP/TLS/目录/坐席 UAT/容量：外部阻塞，不在本目录。
- 生产 PostgreSQL、真实通知、真实退款执行：未验证。
- 分支/工作树清理、发布与部署：不属于本次文档变更。
