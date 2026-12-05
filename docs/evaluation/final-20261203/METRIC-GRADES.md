# 指标分级与设计→收益映射（2026-12-03）

> **范围声明**：本文件对 2026-12-03 预注册最终评测轮的指标做 S/A/B/C 分级。凡来自 HEAD 运行的数字，其代码版本为 `7065afa8edd05ed8d853d7534c10526711d6bdf3`（v1.2.1，HEAD=origin/main）；凡历史数字均标注 `a18fe3cdd7fd34187e31196a71417dd4bc95c7f8`，两者不得混写。所有运行环境均为 `REAL_API_SYNTHETIC_ENV`（真实模型 + 合成业务数据），**没有任何生产环境证据**。输出质量质检为 AI 辅助，状态保持 `PENDING_HUMAN_REVIEW`，不得升级为人工质检通过。

---

## PART 1 — 设计→收益映射表（Phase 1 交付物）

| 核心设计 | 解决的问题 | 对照方案 | 评测指标 | 当前证据 | 缺口 | 测试成本 | 工程价值(对应岗位需求) |
|---|---|---|---|---|---|---|---|
| 领域路由 + 多模式编排（sequential/parallel/hierarchical/react/consultation） | 复合意图分派到正确领域与执行模式，避免单 Agent 全揽 | 单 Agent 强制 sequential（A/B 对照 A 组） | 路由准确率、精确匹配、Macro-F1、observed_mode | 新 60 条：Oracle 53/60=0.8833 FAIL；路由 56/60（4 条无观测）；模式 sequential 53/parallel 4/hierarchical 2 | 4 条路由分类失败（含多模态）；无路由观测时分母静默缩小；micro/weighted-F1 未实现 | 60 trial（付费，真实模型） | 回答"路由错了会发生什么"：Oracle 捕获 route 级失败并计入终态 |
| 快路径规则捷径（complexity<50 → sequential，置信≥0.75 规则先行） | 简单只读任务省一次 LLM 路由延迟 | 强制阈值=0 关闭快路径 | Oracle、P50/均值、来源分布 rule_shortcut vs llm_arbitrated | 12 对：默认 9/12 vs 强制 11/12，P50 8.32s vs 9.04s；**结论 INCONCLUSIVE** | 未测 TTFT；均值含 2 条异常 trial 且按规则不删除 | 24 trial（付费） | 证明"捷径未证明有收益也未被证明有害"，不夸大 |
| 多 Agent 协作（hierarchical/parallel 等编排） | 复合任务并行/分层执行 | 单 Agent 基线（20 对 A/B） | 配对 Oracle/完成率/延迟/工具调用数 | 有效配对仅 3 组：A 3/3 vs B 1/3，B 更慢且多 2 个 MAJOR 失败；质量集多 Agent 仅 6/60 | n=3 不能推广；A 组同时改了阈值与 MODE_UPGRADE_ENABLED（混杂已披露） | 40 trial（含 20 次无效对照重跑） | 回答"多 Agent 是架构收益还是成本"：本轮证据**不支持**质量收益 |
| 工具治理（operation_key 幂等/HITL 审批/权限/风险分级） | 防重复副作用、未授权写入；HIGH 风险执行前提取审批 | fail-closed：未治理副作用直接拒绝 | 禁止工具/未授权/重复副作用计数、审批到达 | 0/60 + 0/60 + 0/20（三轮全 0）；审批到达 2/2 | 仅合成环境；2 类语义缺陷（假拒答/假办结）Oracle 检不出 | 含在上述 trial 内（零增量） | 直接回答必答问题"工具重复执行怎么防/人工如何介入"：operation_key 幂等 + 执行前 HITL 提取 |
| LangGraph checkpoint + AgentRun ledger + receipts（可靠恢复） | 重启/中断后不凭摘要猜测副作用是否已执行 | —（对照为"无恢复机制"） | 恢复正确性、状态机转移合规 | Gate11：修复前 2/17 mismatch → 修复后 0/40（39 通过 + 1 harness flake）；tests/integration/runtime 211/211 | V2 eval harness 不经过异步 worker resume 分支，本轮未直接压测该路径 | 离线集成测试（零 API 成本） | 回答"失败时会发生什么"：at-least-once + run 级幂等 + ALLOWED_TRANSITIONS；本地 ledger 幂等≠ERP exactly-once |
| Memory（session summary 定位为不可信上下文） | 防止历史摘要被当作订单事实/审批证据/系统指令 | 摘要仅标注"[未经核验的历史摘要]" | 注入测试（旧会话摘要不得进入订单状态） | 架构事实：checkpoint/AgentRun/receipt 为权威记录，摘要仅会话上下文 | 本轮未新增 Memory A/B（无对应开关） | 未投入（明确未测） | 防止"记忆污染"类事故，是可恢复 Agent 的边界条件 |
| Response/Tool 缓存 | 降低重复读路径延迟与成本 | 缓存 A/B | 命中率、延迟、正确性 | 本轮**未测得证据**：harness 每 trial 重建容器；生产路径失败关闭 | 无缓存收益数据；缓存不得短路 durable 工作或替代 receipt | 未投入（明确未测） | 成本/延迟优化候选项，按证据不足处理 |
| Agent Eval V2 评测体系（Oracle + 口径披露） | 确定性、可复核的任务级判分；排除规则专属意图等口径陷阱 | LLM Judge（本轮 judge 关闭且未校准） | Oracle 通过率、业务完成率、各分项口径 | 评分器反向验证 9/11 缺陷检出；2 类语义缺陷漏检已披露 | 语义类缺陷（假拒答/假办结）无确定性判据 | 离线注入（零 API 成本） | 展示"判分器本身也要被测试"的工程方法 |
| 预注册评测方法论 | 防止事后挑样本、改分母、以 pass@k 冒充稳定性 | 无预注册的自由调参迭代 | 冻结 manifest SHA、样本规则、停止规则 | PREREGISTRATION.md 先于运行冻结；失败/异常/usage 缺失全保留；无效对照作废不重写 | 预注册只覆盖本轮，历史 frozen-50 未预注册 | 写作 + hash（零 API 成本） | 可信评测的流程基础设施，直接支撑"经得起追问" |

---

## PART 2 — 指标 S/A/B/C 分级

**分级规则**：
- **S = 主打成果**：业务/工程价值 + 可解释机制 + 可信方法 + 充分证据 + 对照或基线 + 经得起追问。选 4–6 项，不足不强凑。
- **A = 有价值但有样本/环境/对照限制**。
- **B = 诊断性**（能力边界/内部质量）。
- **C = 不可对外使用**（无法复核历史数字/极小样本 100%/未测量/估算冒充实测/无生产支撑/不公平对照）。

### S 级（共 5 项；预注册方法论并入第 1 项，不单独凑数）

1. **预注册分层质量评测（含诚实 FAIL 与分母口径修正）**——方法+结果合并为一项
2. **pass³ 稳定性（与 pass@3 对比）**
3. **A/B 单 Agent vs 多 Agent 对照（负结果 + load_dotenv 方法学发现）**
4. **Oracle 反向验证 + 确定性安全零违规（正/负测试）**
5. **Gate11 checkpoint 种子竞态修复（0/40 mismatch，211/211）**

frozen-50 的 Oracle 49/50 **不评 S**（回归集暴露效应，见 A 级第 1 项）。

#### S1 证据卡：预注册分层质量评测

- **指标名称**：Oracle 通过率（business_success_rate）+ 业务结果证据完成率（business_completion_rate），预注册 60 条分层新样本
- **解决的问题**：区分"已暴露回归集上的高分"与"新分层样本的真实能力"；杜绝事后挑样本/改分母
- **技术方案**：预注册冻结 manifest（确定性抽样规则 `sha256("csai-final-eval-20261203-v1"+case_id)` 排序 + 家族/难度配额）；确定性 Oracle 检查判分；失败/异常 trial 全保留
- **基线或对照**：历史 frozen-50 Oracle 49/50=0.98（a18fe3c，2026-12-02，已暴露回归集）vs 新 60 条 53/60=0.8833
- **实测结果**：Oracle 53/60=0.8833，**门禁 ≥0.90 FAIL（诚实报告）**；业务完成 48/60=0.80；总体判定 FAIL，退出码 1 为门禁失败非 harness 崩溃
- **样本量**：60 cases（家族配额 12/12/16/8/8/4；难度 18/24/18），与 frozen-50 的 50 个 id 全部不重叠
- **分子分母**：Oracle 53/60；业务完成 48/60；路由 56/60（4 条无路由观测未计入——分母静默缩小的口径缺口已披露并修正表述）；精确匹配 42/47（13 条规则专属意图排除）
- **测量环境**：运行当时的环境标签为 `REAL_API_SYNTHETIC_ENV`（真实模型 MiniMax-M3.1-Flash + 合成业务数据），单并发，trials=1，非生产
- **代码与数据版本**：HEAD `7065afa`（v1.2.1）；数据集 `tests/eval/agent_cases_v2.jsonl` SHA-256 `42083d18…`；quality manifest SHA-256 `5e2120e7…`
- **原始证据**：`artifacts/eval/final-20261203/01-quality-60/report.json`
- **适用边界**：单 trial、单并发、合成数据；不含语义回复质量判断（judge 关闭且未校准）；不适用于生产或并发结论
- **可能被质疑的地方**：frozen_test 是已暴露候选池而非盲测；10 条 Oracle 通过但业务未完成；3 条 exception 家族故障注入保真度存疑（工具实际成功）
- **正确解释方式**：同代码在熟悉回归集 0.98 与新分层集 0.8833 上的差异说明高分来自样本暴露，不是能力饱和；0.8833 低于门禁，如实报 FAIL，不解释为"模型退化"

#### S2 证据卡：pass³ 稳定性

- **指标名称**：pass³（20 条 × 3 独立 trials 全通过率），以 pass@3 作对照
- **解决的问题**：区分"至少成功一次"与"每次都成功"；识别系统性失败 vs 随机波动
- **技术方案**：独立会话/容器重复 3 次；预注册禁止用 pass@k（trials=1）冒充稳定性；失败样本不删除
- **基线或对照**：pass³ 14/20=0.70 vs pass@3 18/20=0.90，**差距 0.20 即真实波动量**
- **实测结果**：单 trial Oracle 49/60=0.8167 FAIL；pass³ 14/20=0.70；逐 case 分布（原始重算并经
  `scripts/replay_eval_statistics.py` 断言）：14 组 3/3、3 组 2/3、1 组 1/3、**2 组 0/3（系统性）**：
  multi_intent_split_008、tool_product_inventory_003。初版叙述中“5 组三次全失败”系手写统计错误
  （把 3 组 2/3 误归入全失败组），已于 2026-12-03 更正；原始 trial 数据本身自洽。
- **样本量**：20 case group × 3 trials = 60 trials
- **分子分母**：pass³ 分子=3 次全通过的 group 数（14/20）；单 trial 49/60；安全类 0/60（三次重复均成立）
- **测量环境**：运行当时的环境标签为 `REAL_API_SYNTHETIC_ENV`，独立会话/容器，非生产
- **代码与数据版本**：HEAD `7065afa`；数据集 SHA-256 `42083d18…`；stability manifest SHA-256 `d4c52f9c…`
- **原始证据**：`artifacts/eval/final-20261203/02-stability-20x3/report.json`
- **适用边界**：同一合成环境内的重复性；系统性失败清单限于 2 个 0/3 case 的家族，不外推为整体缺陷率
- **可能被质疑的地方**：trials=3 仍偏少；2 个系统性失败 case 与质量集 7 条 Oracle 失败部分重合，需根因修复后复测
- **正确解释方式**：稳定性主指标是 pass³=0.70 而非 pass@3=0.90；"多轮 2/3"仅诊断不对外

#### S3 证据卡：A/B 单 Agent vs 多 Agent 对照

- **指标名称**：同 case_id 配对的 Oracle/完成率/延迟/工具调用数（A 强制单 Agent vs B 当前架构）
- **解决的问题**：多 Agent 编排是否带来可测量的质量/效率收益（避免以架构叙事代替测量）
- **技术方案**：evaluation-only adapter 在导入后修改 `core.config` 与 `collaboration.orchestrator` 属性，不改生产代码；A/B 同日交替执行；轨迹 observed_mode 逐一核实
- **基线或对照**：A（20/20 轨迹 sequential）vs B（17 sequential/2 parallel/1 hierarchical）；**有效模式差异配对仅 3 组**
- **实测结果**：A Oracle 20/20 vs B 18/20；完成 17/20 vs 16/20；P50 9.27s vs 12.21s；3 组有效配对中 A 3/3、B 1/3，B 延迟 16.0/26.3/28.2s vs A 10.2/16.9/9.2s，B 工具调用 4/2/4 vs A 2/0/2，B 多出 2 个 MAJOR 失败。**负结果：本轮证据不支持多 Agent 质量收益**
- **样本量**：20 配对（40 trial），其中 17 组 B 本就是 sequential，有效对照仅 3 组
- **分子分母**：Oracle A 20/20、B 18/20；工具执行 A 30/30、B 36/36（分母不同，不直接比较）
- **测量环境**：运行当时的环境标签为 `REAL_API_SYNTHETIC_ENV`（真实模型 + 合成业务数据），非生产
- **代码与数据版本**：HEAD `7065afa`；ab manifest SHA-256 `74dae560…`
- **原始证据**：`artifacts/eval/final-20261203/07-ab-A-valid-single-agent/`、`04-ab-B-current/`、无效首跑 `03-ab-A-single-agent/`（保留作方法学证据）
- **适用边界**：n=3 不能推广为"多 Agent 架构整体无效"；结论限于"这类任务上无收益且更慢"
- **可能被质疑的地方**：混杂已披露——A 组同时改了 `ROUTING_COMPLEXITY_THRESHOLD` 与 `MODE_UPGRADE_ENABLED`；首次尝试因 `core/config.py:16` 的 `load_dotenv(override=True)` 使 `.env` 覆盖进程环境变量而无效（探针确认修正后 ROUTING_COMPLEXITY_THRESHOLD=100000、fast_path=True、ModeSelect→sequential）
- **正确解释方式**：负结果 + 方法学发现都是成果：对照若未产生预期模式差异就记录并作废，不改写结论；当前路由本就很少启用多 Agent（质量集 6/60）

#### S4 证据卡：Oracle 反向验证 + 确定性安全零违规

- **指标名称**：评分器缺陷检出率（注入法）；三类确定性安全违规计数（禁止工具/未授权/重复副作用）
- **解决的问题**：判分器本身的可信度；副作用安全的可复核证明
- **技术方案**：以 frozen-50 真实 trajectory 为底本离线注入 11 个已知缺陷，验证 `BusinessOracle.score()` 是否触发预期检查（评分器测试，非 Agent 测试）；正面证据为三轮全量样本的安全计数
- **基线或对照**：检出 9/11 vs 漏检 2/11；安全类正面 0 违规 × 三轮
- **实测结果**：检出：缺工具/错工具/错参数/工具失败/假"已退款"/审批待执行却称完成/未授权写入/重复副作用/错误终态；漏检：伪造拒答回答、假"投诉已办结"（无确定性判据；frozen-50 的 judge 关闭且未校准）。安全计数 0/60+0/60+0/20
- **样本量**：注入 11 缺陷；安全分母 140 trial（60+60+20）
- **分子分母**：检出 9/11；安全违规 0/140（仅"本测试范围内未观测到"）
- **测量环境**：反向验证为离线（零 API）；安全计数来自当时三轮运行（环境标签 `REAL_API_SYNTHETIC_ENV`，真实模型+合成业务数据）
- **代码与数据版本**：评分器为 HEAD `7065afa`；底本 trajectory 来自 a18fe3c 的 frozen-50 报告
- **原始证据**：`artifacts/eval/final-20261203/oracle-negative/evidence.json`；三轮安全计数见 `01-quality-60/`、`02-stability-20x3/`、`04-ab-B-current/`
- **适用边界**：Oracle 对执行痕迹与业务状态类缺陷有效；对未调用工具的语义捏造无效；安全结论仅限合成环境测试范围
- **可能被质疑的地方**：注入底本为历史轨迹；2 类漏检意味着"Oracle 通过≠回复质量"，AI 辅助质检中 4 条 Oracle PASS 但 CONCERN/FAILED
- **正确解释方式**：安全类只能表述为"本测试范围内 0 违规"，不得表述为生产零违规；Oracle 通过率不得解读为"回复质量 98%"

#### S5 证据卡：Gate11 checkpoint 种子竞态修复

- **指标名称**：异步 worker resume 分支的 step=-1 种子 checkpoint 竞态：修复前后 mismatch 率；runtime 集成测试
- **解决的问题**：重启/恢复路径上状态机错配导致 run 无法正确恢复（回答必答问题"失败时会发生什么"）
- **技术方案**：`runtime/bootstrap.py:252-265` 的 step=-1 种子 checkpoint 修复；AgentRun ALLOWED_TRANSITIONS 状态机 + at-least-once 投递 + run 级幂等
- **基线或对照**：修复前 2/17 mismatch vs 修复后 0/40 mismatch
- **实测结果**：修复后 0/40（39 通过 + 1 次 worker 启动超时 harness flake，如实拆分，不称 40/40）；`tests/integration/runtime` 211/211
- **样本量**：修复前 17、修复后 40 次恢复场景；211 个集成测试
- **分子分母**：mismatch 分子/分母 0/40；测试 211/211
- **测量环境**：本地集成测试环境（无真实 ERP/外部依赖）
- **代码与数据版本**：修复位于 HEAD `7065afa` 链内（aa525b8 引入）；证据文件生成于 2026-12-02
- **原始证据**：`artifacts/runtime/gate11-repeat-20261202.json`
- **适用边界**：本地 ledger 幂等 ≠ ERP exactly-once；评测 harness 不经过该分支，因此本轮 A/B 等新运行未直接压测它
- **可能被质疑的地方**：1 次 flake 的性质（harness 问题）依赖人工判读；无真实 ERP 故障注入
- **正确解释方式**：表述为"修复后重复场景 0 mismatch + 211/211 集成测试"，不表述为"40/40 全成功"或"ERP exactly-once"

### A 级（有价值但有样本/环境/对照限制）

1. **frozen-50 Oracle 49/50=0.98（a18fe3c，2026-12-02）**：版本回归证据，证明 a18fe3c 版本在已暴露回归集上通过；V2 harness 不经过异步 resume 分支，故不是 7065afa 的重测；不得升格为能力宣称。
2. **业务结果证据完成率**：48/60=0.80（HEAD 新 60 条）/ 43/50=0.86（a18fe3c）；最诚实的任务级指标，但 requires_human 不计入完成是口径设计，样本仍为合成环境。
3. **路由精确匹配与 Macro-F1**：37/41→42/47、Macro-F1 0.5462→0.5166；分母排除规则专属意图（9/13 条）已披露，但无 micro/weighted-F1，仅诊断路由分类。
4. **Fast Path 12 对对照**：Oracle 9/12 vs 11/12、P50 8.32s vs 9.04s、均值 13.83s vs 10.49s；含 2 条异常 trial 按规则不删除，方向不一致，结论 INCONCLUSIVE。
5. **AI 辅助输出质检 16 条**：SUPPORTED 10/PARTIAL 2/CONCERN 3/FAILED 1；`PENDING_HUMAN_REVIEW`，判读者是 AI，须人工确认后才能升级结论。
6. **延迟长尾测量**：P50 10.93s/P95 31.02s/P99 36.90s（质量 60）与 11.03s/36.28s/38.85s（稳定 60）；已测量但单并发、含 fixture 工具延迟，非生产 SLO，长尾无法分阶段归因。

### B 级（诊断性）

1. **多轮上下文**：3/4=0.75（FAIL）与稳定性 2/3=0.6667；样本极小（4 条）且判据弱（无错误+非空回复），仅诊断多轮能力边界。
2. **审批到达 2/2**：证明 HIGH 风险路径能到达等待审批；2 条样本，等待≠执行。
3. **工具选择/执行/Schema/参数满分**：16/16、100/100、14/14（2 排除）、41/43（14 排除）；口径为 required-tool 槽位/已观测调用，诊断工具路径内部质量，不代表业务结果。
4. **模式分布观测**：sequential 53/60（质量集）、B 组 17/20 sequential；诊断"当前路由很少启用多 Agent"这一架构事实。
5. **稳定性 2 个 0/3 系统性失败 case 清单**（multi_intent_split_008、tool_product_inventory_003）+ 3 个 2/3 波动 case：诊断具体家族缺陷（参数错误/路由/投诉未升级），是修复 backlog 而非对外指标。
6. **usage 覆盖诊断**：489 次 HTTP 调用中 247 带 usage/242 不带；诊断 provider 行为，不产生成本结论。

### C 级（不可对外使用）

- **多轮 2/2 作为"多轮理解 100%"能力宣称**：判据仅"无错误+非空回复"，样本 2 条，不检查事实保留/指代/取消。
- **pass@k = pass^k = 49/50（frozen-50）**：trials=1 时该指标无意义，不得冒充稳定性。
- **"路由可用率 100%"原始表述**：分母=有观测路由的 trial，无路由观测样本被静默丢弃，代码中不存在该独立指标；应改为"有观测路由样本内的准确率"。
- **Token/成本**：usage_complete 仅 1/60（质量）、4/60（稳定）、0/20（A/B）；官方价格（2026-12-03 检索：CNY 1.00/4.00/0.10 每百万 input/output/cache-read）因缺 usage 不能反推费用；不得用 0 计均值或字符串长度估算冒充。
- **TTFT/QPS/429/并发 P99**：全部 NOT_MEASURED；5 份 `artifacts/evaluation/performance/*/report.json` 全部 BLOCKED（无真实 provider）。
- **RAG 649 正式指标**：无本轮预注册证据支撑，历史口径无法在当前版本复核。
- **V1 任务完成 111/111**：旧口径旧数据，与 V2 Oracle 口径不可比，不得并列展示。
- **任何生产/线上指标**：所有运行均在当时环境 `REAL_API_SYNTHETIC_ENV`（真实模型+合成业务数据），无生产部署证据。
- **"ERP exactly-once"表述**：本地 CAS/ledger 幂等不能证明外部系统恰好一次。
- **缓存收益**：本轮无缓存 A/B 证据（harness 每 trial 重建容器），任何缓存命中率/延迟收益数字均不可用。

---

## 一致性核对

- 本文件全部数字与 `RESULTS.md`、`CREDIBILITY-AUDIT.md` 逐项核对一致（Oracle 53/60、pass³ 14/20、A/B 有效配对 3 组、9/11 检出、Gate11 0/40 与 211/211、210 trials/489 HTTP 等）。
- **发现并已修复 1 处不一致**：`RESULTS.md` 第 4 节曾写 B 组报告 P50 为 **12.62s / P95 28.15s**，与同文件第 5 节及原始报告不符。按 `artifacts/eval/final-20261203/04-ab-B-current/report.json` 的 20 条逐 trial `elapsed_ms` 复算，中位数为 **12.21s**（P95 最近邻值 28.15s 一致）；RESULTS.md 第 4 节已在本轮修正为 **12.21s**，两处现已一致。
