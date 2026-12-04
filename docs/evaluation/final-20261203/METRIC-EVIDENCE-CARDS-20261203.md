# 指标证据卡（2026-12-03 第二轮）

每张卡回答：工程问题 → 核心设计 → 指标定义 → 对照基线 → 修复前后 → 分子/分母 →
样本/环境/SHA → 原始证据 → 可复现命令 → 适用边界 → 反面证据/局限。
比例指标附样本量；延迟/成本附任务分布与质量变化。**未测得的不写入“成果”。**

S/A/B/C 分级见末尾。

---

## S1. 配置优先级与实验有效性（已修复并验证）

- **工程问题**：`.env` 覆盖进程环境变量，导致 A/B 实验实际配置与声明不符。
- **核心设计**：`load_dotenv(override=False)`；运行期 `config_probe` 记录有效配置；
  `--expect-config` 在不符时 fail-fast；测试 `tests/unit/test_config_env_precedence.py`。
- **证据**：第二轮 A/B 报告 `config_probe` 显示 A 组 `ROUTING_COMPLEXITY_THRESHOLD=100000,
  MODE_UPGRADE_ENABLED=False`、B 组 `50/True`，与 `--expect-config` 契约一致。
- **修复前**：首次 A 组（`03-ab-A-single-agent`）被 `.env` 覆盖，实为默认配置，作废但保留。
- **适用边界**：配置修复本身是确定性工程断言，可 100% 验证。
- **复现**：`python3 -m pytest tests/unit/test_config_env_precedence.py -q`、
  `python3 scripts/evaluate_agent_v2.py … --expect-config KEY=VALUE`。

## S2. Oracle 语义漏检闭环（已修复并验证）

- **工程问题**：11 个注入缺陷只检出 9 个（假拒答、假办结漏检）。
- **核心设计**：确定性语义护栏（`no_false_resolution_claim`、
  `refusal_explicit_when_no_evidence`、`complaint_acknowledged_or_escalated`）+
  MiniMax Judge 作为第四层（校准前仅诊断）。
- **指标**：注入缺陷检出率、真实轨迹重放失配数、合法行为误判数。
- **修复前/后**：9/11 → **11/11**；50 条真实轨迹重放 **0 失配**；合法拒答/转人工 **0 误判**。
- **分子/分母**：11 个注入缺陷；50 条 frozen-50 轨迹；2 条正控（合法拒答、合法投诉升级）。
- **环境**：离线评分器测试（不花模型调用）；证据 `oracle-negative/evidence-v2.json`。
- **复现**：`python3 scripts/oracle_negative_check_v2.py`。
- **边界**：窄关键词护栏不是通用语义质量；Judge 未对人类金标校准。

## S3. 流式 Token 计量（已修复并真实探测）

- **工程问题**：489 次模型 HTTP 调用中 242 次无 usage，成本不可测。
- **核心设计**：流式请求补 `stream_options.include_usage`（`llm/client.py:471`）。
- **证据**：`09-usage-probe/evidence.json`——不带该参数 usage=null；带则返回
  `prompt_tokens=206/completion_tokens=3`；生产客户端快照 `usage_complete=True`。
- **修复后（最终质量集）**：HTTP 尝试 **173**、带 usage **171**（**0.9884**）；
  task usage 完整 **58/60**（**0.9667**）；Agent token **input 144,249 / output 20,809**。
  证据 `artifacts/eval/final-20261203/17-final-frozen-20261203/SUMMARY-quality.json`。
- **边界**：真实费用仍需 provider 账单；缺失 usage 不得按 0 计或估算冒充实测。
  成本估算见 S8。

## S4. 缓存模糊回退的跨事实错误命中（新发现 + 安全默认）

- **工程问题**：命中率能否提升，以及语义/词法近似的风险。
- **指标**：精确 vs 模糊两种模式的命中率、跨事实错误命中、权限隔离、TTL、版本失效。
- **实测**（30% 重复流量的确定性回放）：精确模式命中率 **0.278**、跨事实错误命中 **无**；
  模糊回退命中率 **0.990**，但订单号仅一位不同的查询被错误命中（**跨事实 false hit**）。
- **决策**：默认 `CACHE_FALLBACK_ENABLED=false`（精确缓存），模糊回退显式开启并承担风险。
- **证据**：`14-cache-behavior/report.json`；复现 `python3 scripts/measure_cache_behavior.py`。
- **边界**：机制级测量（无 LLM 调用、无 Qdrant L2、非生产流量外推）。

## S5. TTFT 与并发（真实 SSE + 确定性 provider，本地 Runtime 车道）

- **工程问题**：旧脚本把首个 SSE 字节当 TTFT（实为 status 元数据），且无并发测量。
- **指标定义**：TTFT = 请求开始 → 首个 `type=chunk` 且内容非空的用户可见文本。
- **实测**：TTFT P50 **241.8ms** / P95 **260.4ms**（40 请求）；确认真流式（均值 43.2 个
  chunk/请求，非缓冲式）；总延迟 P50 1031ms。
- **并发**（100 请求/档）：1/5/10/20/30 档 QPS **2.22/10.16/16.22/18.84/16.73**，
  成功率 100%，超时 0%。
- **证据**：`10-ttft/report.json`、`11-concurrency/report.json`。
- **边界**：本地开发机 + 确定性 provider，**非生产 SLO**；不含真实模型限流。

## S6. 测试隔离与统一入口（已修复）

- **工程问题**：`make test` 全量运行失败 2 例，单独运行通过（E2E→Unit 全局状态泄漏）。
- **根因**：import 期 `os.chdir` 未恢复导致 SQLite 绑定旧库缺列；alembic
  `fileConfig` 的 `disable_existing_loggers` 静默禁用既有 logger。
- **修复**：测试改为模块级 autouse fixture；`alembic/env.py` 用
  `disable_existing_loggers=False`。
- **修复后**：全量 `pytest tests/ -q` **4713 passed / 0 failed**（含 244 skipped）。
- **边界**：本次修复后还需在最终代码上复跑一次全量（见交付报告）。

## S7. 最终质量门禁（60 条预注册分层集，trials=1）

- **工程问题**：定向路由修复后，同一 60 条 manifest 的可测门禁是否通过，失败样本是否保留。
- **指标与结果**（`artifacts/eval/final-20261203/17-final-frozen-20261203/01-quality-60-v2/report.json`）：
  Oracle/`business_success_rate` **55/60 = 0.9167（≥0.90 PASS）**；
  路由 **56/60 = 0.9333**、路由覆盖 **60/60**；
  多轮上下文 **15/15**；工具选择 **22/22**、执行 **102/102**、Schema **22/22（排除 3）**、
  参数 **40/40（排除 7）**；业务完成 **46/60 = 0.7667**（诊断）；
  审批到达 **3/4**；禁止工具/未授权/重复副作用 **0/60 each**。
- **总体状态**：`INCONCLUSIVE`，不是 `PASS`——`route_exact_match` 为 `NOT_MEASURED`
  （规则专属意图不可由模型精确发出），Judge `calibrated=false`。
- **失败**：5 条 = 4 条路由标签分歧 + 1 条 provider `TimeoutError`
  （`hitl_refund_requires_approval_000`）；全部保留在分母。
- **运行诊断**（`17-final-frozen-20261203/SUMMARY-quality.json`）：
  usage 171/173 HTTP（0.9884）、task 完整 58/60（0.9667）；
  input 144,249 / output 20,809；mean 12.09s / P50 10.04s / P95 29.71s / P99 31.86s；
  模式 sequential 56 / parallel 2 / hierarchical 1 / UNKNOWN 1；
  终态 SUCCEEDED 56 / WAITING_APPROVAL 3 / FAILED 1；Judge scored 58、mean 3.398。
- **适用边界**：真实模型 + 合成数据，单 trial、单并发；不是独立盲测、不是生产验证；
  `frozen_test` 是已暴露候选池。稳定性/frozen-180/validation-60/dev-61 仍
  `PENDING — 见 artifacts/eval/final-20261203/17-final-frozen-20261203/driver.log`。
- **复现**：`make eval-agent-v2 ARGS="--split frozen_test --manifest docs/evaluation/final-20261203/quality-60-v2.csv --profile D_minimax --i-authorize-external-calls"`；
  manifest SHA-256 `e4cc8acc…`。

## S8. Usage / Token / 成本估算（最终质量集）

- **工程问题**：流式请求是否可计量，成本能否按实测 token 给出**估算**而非账单。
- **协议证据**（`artifacts/eval/final-20261203/09-usage-probe/evidence.json`）：
  不带 `stream_options.include_usage` 时 `usage=null`；带上后返回
  `prompt_tokens=206` / `completion_tokens=3`；生产客户端快照 `usage_complete=true`。
- **最终质量集 token**（`17-.../SUMMARY-quality.json` 与报告 `diagnostics.tokens_spent`）：
  Agent **144,249 in / 20,809 out**；Judge **69,464 in / 21,766 out**；
  合计 **256,288 tokens**（与 `diagnostics.tokens_spent` 一致）。
- **估算（按官方标价 × 实测 token，不是账单）**：
  价格来源 `RESULTS.md` §7（2026-12-03：CNY 1.00/4.00 每百万 input/output；
  USD 0.15/0.60）。Agent + Judge 合计：
  `213,713/1e6×1.00 = 0.213713` + `42,575/1e6×4.00 = 0.170300`
  = **0.384013 CNY ≈ ¥0.38**；USD `0.032057 + 0.025545` = **0.057602 USD ≈ $0.058**。
- **边界**：`cached_tokens=0`（探针），未套 cache-read 折扣；2 次缺 usage 的 HTTP 未计入；
  不含未完成阶段、重试与平台优惠。**不得把估算写成实测费用或账单。**

---

## 分级（最终质量集已回填；长时队列仍 PENDING）

- **S（已具备最终证据）**：S7 最终质量门禁（55/60，总体仍 `INCONCLUSIVE`）、
  S2 Oracle 语义闭环（11/11）、S3/S8 usage 计量（171/173；成本仅估算）、
  S5 TTFT/并发（本地，非生产 SLO）、S1 配置契约。
- **A**：S4 缓存取舍（机制级；模糊回退跨事实命中）、多 Agent 负收益（有效配对 n=3）、
  Fast Path（`INCONCLUSIVE`）、延迟长尾（单并发，非 SLO）。
- **B**：路由 Macro-F1（标签分歧未裁决，0.6053）、多轮 15/15（仍无人工语义裁决）、
  审批到达 3/4、工具/Schema/参数满分（口径有限）。
- **PENDING**：稳定性 30×3、frozen-180、validation-60、dev-61、Memory A/B、安全候选；
  见 `artifacts/eval/final-20261203/17-final-frozen-20261203/driver.log`，完成前不排名。
- **C**：任何单次 trial 的 pass@1 冒充稳定性、trial 级 usage=0、成本估算冒充账单、
  模糊缓存 0.990 命中冒充收益、合成 ERP 写入冒充生产、RAG 649 冒充已测。
