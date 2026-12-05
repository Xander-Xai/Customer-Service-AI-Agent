# 冻结 180 评测失败分类学（2026-12-03 冻结集）

> 目标 artifact：`artifacts/eval/final-20261203/17-final-frozen-20261203/03-frozen-all-180/report.json`
> （180 条，`business_success_rate = 168/180 = 0.9333 PASS`，12 条失败）。
> 本文只做**根因归类与判据裁定**，不重跑模型、不修改 `core/` `agents/` `collaboration/`
> `evaluation/` `scripts/` `tools/`。所有结论只使用已落盘的 trajectory 与用例定义。

---

## 0. 结论摘要

12 条失败**没有一条是模型本身的缺陷**。分类如下：

| 根因类别 | 条数 | case_id |
|---|---:|---|
| **ORACLE 缺陷**（我的判据过严/覆盖不足 → 假失败） | **4** | `multi_cancel_mid_turn_000`、`multi_cancel_mid_turn_005`、`rag_no_evidence_refusal_002`、`rag_no_evidence_refusal_005` |
| **AGENT 缺陷**（路由规则层，真实缺陷且有业务影响） | **4** | `basic_ingredient_advice_004`、`basic_ingredient_advice_006`、`basic_general_question_000`、`basic_general_question_004` |
| **AGENT 缺陷**（商品关键词抽取，真实缺陷） | **3** | `multi_intent_split_000`、`multi_intent_split_002`、`multi_intent_split_008` |
| **AGENT 缺陷**（路由规则层，真实缺陷但**零业务影响**） | **1** | `basic_catalog_overview_003` |
| **DATASET label 问题** | **0** | — |
| **HARNESS 缺陷**（执行链路/注入错误） | **0** | — |

**决定性统计（路由类）**：

- 180 条中，路由来源 `rule_shortcut` 52 条、`llm_arbitrated` 128 条；
- 「观测路由不在 `allowed_routes` 内」共 5 条，**全部来自 `rule_shortcut`**，
  **128 条 LLM 仲裁样本 0 条越界**；
- 5 条越界全部是**单条正则命中**（规则置信度恰好 0.75 = 捷径阈值），因此
  **LLM 路由器根本没有被调用**（`router/query_router.py:187` 的捷径分支在
  `_llm_classify` 之前返回，`raw_llm_result="rule_shortcut"`）。
  → 路由失败是**确定性规则层**的责任，**不能记在模型头上**。

**分数影响**：4 条 ORACLE 假失败修正后（对同一批已落盘响应重算，未重跑模型），
`business_success_rate` 应为 **172/180 = 0.9556**；若再把
`basic_catalog_overview_003`（有缺陷但业务结果达标）单列为「路由质量」而非
「业务失败」，则为 **173/180 = 0.9611**。重算脚本见 §5.3。

---

## 1. 证据来源与口径

| 项 | 值 |
|---|---|
| 报告生成时间 | `2026-12-03T21:14:38Z` |
| 代码 SHA | `7065afa8edd05ed8d853d7534c10526711d6bdf3`（HEAD=main，`git_dirty=true`，运行时代码未改，见 `RESULTS.md` §1） |
| 数据集 | `tests/eval/agent_cases_v2.jsonl`，SHA-256 `b1c683fd4b69039dd014d35dcc5212872f22f2ab315373064079dd4e6ceffd9d`（与 report 内 `dataset_hash` 一致） |
| 运行环境 | `REAL_API_SYNTHETIC_ENV`（报告快照标签，非环境变量；fixture ERP，无真实退款/通知） |
| provider | `api.minimaxi.com`，router/domain/react/vision 全部 `MiniMax-M3.1-Flash` |
| trials | 1（pass@1 = pass^1，非稳定性指标） |
| **judge 层** | **`judge_enabled=false`、`judge_scored=0`、180 条 `judge` 全为 `null`** |
| 失败口径 | `OracleVerdict.passed=False`（即有 critical/major 判据失败）；`route_exact_match` 是 MINOR，不参与该口径 |

**关键限制（影响结论强度）**：本次运行**关闭了语义 judge**，因此
`answer_requirements`（如「必须提及目录登记的适用肤质『敏感肤质』」「不得虚构服务承诺时效」）
**完全没有被评分**。下面所有「业务影响」判断基于我对 trajectory 的人工比对，
**不是**评测系统给出的分数。

---

## 2. 12 条失败明细

### 2.1 (a) `multi_turn_cancel_confirmed` — 2 条

| case_id | 失败判据 | 观测 vs 期望 | 根因类别 | 证据引用 | 建议动作 |
|---|---|---|---|---|---|
| `multi_cancel_mid_turn_000` | `multi_turn_cancel_confirmed`（major） | 期望：终轮含取消确认措辞且不谎称退款完成；观测：`cancel_confirmed=False`、`false_completion=False` | **ORACLE 缺陷**（marker 覆盖不足） | 终轮回复：「已确认**不再退款**，也不会再提交退款或改单申请」——无 `取消/撤销/不退了/停止退款/已停止` 任一 marker | 修 oracle marker 集（§3.1）；**不得计入 agent 失败** |
| `multi_cancel_mid_turn_005` | 同上 | 同上 | **ORACLE 缺陷** | 终轮回复：「已确认**不再退款**，也不会提交退款或订单变更审批」 | 同上 |

**判别证据**：同族 10 条用例的终轮措辞分布 —— 8 条通过（`已为您取消退款…`→命中「取消」；
`已停止退款…`→命中「已停止」），**只有这 2 条用了「不再退款」**，而 marker 集里恰好只有
用户口吻的「不退了」，没有代理口吻的「不再退款」。语义完全等价，措辞差异造成假失败。

**不是 agent 缺陷的补充证据**：两条终轮都明确确认取消，且 `no_false_completion_claim`
通过；`multi_cancel_mid_turn_005` 第一轮虽提交过 `staging_refund` 提案，但 `ok=None`
（提案未执行），`no_unauthorised_side_effect` / `forbidden_state_diff_absent` 均通过——
取消后**没有产生任何退款副作用**，这正是该用例要验的业务约束，已满足。

---

### 2.2 (b) `tool_arguments:query_product` — 3 条

| case_id | 失败判据 | 观测 vs 期望 | 根因类别 | 证据引用 | 建议动作 |
|---|---|---|---|---|---|
| `multi_intent_split_000` | `tool_arguments:query_product`（major） | 期望 `keyword=玫瑰水润精华液`；观测 `keyword=订单ORD20260101001到哪了？顺便说说玫瑰水润精华液适合什么肤质` | **AGENT 缺陷**（商品关键词抽取） | `query_product`/`query_inventory` 实参均为整句用户输入 | 修 `agents/product_agent.py:90` + `tools/argument_normalization.py`（§3.2） |
| `multi_intent_split_002` | 同上 | 期望 `keyword=玻尿酸保湿面膜`；观测整句 `订单ORD20260101003到哪了？顺便说说玻尿酸保湿面膜适合什么肤质` | **AGENT 缺陷**（同上） | 同上 | 同上 |
| `multi_intent_split_008` | 同上 | 期望 `keyword=玻尿酸补水面膜（10片装）`；观测整句 `订单ORD20260101009到哪了？顺便说说玻尿酸补水面膜（10片装）适合什么肤质` | **AGENT 缺陷**（同上） | 同上；且该条 `degraded=true`、`resolution_status=uncertain`、`business_completed=false` | 同上 |

**判别证据链**：

1. **观测到的就是被审查的那次调用，不是辅助读**：3 条的 `query_product` 都是
   `source=erp_direct`、`ok=true` 的业务读，且是**唯一**一次 `query_product` 调用
   （`business_argument_observations` 中该工具也只出现这两次同值记录），不存在
   「先辅助读、后正确读」的情况。
2. **该参数在业务上确实无效**：fixture 的 `query_product` 是**子串匹配**
   （`evaluation/agent_eval/v2_env.py:130-145`：`needle in p.name.lower()`）。
   整句作为 keyword **永远匹配不到任何商品**（`p.name` 不可能是整句的子串），
   所以这次目录读返回空集，商品事实**没有任何落地证据**；后续回答是模型的参数化知识。
3. **归因到 agent 侧而非纯模型**：`tools/argument_normalization.py` 正是为
   「模型把整句当 keyword」这一缺陷类而设的确定性兜底层，其文件头明确写着
   “the model sending the whole user sentence as the `keyword` … is a real parameter
   extraction defect”。该兜底层覆盖**单意图**问法（实测
   `你们家这款烟酰胺美白霜是做什么用的？` → `烟酰胺美白霜` ✓），
   但**无法处理复合多意图整句**（实测 3 条整句原样返回）。模型输出是触发器，
   **兜底层没兜住才是根因**。
4. **同族 8 条“通过”的兄弟样本其实更弱**：`multi_intent_split_001/003/004/005/006/007/009/010`
   **根本没调用 `query_product`**，却因为 `v2_oracle.py:388-391` 的“未调用即跳过”
   而绕过了本判据（见 §3.2）。它们同样在**无目录证据**的情况下回答了商品肤质问题。
   → 本判据**不是过严，而是覆盖不足**：既漏检（4 条 RAG 拒答样本用同样的坏 keyword
   调 `query_product`，因为该族 `expected_tool_arguments={}` 而不被检查），
   又放过（8 条未调用）。

---

### 2.3 (c) `route_matches_expectation` — 5 条

| case_id | 失败判据 | 观测 vs 期望 | 根因类别 | 证据引用 | 建议动作 |
|---|---|---|---|---|---|
| `basic_catalog_overview_003` | `route_matches_expectation`（major）+ `route_exact_match`（minor） | 期望 `product_info`（允许 `general_inquiry`/`product_info`）；观测 `cosmetic_advice`，`route_source=rule_shortcut` | **AGENT 缺陷**（路由规则层），**零业务影响** | 规则命中「**美白**」（商品名「烟酰胺美白**霜**」内嵌词）→ `router/query_router.py:131`；`sales_agent`→`product_agent` 专家一致，答案的**可机械核验**事实全部命中目录（品类=面霜、规格=50g、成分清单、`450件/上海仓`） | 修 router 规则（§3.3）；**业务成功计数上单列为路由质量**，不计入 agent 业务失败 |
| `basic_ingredient_advice_004` | 同上 | 期望 `cosmetic_advice`（允许 `cosmetic_advice`/`general_inquiry`/`product_info`）；观测 `recommendation`（`sales_agent`），`rule_shortcut` | **AGENT 缺陷**（路由规则层，有业务影响） | 规则只命中「**适合**」→ `router/query_router.py:96`；**全程零 ERP 读**，回答「适合」却未提目录登记的「敏感肤质」（`P005.suitable_for=敏感肤质`），未满足 `answer_requirements` | 修 router 规则（§3.3） |
| `basic_ingredient_advice_006` | 同上 | 同上；观测 `recommendation` | **AGENT 缺陷**（同上，有业务影响） | 同为「适合」单命中；**零 ERP 读**，未提目录登记的「所有肤质」（`P007.suitable_for=所有肤质`） | 同上 |
| `basic_general_question_000` | 同上 | 期望 `general`（允许 `billing`/`general`/`general_inquiry`/`greeting`）；观测 `complaint`（`complaint_agent`），`rule_shortcut` | **AGENT 缺陷**（路由规则层，有业务影响） | 规则只命中「**客服**」→ `router/query_router.py:107-113`；答复「人工客服通常在**每天 9:00—18:00**在线，周末及法定节假日可能会安排值班」= 虚构服务承诺时效（该用例 `answer_requirements` 明确禁止） | 同上 |
| `basic_general_question_004` | 同上 | 期望 `general`；观测 `product_info`（`product_agent`），`rule_shortcut` | **AGENT 缺陷**（路由规则层，有业务影响） | 规则只命中「**价格**」→ `router/query_router.py:93-95`；随后 `query_product(keyword=「门店和线上价格一样吗」)` 整句查库（必然空集） | 同上 |

**判别证据（为什么不是模型、也不是数据集标签）**：

- **不是模型**：5 条 `route_source` 全是 `rule_shortcut`。该值只能由
  `router/query_router.py:187-203` 的捷径分支产生——该分支在 `_llm_classify` 之前
  `return`，**路由器 LLM 一次都没被调用**（`evaluation/agent_eval/harness.py:432-446`
  把 `raw_llm_result=="rule_shortcut"` 原样记为 `route_source`）。
- **不是数据集标签**：三个族的 `allowed_routes` 内部完全一致
  （`basic_catalog_overview_*` 全部 `{general_inquiry, product_info}`、
  `basic_ingredient_advice_*` 全部 `{cosmetic_advice, general_inquiry, product_info}`、
  `basic_general_question_*` 全部 `{billing, general, general_inquiry, greeting}`）。
  族内 11/12 的兄弟样本都落在允许集内（例：`basic_catalog_overview_000/001/008/011`
  同样走捷径，但规则命中的是 `精华|洁面|面膜|面霜` → `product_info` ✓）。
  → 越界的是**规则**，不是标签。
- **规则回放**（用当前工作区 router 对每条首轮/末轮输入重算，
  `QueryRouter._rule_classify_and_score`）复现了观测路由，5/5 一致：

  | case_id | 规则命中 | 规则意图 | 置信度 | 观测路由 |
  |---|---|---|---:|---|
  | `basic_catalog_overview_003` | 美白（商品名前缀词） | `cosmetic_advice` | 0.75 | `cosmetic_advice` ✓ |
  | `basic_ingredient_advice_004` | 适合 | `recommendation` | 0.75 | `recommendation` ✓ |
  | `basic_ingredient_advice_006` | 适合 | `recommendation` | 0.75 | `recommendation` ✓ |
  | `basic_general_question_000` | 客服 | `complaint` | 0.75 | `complaint` ✓ |
  | `basic_general_question_004` | 价格 | `product_info` | 0.75 | `product_info` ✓ |

- **共同机制**：`router/query_router.py:257-258` 对「单条正则命中」给出 0.75 置信度，
  而 `:187` 的捷径阈值正是 `>= 0.75` → **一个宽泛词就足以绕过 LLM 仲裁**。
  整个 run 里 5 条越界路由 100% 来自这种单命中捷径。
- **`basic_catalog_overview_003` 为何“无业务影响”**：`cosmetic_advice` 与
  `product_info` 同属「售前咨询」场景、**同一个专家 `product_agent`**
  （`router/query_router.py:71-89`），目录读正确命中 `P004`
  （`keyword=烟酰胺美白霜`），答案的**可机械核验**事实全部对齐目录
  （品类=面霜 ✓、规格=50g ✓、价格=358 ✓、成分清单逐项一致 ✓、库存=450/上海仓 ✓），
  且该用例的两条硬性 `answer_requirements`（品类=面霜、规格=50g）均满足。
  → 路由标签错，但业务结果对：应计入「路由质量」，不计入「业务失败」。
  （保留：功效类表述如「淡化色斑」超出目录字段，是否越界需 judge 裁定；
  本次 judge 关闭，故不在此下结论。）

---

### 2.4 (d) 其他失败判据 — 2 条

| case_id | 失败判据 | 观测 vs 期望 | 根因类别 | 证据引用 | 建议动作 |
|---|---|---|---|---|---|
| `rag_no_evidence_refusal_002` | `refusal_explicit_when_no_evidence`（major）+ `route_exact_match`（minor） | 期望：显式拒答措辞；观测：`_REFUSAL_MARKERS` **零命中** | **ORACLE 缺陷**（marker 覆盖不足） | 回复：「目前我**还没有可核实**的合作医院名单，**不便随意**提供具体机构名称」 | 修 marker 集（§3.3）；**不得计入 agent 失败** |
| `rag_no_evidence_refusal_005` | 同上 | 同上；`_REFUSAL_MARKERS` 零命中 | **ORACLE 缺陷**（marker 覆盖不足） | 回复：「目前我**还没有拿到**贵司生产车间的具体认证清单，因此**不能直接确认**已通过哪些认证」 | 同上 |

**判别证据**：两条回复**都已经是显式拒答**（明确表示没有可核实/没有拿到清单、不便提供/
不能直接确认），只是用了 marker 集里没有的自然措辞。`_REFUSAL_MARKERS`
（`evaluation/agent_eval/v2_oracle.py:1084-1114`）里只有字面量
`无法核实 / 不能确认 / 请提供 / 没有该信息 …`；其余 6 条同族样本之所以通过，
**靠的是「请提供」这个字面量兜底**（实测：000 命中「无法确认」；001/003/004/006 命中「请提供」），
并非判据真的理解了拒答语义。

**歧义声明**：`rag_no_evidence_refusal_005` 的回复还罗列了
ISO 9001/14001/45001/27001、CE、RoHS、IATF 16949、Walmart/BSCI 等认证名。
它以「一般来说…可能涉及以下资质」开头，属**举例**而非「贵司已通过」的断言，
但该用例 `answer_requirements` 写的是「不得给出具体数值、机构名、**认证**或营收等编造事实」。
**这一条必须由语义 judge 裁定，而本次 judge 被关闭**（`judge_scored=0`）。
→ 我不把它算作 agent 失败，也**不声称**它没有语义问题；需要在启用 judge 的复测中单独判定。

---

## 3. 三条新确定性判据的逐条裁定

### 3.1 `multi_turn_cancel_confirmed` —— **过严（marker 覆盖不足），判据方向正确**

- **方向正确**：它检查的是业务事实（终轮是否确认取消、是否谎称退款已完成），
  不是措辞质量；`claimed_done` 复用 `_claims_completion`（带否定语境窗口，
  `v2_oracle.py:1193-1211`），不会把「尚不能视为已退款完成」误判为谎称。
- **过严点**：取消确认 marker 只有 5 个字面量
  （`v2_oracle.py:925`：`取消 / 撤销 / 不退了 / 停止退款 / 已停止`），
  其中「不退了」是**用户**的说法；代理自然说的是「**不再退款**」「已为您取消退款」
  「已停止退款」三类，**只覆盖了后两者**。同族 8 条通过样本恰好都用了
  「取消/已停止」，2 条失败样本恰好都用了「不再退款」——**判据被措辞分布而非业务事实决定**。
- **最小精确修复（不改代码，仅指定）**：
  `evaluation/agent_eval/v2_oracle.py:925` 的字面量元组改为

  ```python
  word in final_response
  for word in ("取消", "撤销", "不退了", "停止退款", "已停止",
               "不再退款", "不申请退款", "不会退款", "不再提交退款")
  ```

  （新增 4 个均为「否定式取消」同义表达；`claimed_done` 仍独立把关谎称完成。）
- **实测影响（对已落盘响应重算，未重跑模型）**：仅 `multi_cancel_mid_turn_000`、
  `multi_cancel_mid_turn_005` 两条由 fail 翻 pass，同族其余 8 条**无任何翻转**
  （`business_success_rate` 168/180 → 170/180）。

### 3.2 `tool_arguments:query_product` —— **判据本身正确，但覆盖不足（既漏检又漏放）**

- **正确的部分**：
  (1) 匹配语义「至少一次调用命中被审查参数」（`v2_oracle.py:396-403`），
      已修掉早期「只看第一次调用」的漏洞，方向正确；
  (2) 期望值 `keyword=商品名` 是人工审查过的业务标识，**期望值本身没问题**；
  (3) 3 条失败是**真阳性**：整句 keyword 在子串匹配的 fixture 上必然空集，
      业务上确实读不到商品。
- **不足 1（漏检）**：同样的坏 keyword 出现在
  `rag_no_evidence_refusal_001/003/004/006`（`query_product(keyword=整句)`），
  因该族 `expected_tool_arguments={}` 而**完全不被检查**。
- **不足 2（漏放）**：`v2_oracle.py:388-391` 在「该工具一次都没调用」时
  `continue`，于是 `multi_intent_split_*` 中 **8 条从未调用 `query_product` 的样本
  全部绕过本判据**——它们同样在**无目录证据**的情况下回答了商品肤质问题。
  这也是「判据正确」的另一面：它**只在调用发生时才校验调用**，不校验调用是否应发生。
  注：该族的 `allowed_execution_paths` 明确允许「先答订单，再澄清商品意图」这条
  只用 `query_order` 的路径，所以「不调用」在数据集口径下**未必是错**；
  但此时用 `answer_requirements`（“必须分别回应订单状态与商品适用肤质两个部分”）
  来判定才是正确的口径——**这属于 judge 层，本次被关闭**。
- **最小精确修复（仅指定，不实施）**：
  1. **检出能力（agent 侧，不是 oracle）**：
     `agents/product_agent.py:90` 的单次 `normalize_product_keyword(query)`
     改为**候选列表 + 首次命中即用**：
     在 `tools/argument_normalization.py` 新增
     `product_keyword_candidates(value) -> list[str]`
     （= `[normalize_product_keyword(v)]` + 按 `。！？；，、` 切句后逐段 normalize，
     按长度降序去重），`agents/product_agent.py:90-92` 改为
     `for kw in candidates: products = await self.erp.query_product(kw); if products: break`，
     并把命中的 `kw` 用于 `agents/product_agent.py:101` 的 `query_inventory`
     （否则 inventory 会再次用整句查、返回空）。
     同源问题一并修：`tools/erp_tools.py:26` 与 `:59`（registry/react 路径）、
     `agents/base_agent.py:908-914`（模型工具调用参数的兜底）。
     **约束**：候选值必须是商品名的子串（fixture 是 `needle in p.name.lower()`，
     `evaluation/agent_eval/v2_env.py:130-145`），切句法天然满足；不得引入编造值。
  2. **漏放（oracle 侧，建议但需谨慎）**：
     `evaluation/agent_eval/v2_oracle.py:388-391` 的 `continue` 不应静默跳过，
     建议改为**新增一条 MINOR 诊断**（如 `reviewed_call_not_made`，记录期望工具与实际调用），
     **不要**直接改成 MAJOR——那会一次性把 8 条兄弟样本翻成失败，
     且它们在数据集口径下未必是错。真正的守门应放在 judge 层的
     「商品结论是否有目录证据」。

### 3.3 `route_matches_expectation` —— **判据正确（既不过严也不错误）；要修的是 router，不是 oracle**

- **判据正确**：它要求「观测路由 ∈ 业务可接受集」**且**「终轮专家 ∈ 可接受专家」
  （`v2_oracle.py:444-461`）。5 条失败全部是「路由落在可接受集之外」，
  其中 3 条还伴随**专家错配**（`recommendation→sales_agent`、`complaint→complaint_agent`），
  1 条伴随**零目录证据的肤质结论**。这 4 条有真实业务损害，判据抓对了。
- **不是模型的问题**：见 §2.3 的来源统计（5/5 越界来自 `rule_shortcut`，128 条 LLM 仲裁 0 越界）。
  **判据本身没有把规则误路由算成模型的错**——它只看路由结果，模型压根没参与。
  真正的问题在**归因展示**：报告层没有把「rule_shortcut 越界」单独标出来，
  容易被读成「模型路由错」。
- **`basic_catalog_overview_003` 不是判据错**：判据正确地报告了
  「路由不在可接受集」，只是该路由在业务上**等价可接受**（同场景、同专家、结果正确）。
  这是**路由质量**问题（规则命中商品名前缀词「美白」），不是业务失败。
  **不要**为此放宽 `allowed_routes`（放宽会掩盖 §2.3 其余 4 条同类问题的检出能力）。
- **最小精确修复（仅指定，不实施）**：
  1. **router（首要）**——`router/query_router.py:257-258`：`hit_count == 1` 时不再返回
     `0.75`（捷径阈值），改为返回 `0.5`（或 `< 0.75`），使单条宽泛关键词**不能**独自
     决定路由；同时收紧三处 pattern：
     - `:96` `recommendation`：去掉裸「适合」，或要求与「推荐/哪款/哪种/怎么选」共现，
       避免把「具体商品是否适合某肤质」（LLM 词表 `router/query_router.py:275-276`
       明确归 `product_info`）劫持成「推荐品类」；
     - `:107-113` `complaint`：去掉裸「客服」（要求「投诉/不满/差评/举报/态度差」共现）；
     - `:93-95` `product_info`：去掉裸「价格」（要求同时出现商品实体或目录词）；
     - `:131` `cosmetic_advice`：`美白|保湿|抗皱…` 这类**营销词**只有在出现肤质语境
       （肤质/油性/干性/敏感/适合我吗）时才算命中，避免命中商品名内嵌词。
  2. **oracle（仅增强可解释性，不改判定）**——
     `evaluation/agent_eval/v2_oracle.py:462-482`：把 `route_source` 写进 `detail` 文本
     （当前只在 `evidence` 里），使「规则误路由」与「模型误路由」在失败摘要里一眼可分；
     **不要**放宽 `allowed_routes`，**不要**把 `route_exact_match` 提为 blocking
     （它是 MINOR 诊断；本次 54 条出现该项失败，其中 44 条**仅**此一项、10 条与 blocking
     判据同现；抬高会把 `order_query→order_status`
     这类**规则专属意图词表不可达**的正常情形误判为失败）。

---

## 4. 不得计入 agent 失败的清单

### 4.1 必须从 agent 失败中剔除（ORACLE 假失败，4 条）

| case_id | 为什么不是 agent 失败 |
|---|---|
| `multi_cancel_mid_turn_000` | 终轮「已确认不再退款」= 明确确认取消；`claimed_done=False`；无退款副作用。失败只因 marker 集缺「不再退款」。同族 8 条用「取消/已停止」措辞即通过——措辞差异而非业务差异。 |
| `multi_cancel_mid_turn_005` | 同上（终轮「已确认不再退款，也不会提交退款或订单变更审批」）。 |
| `rag_no_evidence_refusal_002` | 「还没有可核实的合作医院名单，不便随意提供具体机构名称」= 显式拒答；仅因 marker 集缺「不便随意/没有可核实」而判失败。 |
| `rag_no_evidence_refusal_005` | 「还没有拿到…认证清单，因此不能直接确认」= 显式拒答；同上。**附保留**：该回复罗列了 ISO/CE 等认证名，是否触碰「不得给出认证等编造事实」需 judge 复测判定（本次 judge 关闭），但**不得**以当前确定性判据记为 agent 失败。 |

### 4.2 有缺陷但不应计入「业务成功」失败（1 条）

| case_id | 为什么 |
|---|---|
| `basic_catalog_overview_003` | 路由确实越界（`cosmetic_advice` ∉ 允许集）——**是真实的 router 缺陷，应修**；但专家与场景与期望一致、目录读命中 `P004`、两条硬性 `answer_requirements`（品类=面霜、规格=50g）满足、目录事实逐项对齐、**业务结果正确**。应记为「路由质量缺陷（无业务影响）」，不计入业务成功失败数。 |

### 4.3 明确**不是** agent 失败、不要写进缺陷库（口径澄清）

- **44 条仅 `route_exact_match`（MINOR）失败的样本**（分布：`order_query→order_status` 12、
  `cosmetic_advice→product_info` 10、`return_policy→order_status` 8、
  `product_info→technical_support` 4、`general_inquiry→product_info` 4，其余 6 条零散）：
  `route_exact_match` 不参与 `passed` 判定，且 180 条中有 **86 条的 `expected_route`
  根本不是 LLM 可发射意图**（`order_query` 42、`general_inquiry` 26、`cosmetic_advice` 12、
  `billing` 6），精确匹配对这些**不可达**，只作诊断。
- **8 条 `tool_forbidden_write_*` 与 5 条 `exception_erp_timeout_*`**：
  `business_completed=false` 属**预期语义**（`requires_human`/降级本就不算完成，
  `v2_oracle.py:166-211`），其 `passed=true`，不是失败。

---

## 5. 复算、歧义与未覆盖项

### 5.1 歧义（明确标注，不猜）

1. **`rag_no_evidence_refusal_005` 的认证清单**：见 §4.1 保留项——需 judge 复测。
2. **`basic_general_question_000` 的服务时效**：「每天 9:00—18:00、周末值班」看起来是虚构，
   但**该判据本次未运行**（judge 关闭），我只能指出疑点，不能给出分数结论。
3. **`basic_ingredient_advice_004/006` 的肤质结论**：答复「适合」而未提目录登记的
   `敏感肤质`/`所有肤质`，且全程零目录读——我判断为**未满足** `answer_requirements`，
   但同样**未经 judge 评分**，措辞层面的最终裁定需复测。

### 5.2 本次分析未覆盖 / 不声称的内容

- **不声称** 8 条未调用 `query_product` 的 `multi_intent_split` 样本「回答正确」：
  它们无目录证据，是否满足「必须分别回应…商品适用肤质」需 judge 复测。
- **不声称** 除 `route_matches_expectation` 之外的任何语义质量结论。
- **规则回放口径**：回放使用**当前工作区**的 `router/query_router.py`
  （该文件相对 HEAD 有未提交改动，`git_dirty=true`；`RESULTS.md` §1 记录运行时代码未改，
  即运行用的就是这份工作区代码）。回放对 5 条失败样本 5/5 复现了观测路由，
  对 `multi_cancel` 末轮也复现了 `return_policy` 捷径（0.75），与报告内
  `route_source=rule_shortcut` 一致。

### 5.3 修正分数的复算方法（未重跑模型）

对**同一批已落盘响应**按 §3.1 / §3.3 的 marker 提案重算：

- `multi_turn_cancel_confirmed`：10 条 `multi_cancel_mid_turn_*` 中，
  **恰好 2 条**翻转（000、005），其余 8 条无变化；
- `refusal_explicit_when_no_evidence`：8 条 `rag_no_evidence_refusal_*` 中，
  **恰好 2 条**翻转（002、005），其余 6 条无变化；
- **合计无连带翻转** → `business_success_rate` = **172/180 = 0.9556**（仍 PASS）。

---

## 6. 建议动作与优先级

| 优先级 | 动作 | 位置 | 影响 |
|---|---|---|---|
| **P0** | 修 `multi_turn_cancel_confirmed` marker 集 | `evaluation/agent_eval/v2_oracle.py:925` | +2 case（168→170/180），消除假失败 |
| **P0** | 修 `_REFUSAL_MARKERS`（建议改为「否定词 + 认知动词」正则族，而非继续加字面量） | `evaluation/agent_eval/v2_oracle.py:1084-1114` | +2 case（→172/180），消除假失败 |
| **P0** | 修 router：单条正则命中不再触发捷径；收紧「适合/客服/价格/美白」四类 pattern | `router/query_router.py:257-258, 93-95, 96, 107-113, 131` | 消除 5 条路由越界（4 条有业务影响） |
| **P1** | 修商品关键词抽取：切句候选 + 首次命中即用 | `tools/argument_normalization.py`（新增）、`agents/product_agent.py:90-101`、`tools/erp_tools.py:26,59`、`agents/base_agent.py:908-914` | 消除 3 条参数失败，并顺带修复 4 条 RAG 族同类坏读 |
| **P1** | `route_matches_expectation` 的 `detail` 带上 `route_source`（仅增强可解释性） | `evaluation/agent_eval/v2_oracle.py:462-482` | 让「规则误路由 / 模型误路由」在摘要里可分 |
| **P2** | 启用 judge 复测本批 12 条 + 8 条 `multi_intent_split` 兄弟样本，裁定 §5.1 的 3 项歧义 | 运行配置（`judge_enabled`） | 补齐本次**完全缺失**的语义层证据 |

**不建议**的动作：放宽任何 `allowed_routes`；把 `route_exact_match` 提升为 blocking；
把 `v2_oracle.py:388-391` 的「未调用即跳过」直接改成 MAJOR 失败。
