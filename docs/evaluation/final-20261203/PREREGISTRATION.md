# Final专项评测预注册（2026-12-03）

本文件在任何正式付费评测之前写入。评测样本、难度、口径、hash 与随机种子在此冻结，
运行后不得依据结果重新挑选样本或调整分母。

## 版本与数据

| 项 | 值 |
|---|---|
| 代码 SHA | `7065afa8edd05ed8d853d7534c10526711d6bdf3`（v1.2.1，HEAD = origin/main） |
| 数据集 | `tests/eval/agent_cases_v2.jsonl` |
| 数据集 SHA-256 | `42083d18a9e6c2a890d3585fd51ac52cfddf1097d7c5b1349a20f3059f175bea`（301 条） |
| 历史 frozen-50 | manifest SHA-256 `42ca551a71b469f7d7c441a55a631d282875a6ca295e101639bd48a9c7675713`，保持原样，不复用其分母 |
| 样本池 | `frozen_test` split 中 human_confirmed 且不在 frozen-50 内的 130 条 |
| 选择规则 | `sha256("csai-final-eval-20261203-v1" + ":" + case_id)` 排序，按类别/家族/难度配额截取 |
| 随机种子字符串 | `csai-final-eval-20261203-v1` |
| provider | `D_minimax`（MiniMax-M3.1-Flash，`api.minimaxi.com`，reasoning_effort=minimal） |

## 冻结的 manifest

| 文件 | 条数 | SHA-256 |
|---|---:|---|
| `quality-60.csv` | 60 | `5e2120e7f5b03e4eae03c974619e35bd6886cf60deb10a929e2e4f276041b371` |
| `stability-20.csv` | 20 | `d4c52f9c43f7ab930d42d9f3437ea2fede69d819b25c6b82a76c4261aac1338f` |
| `ab-20.csv` | 20 | `74dae560341c96feaaf0cc4f958ab7f1f6dd2c6083a90460d50ba78946c59832` |
| `fastpath-12.csv` | 12 | `40731b3f02ec15fa0b0525351b9dd69ce66aab97ad6c070f5be68a4106f6469c` |

主场景配额：基础意图与路由 12 / 工具调用与复杂任务 12 / 多轮上下文与记忆 16 /
多 Agent 复合 8 / 审批取消安全 8 / 异常拒答降级 4。
难度配额：简单 18 / 中等 24 / 困难 18（实际分布与配额一致）。

样本来自已审核数据集，但 `frozen_test` 是数据集 split 名称，不代表独立盲测；
本集合标记为“分层诊断集（已暴露候选池）”。

## 实验计划（固定，不因结果调整）

1. **质量分层评测**：`quality-60.csv`，60 trials，trials=1，profile D_minimax。
2. **稳定性**：`stability-20.csv`，20 条 × 3 trials = 60 trials，独立会话/容器，报告 pass³ 与 pass@3。
3. **单 Agent vs 多 Agent（配对）**：`ab-20.csv`，20 条 × 2 配置 = 40 trials。
   - A 组（单 Agent 基线）：`ROUTING_COMPLEXITY_THRESHOLD=100000 MODE_UPGRADE_ENABLED=false`
     → 全部 `fast_path=true` → `sequential` 单领域 Agent；权限、工具、审批、模型不变。
   - B 组（当前架构）：仓库默认阈值 50/60，`MODE_UPGRADE_ENABLED=true`。
   - A/B 交替执行；按 case_id 配对比较。轨迹 `observed_mode` 必须核实，否则该样本不计入对照。
4. **Fast Path 因素对照**：`fastpath-12.csv`，只读用例，12 × 2 配置 = 24 trials。
   - 快路径：默认阈值 50。
   - 强制非快路径：`ROUTING_COMPLEXITY_THRESHOLD=0`（同一任务、同一模型/工具/权限）。
5. **冒烟与 preflight**：有限追加，不计入正式分母。

任务 trials 预算上限：60 + 60 + 40 + 24 = 184（不超过 200）。实际模型 HTTP 调用量单独统计。

## 停止与记录规则

- 失败样本、异常 trial、usage 缺失一律保留；不静默删除。
- 不以 pass@3 代替 pass³；不以 pass_at_k（trials=1）冒充稳定性。
- 任何对照若未产生预期的 mode 差异，记录 BLOCKED/无效对照，不改写结论。
- 不因指标偏低启动无限调优；最多两轮针对明确根因的修复与复测。
