# Agent Eval V2 — Tool Argument and Schema Metrics Design

> **HISTORICAL SPEC SNAPSHOT (2026-11-29)**
> 这是带日期的设计快照，**不是当前架构权威**。

## Status

Draft for review. This is the first Phase 3 implementation slice after the
dataset review. It does not complete Phase 3 or establish evaluation acceptance.

## Goal

Report two independent L1 measurements for actual tool calls in the V2 real-
compiled-graph harness:

1. **Tool schema pass rate** — whether the observed argument object conforms to
   the JSON Schema advertised by the tool registry used for that trial.
2. **Business argument match rate** — whether observed arguments for a
   case/tool pair match the human-confirmed case expectation.

Each metric must include numerator, denominator, exclusions and `NOT_MEASURED`
semantics when its denominator is zero. Deferred approval proposals are not
executed calls and do not enter either denominator.

## Current context

- `ToolCallRecord` stores actual call arguments; deferred calls are explicitly
  represented as `source="deferred"`.
- `BusinessOracle` already checks expected argument values, but only as part of
  the per-trial verdict and not as a separately aggregated metric.
- `ToolRegistry.get_openai_tools()` exposes the JSON Schemas actually offered
  to the model. The evaluation runner owns the trial registry and can collect
  those schemas without reading private registry fields.
- V2 evidence is generated from synthetic ERP fixtures. No real ERP writes,
  notification sends, or refunds are involved.

## Proposed design

1. Snapshot the public tool schema map from the exact registry used by a trial.
2. Preserve every raw `tool_call` event in order, including repeated calls to
   the same tool. Match proposals with `pending_actions` so deferred approvals
   remain explicit and are not miscounted as calls that ran.
3. For each observed, non-deferred model tool invocation, evaluate its argument
   object against the matching registered schema. Preserve a structured
   per-invocation result in the trajectory (tool name, invocation index,
   validity and bounded validation diagnostics; do not include prompts or model
   reasoning). Direct ERP reads do not enter this schema denominator because
   they are not calls through the model tool registry.
4. Build business-argument observations from raw model tool events plus the
   fixture ERP adapter recorder. Deduplicate a registry ERP invocation against
   its matching adapter read, while retaining direct-agent reads and repeated
   invocations. This preserves argument evidence without putting raw arguments
   into durable graph state.
5. Validate only the JSON Schema keywords supported by the tool definitions
   present in the V2 evaluation environment. If a registered schema uses an
   unsupported keyword, fail the harness contract rather than silently count
   it as valid or exclude it. Calls without a matching schema are excluded and
   explicitly counted as missing-schema evidence.
6. Aggregate `tool_schema_pass_rate` over model invocations with a known,
   supported schema. Aggregate `business_argument_match_rate` over observed
   model/ERP argument records for which the reviewed case specifies expected
   arguments. A missing required call remains governed by the existing
   Oracle/tool-selection checks and does not become a successful argument
   observation.
7. Keep the deterministic Business Oracle safety verdict authoritative. The
   new metrics add visibility; they do not override critical/major failures or
   convert `NOT_MEASURED` into a pass.

## Alternatives considered

- **Only aggregate existing Oracle argument checks:** smallest change, but it
  does not provide the missing schema-conformance measurement.
- **Add an undeclared `jsonschema` runtime dependency:** provides broad JSON
  Schema coverage, but adds dependency/supply-chain scope when the currently
  registered V2 schemas may only need a small documented subset.
- **Recommended: validate the registered V2 schema subset explicitly:** keeps
  the harness dependency-free and tied to the actual advertised schema, while
  failing closed if V2 begins using unsupported schema features.

## Error and evidence rules

- Malformed or type-invalid arguments are failed observations, not excluded.
- Tool calls with `source="deferred"` are excluded from call metrics.
- A schema missing for an observed tool is surfaced as an exclusion and a
  harness warning; it never counts as a pass.
- Unsupported schema keywords are a contract error that stops the trial/run
  from producing a misleading metric.
- Metric artifacts retain explicit counts and per-call evidence sufficient to
  explain failures, but must not add raw reasoning content.
- Synthetic results remain candidate/model diagnostics unless they satisfy
  the existing human-confirmation and experiment-population gates.

## Acceptance criteria

- Tests prove valid and invalid examples for every supported schema keyword,
  required-field and type violations, unknown schema accounting, deferred-call
  exclusion, duplicate same-tool invocations, direct ERP argument observations,
  and unsupported-keyword fail-closed behavior.
- Aggregation tests verify exact numerator/denominator/excluded counts for both
  metrics, including a zero denominator.
- A targeted real-graph smoke confirms schema snapshots correspond to the
  registry used for the trial; it remains development evidence, not formal
  frozen-test acceptance.
- `docs/reference/agent-evaluation.md` describes the new metrics, denominator
  rules, schema subset and evidence boundary in the same change.
- Existing oracle checks and safety gates remain unchanged.

## Explicitly out of scope

- Independent SQL/database oracle and stronger durable receipt assertions
  (separate L3 design slice).
- Route Macro-F1/confusion changes, embedding/reranker metrics, multimodal
  extraction, context-retention tests, Judge calibration, A/B/C experiments,
  frozen-test pass^k, RAG gold creation, runtime chaos, security expansion,
  cost/performance load tests, deployment and UAT.
- Any claim of ERP exactly-once behavior or production validation.
