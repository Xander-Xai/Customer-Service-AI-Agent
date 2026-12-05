# Phase 7 — Progressive Tool Disclosure Analysis

> **Document ID:** `TOOL-DISCLOSURE-ANALYSIS-20261203`
> **Measurement time:** 2026-12-03T19:47Z
> **Repository snapshot:** branch `main`, commit `7065afa8edd05ed8d853d7534c10526711d6bdf3` (dirty worktree, 53 entries)
> **Mode:** read-only analysis. No source, test, script or configuration file was modified. The running real-model eval queue was not touched.
> **Scope:** decide whether this project needs progressive tool disclosure, based on measured tool counts and JSON-schema token cost. No dynamic system is built by this document.

## 1. What the code actually does

### 1.1 One flat registry, no selection API

`ToolRegistry.get_openai_tools()` serializes **every** registered tool, in registration order, with no filter argument:

- `tools/tool_registry.py:332-344` — `get_openai_tools()` returns all `self._tools.values()`.
- `tools/tool_registry.py:290-312` — `register()` inserts into one flat `dict[str, ToolDefinition]`.
- There is no per-agent, per-query, per-intent or per-domain view API. The only partitions are observability helpers (`tools_by_source`, `source_for`, `list_tools`).

### 1.2 Registration is static; optional flags only add tools to the same registry

`core/container.py:634-675` builds the registry once and then optionally stacks tools onto it:

| Layer | Source | Count | Condition | Code |
|---|---|---:|---|---|
| Base ERP | `tools/erp_tools.py:17-156` | 4 | always | `core/container.py:634-642` |
| Synthetic FAQ A2A | `tools/a2a_policy_client.py:21-64` | 1 | `A2A_FAQ_EXPERIMENT_ENABLED=true` (+ local/test env, token, loopback URL) | `core/container.py:647-650` |
| Business A2A | `integrations/a2a_policy/business_client.py:56-88` | 1 | `A2A_AFTERSALES_ENABLED=true` | `core/container.py:652-659` |
| HITL staging | `tools/hitl_staging_tools.py:122-179` | 3 | `HITL_STAGING_TOOLS_ENABLED=true` | `core/container.py:661-672` |
| MCP | `tools/mcp_adapter.py:1095-1185` | dynamic $N$ | `MCP_ENABLED=true` and a valid `MCP_SERVERS` allowlist | `core/container.py:674-675`, `677-763` |

MCP tool names are namespaced as `mcp__{server}__{tool}` (`tools/mcp_adapter.py:301-317`) and only explicitly low-risk tools are registered (`tools/mcp_adapter.py:1136-1185`). MCP discovery is **startup-time dynamic discovery**, not per-request progressive disclosure: the discovered tools are added to the same flat registry and then exposed in full on every call.

### 1.3 Which agents receive the registry

Only **two** of the eight agents are given the registry (`core/container.py`):

| Agent | Registry injected? | Uses tools? | Code |
|---|---|---|---|
| `billing_agent` | Yes | Only when `state.query_type == "return_policy"` | `core/container.py:973-976`; `agents/billing_agent.py:111-120` |
| `react_agent` | Yes | Always, in ReAct mode | `core/container.py:990-1006`; `agents/react_agent.py:76-100` |
| `product_agent`, `tech_agent`, `complaint_agent`, `general_agent`, `sales_agent`, `aftersales_agent` | No | No | `core/container.py:959-977, 980-988` |

So binding is **coarse agent-level static binding**: two agents hold the whole registry; the other six hold none. When a holder does call tools, `agents/base_agent.py:829` obtains `self.tool_registry.get_openai_tools()` — the complete list, unfiltered. `billing_agent`'s `return_policy` gate limits *whether* billing enters the tool loop, not *which tools* it sees once inside.

### 1.4 Is there any dynamic/progressive selection?

**No.**

- No code path filters `get_openai_tools()` by query, intent, domain, shortlist, or round.
- No two-stage "discover then expose" call exists.
- MCP startup discovery (`register_mcp_tools`) is not progressive disclosure; it is one-time registration into the same full-exposure surface.
- The only dynamic behavior is conditional registration under deploy-time flags, which is configuration, not per-request selection.

## 2. Measurements

### 2.1 Method (reproducible, read-only)

An inline Python process built real `ToolRegistry` instances using the repo's own factories and the repo's own token counter:

- ERP tools: `create_erp_tools(_FakeERP())`.
- HITL tools: `register_hitl_staging_tools(registry)`.
- A2A tools: `register_synthetic_a2a_tool(registry)` and `register_business_a2a_tool(registry)` with valid local/test env values; registration does not perform network calls.
- MCP tools: the two first-party local reference servers in this repo — `tools/readonly_mcp_faq.py` (1 tool) and `tools/readonly_mcp_product_documents.py` (1 tool) — registered through `qualified_tool_name()` exactly as `register_mcp_tools()` would name them. These two servers are only used as a concrete *reference* MCP size; production `MCP_SERVERS` may expose a different number.
- Serialization: `json.dumps(registry.get_openai_tools(), ensure_ascii=False)` (UTF-8 JSON, no ASCII escaping).
- Tokens: `core.session.token_counter._count_tokens(serialized)` — the repo's `tiktoken cl100k_base` counter (with the documented character fallback only if tiktoken is absent). tiktoken loaded successfully for this run.

Computed values are point-in-time measurements of the schema surface; they exclude the system prompt, messages, and tool results.

### 2.2 All flag combinations (MCP = the 2 reference local servers)

Flags are `A2Abiz`, `A2Afaq`, `HITL`, `MCP` (1 = enabled).

| A2Abiz | A2Afaq | HITL | MCP | Tools | Serialized chars | Tokens |
|---:|:---:|:---:|:---:|---:|---:|---:|
| 0 | 0 | 0 | 0 | **4** | 1,266 | **544** |
| 0 | 0 | 0 | 1 | 6 | 2,072 | 742 |
| 0 | 0 | 1 | 0 | 7 | 2,172 | 883 |
| 0 | 0 | 1 | 1 | 9 | 2,978 | 1,081 |
| 0 | 1 | 0 | 0 | 5 | 1,700 | 652 |
| 0 | 1 | 0 | 1 | 7 | 2,506 | 850 |
| 0 | 1 | 1 | 0 | 8 | 2,606 | 991 |
| 0 | 1 | 1 | 1 | 10 | 3,412 | 1,189 |
| 1 | 0 | 0 | 0 | 5 | 2,036 | 729 |
| 1 | 0 | 0 | 1 | 7 | 2,842 | 927 |
| 1 | 0 | 1 | 0 | 8 | 2,942 | 1,068 |
| 1 | 0 | 1 | 1 | 10 | 3,748 | 1,266 |
| 1 | 1 | 0 | 0 | 6 | 2,470 | 837 |
| 1 | 1 | 0 | 1 | 8 | 3,276 | 1,035 |
| 1 | 1 | 1 | 0 | 9 | 3,376 | 1,176 |
| 1 | 1 | 1 | 1 | **11** | 4,182 | **1,374** |

Key rows:

- **Code defaults** (all optional flags off): **4 tools / 1,266 chars / 544 tokens**.
- **Standard Compose profile** passes `A2A_AFTERSALES_ENABLED=true` by default (`deploy/compose/docker-compose.yml:117,193`), while MCP/HITL default off: **5 tools / 2,036 chars / 729 tokens**.
- **Worst measured case** (all flags + 2 reference MCP tools): **11 tools / 4,182 chars / 1,374 tokens**.

### 2.3 Marginal cost per tool

From the all-flags-plus-2-MCP registry, measured per serialized tool:

| Tool | Source | Chars | Tokens |
|---|---|---:|---:|
| `query_product` | native (ERP) | 335 | 194 |
| `query_inventory` | native (ERP) | 393 | 166 |
| `query_order` | native (ERP) | 279 | 91 |
| `query_customer` | native (ERP) | 251 | 88 |
| `staging_refund` | native (HITL) | 322 | 131 |
| `staging_order_change` | native (HITL) | 323 | 108 |
| `staging_readonly_lookup` | native (HITL) | 255 | 97 |
| `after_sales_procedure_review` | A2A | 768 | 184 |
| `synthetic_a2a_faq_lookup` | A2A | 432 | 107 |
| `mcp__faq__lookup_demo_faq` | MCP | 317 | 83 |
| `mcp__product-docs__lookup_product_support_document` | MCP | 485 | 113 |

Native ERP tools cost about **88–194 tokens each**; optional tools cost about **83–184 tokens each**. List-level JSON overhead (braces, commas, `"type":"function"`) accounts for the small difference between per-tool sums and the serialized total.

Cost is paid **per LLM round**, not per request. With `TOOL_MAX_ROUNDS=3` (`core/config.py:698`) and `REACT_MAX_ITERATIONS=3` (`core/config.py:693`), the default schema overhead repeats up to 3 times: roughly **1.6k tokens/request** at default, **2.2k** under standard Compose, and about **4.1k** in the worst measured all-flags case. These are fixed overheads on top of the actual conversation, and they do not include tool results.

## 3. Is progressive disclosure warranted?

### 3.1 Options compared

| Option | What it means here | Evidence-based upside | Cost / risk | Verdict |
|---|---|---|---|---|
| **(a) Current static binding** | 4–5 tools by default; registry only on `billing_agent` (return-policy path) and `react_agent`; whole list per call | Simplest; deterministic; cache- and test-friendly; no extra selection step or model round | 544–729 tokens/call default; up to 1,374 with every optional layer and reference MCP | **Recommended** |
| **(b) Per-domain filtering** | Filter `get_openai_tools()` by agent/intent allowlist (e.g. billing sees order/customer/refund, not inventory/MCP docs) | Saves maybe tens to a few hundred tokens per call; could reduce distractor tools | New allowlist surface to keep correct; risk of hiding a tool a legitimate query needs; needs regression tests per domain; must not filter safety/approval semantics | **Not justified now**; keep as a minimal future change only if measured trigger is hit |
| **(c) Dynamic discovery** | Model/planner selects a tool subset across rounds, or a search-then-call protocol | Useful at tens-to-hundreds of tools; can cut prompt cost at scale | Extra LLM round, latency, non-determinism, harder eval/replay, new failure mode (wrong or missing discovery), interacts with HITL/idempotency evidence | **Not warranted for this project** |

### 3.2 Why static binding is sufficient at current scale

1. **The tool surface is small.** Default is 4 tools; standard Compose 5; even enabling every optional layer plus two reference MCP servers yields 11. Tool-selection ambiguity at 4–11 tools is not the failure mode this repo has documented. The current-state record reports tool selection 19/19 in frozen evals (`docs/reference/current-state.md`); the observed failures are elsewhere (answer quality, fault-injection fidelity, HITL scenario availability), not "too many tools."
2. **The schema cost is modest.** 544 tokens default (about 1.6k across 3 rounds) is small relative to a 64k-class context window and to tool-result payloads. The worst measured case is ~1.4k per call. The cost saving from filtering would be small relative to the new correctness and regression surface it creates.
3. **The code already limits blast radius structurally.** Six of eight agents never receive the registry, and billing only enters the tool loop on return-policy queries. That is a coarse but real capability boundary. Adding per-domain tool filtering would mainly redistribute tools *within* the two holders, not solve an observed problem.
4. **Progressive disclosure would add a model-dependent step to a governance-sensitive path.** This repo treats tool execution as evidence-bearing: receipts, approval, idempotency and replay identity. A discovery layer that can omit or delay tool exposure adds a new way to make a legitimate action invisible, complicating the very guarantees the runtime is built around.

### 3.3 Concrete recommendation

**Keep the current static binding. Do not build dynamic progressive disclosure now.** Do not describe the current mechanism as "dynamic progressive disclosure" or "progressive disclosure" in project documentation — it is static, full-registry exposure to two agents with deployment-time conditional registration.

If future evidence shows a problem, the justified next step is a **minimal per-domain allowlist filter at `get_openai_tools()`, not a discovery protocol**. Suggested trigger conditions (any one):

- a holder's registry grows beyond roughly **20 tools**, or
- measured schema cost exceeds roughly **3,000–4,000 tokens per call** in the deployment actually used, or
- a measured eval shows tool-selection/parameter errors attributable to distractors rather than missing capability.

Even then, the filter should be a small, unit-tested mapping (agent + optional query type → allowed tool names), must preserve MCP/HITL safety classification, and must not bypass receipts, approval, or idempotency. Dynamic discovery (option c) should require a separate architecture decision under the repo's architecture-change gate.

## 4. Caveats and non-claims

- MCP tool count is deployment-dependent and unbounded; this document measures only the two first-party local reference servers as a concrete reference. Production `MCP_SERVERS` content was not assumed.
- A2A FAQ is local/test-only by contract; the standard Compose profile enables the business A2A peer, which is why the Compose row is 5 tools.
- These are schema-surface measurements, not end-to-end request cost and not production validation. No model call, ERP write, MCP server connection, or eval run was performed for this analysis.
- The worktree is dirty and a real-model eval queue is running; this analysis is a read-only snapshot at the SHA above, not a release or deployment claim.
