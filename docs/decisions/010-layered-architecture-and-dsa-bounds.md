# ADR-010: 分层模块边界与核心数据结构复杂度边界

**日期**：2026-12-28
**状态**：已采纳
**决策者**：项目负责人

## 背景

仓库的顶层 Python 包路径已被导入、Docker 构建、Alembic 迁移、
脚本与契约测试守卫共同依赖，物理重排会带来大面积破坏和无关 diff。
与此同时，检索与内存缓存存在可度量的复杂度缺口：`BM25Retriever` 的
接口语义是倒排索引，但搜索与删除仍按全量扫描/全量重建 DF 实现；
`InMemoryToolResultCache` 是无界 `dict`，TTL 只在 `get()` 时懒清理。
需要用文档固化逻辑分层和可复现的数据结构边界，而不改变既有外部接口、
状态归属或 2026-11-25 架构冻结边界。

## 决策

- **保持顶层 Python 包路径稳定，发布四层逻辑模块地图**：不物理移动或
  重命名现有顶层包；在 `docs/architecture.md` 发布 Entrypoint /
  Orchestration / Capability / Durable Runtime & Governance 四层逻辑视图。
- **BM25Retriever 采用真正的 term→doc 倒排表与 Top-K 堆**：
  `_postings[collection][term] = {doc_idx: tf}`；查询只遍历查询词对应的
  posting 候选；`metadata_filter` 严格在 Top-K 截断之前应用；使用
  `heapq.nlargest(top_k, key=(score, -doc_idx))` 保持同分原始顺序；
  `remove_documents` 增量更新 postings、DF、`_total_terms`、`avg_dl`，
  在活跃文档为 0 或墓碑数超过槽位一半时执行 `_compact_collection`。
  保留原公开 API、BM25 参数（`K1=1.5`、`B=0.75`）、平滑 IDF 与重复查询词
  按词频（`Counter`）累乘的评分语义。
- **InMemoryToolResultCache 采用有界 OrderedDict LRU + TTL**：
  默认 `max_entries=1024`（keyword-only）；读取命中时 `move_to_end`，
  过期条目立即删除；写入更新已有键时刷新 TTL 与最近使用顺序且不重复占用
  容量；达到容量时先清除全部过期条目，再从 LRU 尾部 `popitem(last=False)`
  淘汰；`max_entries=0` 安全禁用，负数抛 `ValueError`。不修改
  `RedisToolResultCache`、`ToolCachePolicy`、`cacheable_result` 与
  `canonical_tool_cache_key`。
- **公开数据结构与复杂度边界**：在 `docs/architecture.md` 的同一边界表中
  同时记录 BM25、工具结果缓存以及 `response_cache.py` L1/L2/L3 三层的
  结构与复杂度约束；精确基准数字只作为有来源的合成测量保存在本 ADR，
  不写成生产 SLA。

## 理由

- **为什么不做物理包重排**：逻辑分层可以在不触碰导入路径、容器构建、
  Alembic 配置、部署清单和 `tests/unit/test_repository_contract.py` 等
  契约守卫的前提下降低阅读成本；物理移动会扩大 diff、制造合并冲突，并与
  `docs/architecture.md` 的 2026-11-25 架构冻结门禁相冲突。替代方案
  （直接迁移目录）收益主要是视觉整齐，风险却覆盖运行时和发布链路。
- **为什么 BM25 使用 posting list + heapq.nlargest + 增量压缩**：旧实现
  每次查询做 `O(N·Q)` 全量扫描与 `O(M log M)` 排序，每次删除重建全量 DF；
  posting list 把候选限制到命中词文档，堆选择把排序成本降到
  `O(M log K)`（K=`top_k`），`metadata_filter` 前置保持与 dense 通道一致的
  filter-before-limit 语义；删除按文档 term 增量维护 DF，墓碑压缩把全量
  重建限制在阈值触发时，避免每次删除的 `O(total corpus terms)` 开销。
  替代方案（仅优化排序但保留全量扫描、或每次删除全量重建）不能同时改善
  搜索和删除路径。精确分数一致性由与 brute-force 参考比对测试约束。
- **BM25 H1 合成基准（PR #119 T02）**：本地 Python 3.10、合成语料
  （`t02-evidence.md` 记录）；相同的 H1 脚本前后对比：

  | N | Search baseline (ms/q) | Search after (ms/q) | Search speedup | Remove baseline (ms) | Remove after (ms) | Remove speedup |
  |---:|---:|---:|---:|---:|---:|---:|
  | 173 | 0.348 | 0.205 | 1.70x | 0.61 | 0.18 | 3.39x |
  | 1000 | 1.859 | 0.958 | 1.94x | 3.36 | 0.95 | 3.54x |
  | 5000 | 10.731 | 5.090 | 2.11x | 18.53 | 4.95 | 3.74x |

  上述数字来自本地 Python 3.10 合成环境，不是生产 SLA；真实语料、真实
  流量与生产性能仍为 `NOT_VERIFIED`。
- **为什么工具结果缓存使用有界 OrderedDict LRU + 过期优先淘汰**：旧实现
  是无界 `dict`，洪泛写入会持续占用内存，且过期条目只有在 `get()` 命中时
  才被删除；`OrderedDict` 提供平均 `O(1)` 的读取、`move_to_end` 刷新与
  `popitem(last=False)` 尾部淘汰；容量达到上限时先清理过期条目，避免已过期
  条目把仍然热用的活跃条目挤出；`max_entries` 提供硬内存上限且保留默认
  构造行为。替代方案（只加 LRU 不先清过期、只加 TTL 不设容量上限、或直接
  切到 Redis 实现）分别会保留过期占位、放弃内存上界或改变跨进程语义与
  测试面。
- **工具结果缓存 H1 合成基准（PR #119 T03）**：同一本地 Python 3.10 合成
  环境的前后记录（`t03-evidence.md`）：`entries=5000 / mem_delta=2118.1 KiB`
  → `entries=1024 / mem_delta=498.6 KiB`。这证明本进程内条目硬上限生效，
  但不是生产内存配置或延迟 SLA，生产内存与多副本行为 `NOT_VERIFIED`。

## 影响

- **正面**：在不改变顶层导入路径、部署与契约测试的前提下提供清晰的四层
  模块职责地图；BM25 搜索在命中词较少时显著缩小候选集，删除不再每次全量
  重建 DF；工具结果缓存获得 1024 条硬上限并优先回收过期条目；精确基准
  数据、环境与限制与决策一起留痕。
- **负面 / 边界**：四层地图是逻辑文档，不会自动强制 Python 包间 import
  方向；`core/` 同时包含编排图定义与共享运行时/治理原语，映射时需按子模块
  说明；BM25 仍是进程内索引，墓碑压缩触发时存在一次 `O(N_slots + 活跃
  term 数)` 的重建成本；LRU 缓存是进程内内存结构，不跨 worker 共享；
  H1 数字是本地 Python 3.10 合成语料测量，不能作为生产 SLA 或真实 ERP/
  供应商性能证明；响应缓存的生产在线图发布门禁保持原样，不被本决策改变。

## 来源文档

- [docs/architecture.md](../architecture.md)
- [docs/decisions/006-cache-and-tool-result-context-architecture.md](006-cache-and-tool-result-context-architecture.md)
- [docs/decisions/008-current-rag-retrieval-architecture.md](008-current-rag-retrieval-architecture.md)
- [docs/decisions/009-distributed-agent-runtime.md](009-distributed-agent-runtime.md)
- [docs/design/agent-runtime.md](../design/agent-runtime.md)
- [docs/design/runtime-state-ownership.md](../design/runtime-state-ownership.md)
- [docs/reference/current-state.md](../reference/current-state.md)
- PR #119（`perf/dsa-bm25-and-tool-cache`）T02/T03 实现与 H1 基准记录
  （`t02-evidence.md`、`t03-evidence.md`）。
