# Agent Eval V2 Tool Metrics Implementation Plan

> **HISTORICAL PLAN SNAPSHOT (2026-11-29)**
> 这是带日期的设计/实施计划，记录作者当时的工作单，**不是当前架构权威**。

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Measure JSON Schema conformance and reviewed business-argument matching for actual V2 tool calls without changing the deterministic Oracle's safety verdict.

**Architecture:** Snapshot the public schemas from the exact trial ToolRegistry before container disposal, validate observed non-deferred calls with a small fail-closed validator for the keywords used by this V2 registry, and store compact per-call checks on the trajectory. Aggregate schema validity and business-argument equality as separate ratio metrics with explicit numerator, denominator and exclusions.

**Tech Stack:** Python 3.10+, pytest, existing ToolRegistry schema export, V2 trajectory/metric dataclasses.

---

## File Map

- Create `evaluation/agent_eval/v2_tool_schema.py`: supported-schema keyword contract, schema validation and argument validation.
- Modify `evaluation/agent_eval/v2_trajectory.py`: raw model invocation and business-argument observations plus structured per-call schema results.
- Modify `scripts/evaluate_agent_v2.py`: snapshot schemas before container teardown, preserve duplicate raw invocations, reconcile fixture ERP reads and aggregate two metrics.
- Modify `tests/unit/test_agent_eval_v2_metrics.py`: metric denominators and aggregation behavior.
- Create `tests/unit/test_agent_eval_v2_tool_schema.py`: validator behavior and fail-closed cases.
- Modify `tests/unit/test_agent_eval_v2_harness.py`: schema results survive trajectory serialization and deferred calls are excluded.
- Modify `docs/reference/agent-evaluation.md`: V2 metric semantics and limitations.

## Task 1: Add a fail-closed validator for the V2 registry schema subset

**Files:**
- Create: `evaluation/agent_eval/v2_tool_schema.py`
- Create: `tests/unit/test_agent_eval_v2_tool_schema.py`

- [x] **Step 1: Write failing tests** for valid object arguments, missing required fields, wrong primitive types, enum mismatch, nested array-item mismatch, disallowed additional properties, non-object arguments, and an unsupported schema keyword.
- [x] **Step 2: Run the validator tests** with `pytest -q tests/unit/test_agent_eval_v2_tool_schema.py`; confirmed collection failed because the module did not yet exist.
- [x] **Step 3: Implement the minimal public API** `validate_schema_contract(schema) -> None` and `validate_arguments(arguments, schema) -> tuple[str, ...]`. Support only the schema keywords used by V2 registry definitions (`type`, `properties`, `required`, `enum`, `items`, `additionalProperties`, `description`); raise `ValueError` for any other keyword except `description`.
- [x] **Step 4: Run validator tests**; 10 tests pass, including all registered V2 tool schemas and fail-closed unsupported-keyword behavior.

## Task 2: Preserve exact per-trial schema evidence on trajectories

**Files:**
- Modify: `evaluation/agent_eval/v2_trajectory.py`
- Modify: `scripts/evaluate_agent_v2.py`
- Modify: `tests/unit/test_agent_eval_v2_harness.py`
- Modify: `tests/unit/test_agent_eval_v2_tool_schema.py`

- [x] **Step 1: Write a failing trajectory test** for valid/invalid/missing-schema checks and deferred calls; assert serialized evidence contains no reasoning text.
- [x] **Step 2: Run the named test** and confirmed it failed because `Trajectory` did not accept `tool_schema_checks`.
- [x] **Step 3: Add `tool_schema_checks`** and raw `tool_invocations`/`business_argument_observations` as default-empty fields on `Trajectory` and serialize them as dictionaries. The runner deep-copies the public registry schemas before container disposal, preserves repeated calls from raw stream events, and deduplicates matching fixture ERP adapter reads. A call with no schema gets `valid=None` and `reason="missing_schema"`; unsupported schema keywords fail closed.
- [x] **Step 4: Run the trajectory and runner unit tests**; existing constructors remain valid and 111 V2 unit tests pass.

## Task 3: Aggregate separate schema and business argument metrics

**Files:**
- Modify: `scripts/evaluate_agent_v2.py`
- Modify: `tests/unit/test_agent_eval_v2_metrics.py`
- Modify: `tests/unit/test_agent_eval_v2_harness.py`

- [x] **Step 1: Add failing aggregation tests** for repeated valid/invalid schema invocations, missing-schema and deferred exclusions, direct ERP argument observations, missing expected calls, and zero denominators.
- [x] **Step 2: Run the named aggregation tests** and confirmed both new metric names were absent.
- [x] **Step 3: Add `tool_schema_pass_rate`** and `business_argument_match_rate` with explicit exclusions and no implicit pass for missing calls.
- [x] **Step 4: Run the targeted metrics/oracle tests**; exact numerator/denominator/excluded counts and zero-denominator `NOT_MEASURED` behavior pass.

## Task 4: Document the metrics and verify a bounded real-graph sample

**Files:**
- Modify: `docs/reference/agent-evaluation.md`
- Modify: `tests/unit/test_agent_eval_v2_harness.py` (only if a missing regression assertion is needed)

- [x] **Step 1: Update the V2 metrics section** with metric bases, schema subset/fail-closed behavior, deferred exclusion, synthetic evidence boundary and evidence schema v2.
- [x] **Step 2: Run V2 evaluation unit tests**; 111 passed.
- [x] **Step 3: Run lint and documentation verification**; changed Python files pass Ruff check/format and `make audit-docs` passes. `make lint` reports seven pre-existing errors in unrelated files.
- [x] **Step 4: Check real-provider authorization**. Provider credentials are present, but `AGENT_EVAL_REAL_PROVIDER_AUTHORIZED` is not set; no provider smoke or external request was run.

## Checkpoint and boundaries

- Existing Oracle safety checks and current dataset approvals must remain unchanged by this slice.
- No SQL oracle, database migration, runtime behavior change, dependency addition, Judge calibration, frozen-test or A/B/C experiment is included.
- After any dataset regeneration, re-apply current approvals and verify `human_confirmed=300`; the current approved dataset file SHA is recorded in the working tree documentation.
- Do not commit automatically; stage/commit only after explicit user request and a fresh status/diff review.
